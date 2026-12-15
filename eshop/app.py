"""Tekstowy sklep z przełączaniem czterech rzeczywistych magazynów danych.

    python -m eshop.app
"""
from __future__ import annotations

import os
import re
import sqlite3
from decimal import Decimal, InvalidOperation
from pathlib import Path

from dotenv import load_dotenv
from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.screen import ModalScreen
from textual.widgets import Button, DataTable, Footer, Header, Input, Label, Select, Static

from eshop.core import (ROLES, STATUSES, ShopError, cents, converted, hash_password,
                        positive_int, price_str, require, seed_demo, validate_email, verify_password)
from eshop.backends.sqlite_db import SQLiteStore


ROOT = Path(__file__).resolve().parents[1]
load_dotenv(ROOT / ".env", override=False)

# Znacznik pustego Select: Textual < 8 używa Select.BLANK, nowsze wersje Select.NULL.
SELECT_EMPTY = getattr(Select, "NULL", getattr(Select, "BLANK", None))

BACKENDS = (
    ("Relacyjna · SQLite", "sqlite"),
    ("Relacyjno-obiektowa · PostgreSQL", "postgres"),
    ("Obiektowa · ZODB", "zodb"),
    ("NoSQL · MongoDB", "mongo"),
)
SECTIONS = (
    ("Produkty", "products"), ("Kategorie", "categories"),
    ("Koszyk", "cart"), ("Zamówienia", "orders"),
    ("Popularność", "popular"), ("Waluty", "rates"),
    ("Użytkownicy", "users"),
)


def make_backend(key: str):
    if key == "sqlite":
        return SQLiteStore(os.getenv("ESHOP_SQLITE_PATH", str(ROOT / "data/relational.sqlite3")))
    if key == "postgres":
        from eshop.backends.postgres_or import PostgresORStore
        return PostgresORStore(os.getenv("ESHOP_PG_DSN", "postgresql://eshop:change_me_postgres@localhost:5432/eshop_or"))
    if key == "zodb":
        from eshop.backends.zodb_db import ZODBStore
        return ZODBStore(os.getenv("ESHOP_ZODB_PATH", str(ROOT / "data/object.fs")))
    if key == "mongo":
        from eshop.backends.mongo_db import MongoStore
        return MongoStore(os.getenv("ESHOP_MONGO_URI", "mongodb://eshop:change_me_mongo@localhost:27017/?authSource=admin"), os.getenv("ESHOP_MONGO_DB", "eshop_nosql"))
    raise ShopError("Nieznany typ bazy danych.")


class FormDialog(ModalScreen[dict[str, str] | None]):
    """Prosty generyczny formularz: (id pola, etykieta, wartość, czy hasło)."""
    BINDINGS = [("escape", "cancel", "Anuluj")]

    def __init__(self, heading: str, fields: list[tuple[str, str, str, bool]], explanation: str = ""):
        super().__init__()
        self.heading = heading
        self.fields = fields
        self.explanation = explanation

    def compose(self) -> ComposeResult:
        with Vertical(id="dialog"):
            yield Static(self.heading, classes="dialog-title")
            if self.explanation:
                yield Static(self.explanation, classes="dialog-subtitle")
            with VerticalScroll(id="dialog-fields"):
                for key, label, value, password in self.fields:
                    yield Label(label, classes="field-label")
                    yield Input(value=value, password=password, id=f"field-{key}")
            with Horizontal(classes="dialog-buttons"):
                yield Button("Zapisz", id="submit", variant="primary")
                yield Button("Anuluj", id="cancel", variant="default")

    def on_button_pressed(self, event: Button.Pressed) -> None:
        if event.button.id == "cancel":
            self.dismiss(None)
        elif event.button.id == "submit":
            result = {key: self.query_one(f"#field-{key}", Input).value for key, *_ in self.fields}
            self.dismiss(result)

    def on_input_submitted(self, event: Input.Submitted) -> None:
        self.query_one("#submit", Button).press()

    def action_cancel(self) -> None:
        self.dismiss(None)


class MessageDialog(ModalScreen[bool]):
    BINDINGS = [("escape", "cancel", "Wróć")]

    def __init__(self, heading: str, message: str, confirm: bool = False):
        super().__init__()
        self.heading, self.message, self.confirm = heading, message, confirm

    def compose(self) -> ComposeResult:
        with Vertical(id="message-dialog"):
            yield Static(self.heading, classes="dialog-title")
            with VerticalScroll(id="message-scroll"):
                yield Static(self.message, classes="message-body")
            with Horizontal(classes="dialog-buttons"):
                if self.confirm:
                    yield Button("Potwierdź", id="yes", variant="error")
                yield Button("Zamknij" if not self.confirm else "Anuluj", id="no", variant="primary")

    def on_button_pressed(self, event: Button.Pressed) -> None:
        self.dismiss(event.button.id == "yes")

    def action_cancel(self) -> None:
        self.dismiss(False)


class EShopApp(App):
    TITLE = "E-Shop / Four Databases"
    SUB_TITLE = "Ten sam sklep, cztery różne modele trwałości"
    CSS_PATH = "theme.tcss"
    BINDINGS = [
        Binding("ctrl+r", "refresh", "Odśwież"),
        Binding("ctrl+1", "choose_backend('sqlite')", "SQLite"),
        Binding("ctrl+2", "choose_backend('postgres')", "PostgreSQL"),
        Binding("ctrl+3", "choose_backend('zodb')", "ZODB"),
        Binding("ctrl+4", "choose_backend('mongo')", "MongoDB"),
        Binding("ctrl+q", "quit", "Wyjdź"),
    ]

    def __init__(self):
        super().__init__()
        self.backend = None
        self.backend_id = None
        self.user: dict | None = None
        self.rows: list[dict] = []
        self._changing_backend = False
        self._currency_choices = ("PLN",)

    def compose(self) -> ComposeResult:
        yield Header(show_clock=True)
        with Vertical(id="shell"):
            with Horizontal(id="top-row"):
                yield Static("SILNIK BAZY", classes="toolbar-label")
                yield Select(BACKENDS, value="sqlite", allow_blank=False, id="backend")
                yield Static("●", id="connection")
                yield Static("Baza lokalna", id="db-label")
            with Horizontal(id="sub-row"):
                yield Select(SECTIONS, value="products", allow_blank=False, id="section")
                yield Static("Waluta:", classes="toolbar-label")
                yield Select([("PLN", "PLN")], value="PLN", allow_blank=False, id="currency")
                yield Button("Odśwież", id="refresh", variant="default")
                yield Button("Dane demo", id="seed", variant="warning")
            with Horizontal(id="identity-row"):
                yield Static("Gość · katalog publiczny", id="identity")
                yield Button("Zaloguj", id="login", variant="primary")
                yield Button("Rejestracja", id="register", variant="default")
                yield Button("Mój profil", id="profile", variant="default")
                yield Button("Wyloguj", id="logout", variant="default")
            yield DataTable(id="records", cursor_type="row", zebra_stripes=True)
            yield Static("Wybierz pozycję z tabeli.", id="hint")
            with Horizontal(id="action-row"):
                yield Button("Dodaj", id="add", variant="success")
                yield Button("Edytuj", id="edit", variant="primary")
                yield Button("Usuń", id="delete", variant="error")
                yield Button("Szczegóły", id="details", variant="default")
                yield Button("Do koszyka +", id="cart-add", variant="success")
                yield Button("Złóż zamówienie", id="checkout", variant="warning")
        yield Footer()

    def on_mount(self) -> None:
        self.query_one("#records", DataTable).cursor_type = "row"
        self._switch_backend("sqlite")

    def action_choose_backend(self, key: str) -> None:
        self.query_one("#backend", Select).value = key

    def action_refresh(self) -> None:
        self.refresh_data()

    def on_unmount(self) -> None:
        if self.backend:
            self.backend.close()

    def on_select_changed(self, event: Select.Changed) -> None:
        if event.select.id == "backend" and not self._changing_backend:
            self._switch_backend(str(event.value))
        elif event.select.id in ("section", "currency"):
            self.refresh_data()

    def _switch_backend(self, key: str) -> None:
        if self.backend_id == key:
            return
        try:
            new = make_backend(key)
        except Exception as exc:
            self.notify(f"Nie udało się połączyć: {exc}", severity="error", timeout=9)
            self._changing_backend = True
            try:
                if self.backend_id:
                    self.query_one("#backend", Select).value = self.backend_id
            finally:
                self._changing_backend = False
            return
        # Sesja przechodzi do nowej bazy po e-mailu: każda baza ma własne konta,
        # więc ID i rola pochodzą z rekordu w nowej bazie.
        email = self.user["email"] if self.user else None
        user = None
        if email:
            try:
                user = new.get_user_by_email(email)
            except Exception:
                user = None
        old = self.backend
        self.backend, self.backend_id, self.user = new, key, user
        if old:
            try:
                old.close()
            except Exception:
                pass
        self.query_one("#connection", Static).update("● POŁĄCZONO")
        self.query_one("#db-label", Static).update(new.label)
        if user:
            self.notify(f"Aktywna baza: {new.label}\nNadal zalogowano: {user['email']} ({user['role']})", severity="information")
        elif email:
            self.notify(f"Aktywna baza: {new.label}\nKonto {email} nie istnieje w tej bazie — wylogowano.", severity="warning", timeout=8)
        else:
            self.notify(f"Aktywna baza: {new.label}", severity="information")
        self.refresh_data()

    def _admin(self) -> bool:
        return bool(self.user and self.user.get("role") == "admin")

    def _require_user(self) -> int:
        require(self.user is not None, "Zaloguj się, aby wykonać tę operację.")
        return self.user["id"]

    def _require_admin(self) -> None:
        require(self._admin(), "Wymagane konto administratora.")

    def _section(self) -> str:
        value = self.query_one("#section", Select).value
        return str(value) if value != SELECT_EMPTY else "products"

    def _currency(self) -> str:
        value = self.query_one("#currency", Select).value
        return str(value) if value != SELECT_EMPTY else "PLN"

    def _selected(self) -> dict:
        table = self.query_one("#records", DataTable)
        require(bool(self.rows) and 0 <= table.cursor_row < len(self.rows), "Wybierz wiersz w tabeli.")
        return self.rows[table.cursor_row]

    def _field_modal(self, heading: str, fields: list[tuple[str, str, str, bool]], callback, explanation="") -> None:
        def done(data):
            if data is None:
                return
            try:
                callback(data)
                self.refresh_data()
            except Exception as exc:
                self._error(exc)
        self.push_screen(FormDialog(heading, fields, explanation), done)

    def _confirm(self, heading, text, callback) -> None:
        def done(accepted):
            if accepted:
                try:
                    callback()
                    self.refresh_data()
                except Exception as exc:
                    self._error(exc)
        self.push_screen(MessageDialog(heading, text, confirm=True), done)

    def _error(self, exc):
        text = str(exc)
        if "UNIQUE constraint" in text or "unique constraint" in text or "duplicate key" in text or "E11000" in text:
            text = "Wartość musi być unikalna (e-mail lub nazwa kategorii)."
        elif "FOREIGN KEY constraint" in text or "foreign key constraint" in text:
            text = "Nie można usunąć rekordu, ponieważ istnieją powiązane rekordy."
        self.notify(text[:350], severity="error", timeout=8)

    def _update_toolbar(self) -> None:
        logged = self.user is not None
        self.query_one("#identity", Static).update(
            f"{self.user['full_name']}  ·  {self.user['email']}  ·  {self.user['role'].upper()}" if logged else "Gość · przeglądanie katalogu"
        )
        for id, visible in (("login",not logged),("register",not logged),("profile",logged),("logout",logged)):
            self.query_one(f"#{id}", Button).display = visible
        section = self._section()
        admin = self._admin()
        self.query_one("#add", Button).display = admin and section in ("products", "categories", "rates")
        self.query_one("#edit", Button).display = (admin and section in ("products","categories","rates","orders","users")) or (logged and section == "cart")
        self.query_one("#delete", Button).display = (admin and section in ("products","categories","rates")) or (logged and section == "cart")
        self.query_one("#cart-add", Button).display = logged and section == "products"
        self.query_one("#checkout", Button).display = logged and section == "cart"
        self.query_one("#details", Button).display = section in ("products", "popular", "orders")

    def _change_currencies(self, rates: list[dict]) -> None:
        select = self.query_one("#currency", Select)
        old = str(select.value)
        values = sorted({"PLN", *[r["code"] for r in rates]})
        if tuple(values) != self._currency_choices:
            self._currency_choices = tuple(values)
            select.set_options([(x,x) for x in values])
        if old in values:
            select.value = old
        else:
            select.value = "PLN"

    def refresh_data(self) -> None:
        if self.backend is None:
            return
        self._update_toolbar()
        try:
            rates = self.backend.list_rates()
            valid_codes = {"PLN", *[r["code"] for r in rates]}
            if self._currency() not in valid_codes:
                self.query_one("#currency", Select).value = "PLN"
            self._change_currencies(rates)
            rate = {x["code"]:x["per_pln"] for x in rates}.get(self._currency(), "1")
            sec = self._section()
            hint = "Wybierz wiersz. Dane pozostają osobno w każdej bazie."
            if sec in ("products", "popular"):
                rows = self.backend.list_products()
                if sec == "popular":
                    rows.sort(key=lambda x:(-x["purchases"],-x["views"],x["id"]))
                headers = ("ID","Produkt","Kategoria","PLN","Cena " + self._currency(),"Wyświetlenia","Sprzedane")
                table_rows = [(x["id"],x["name"],x["category"],price_str(x["price_cents"]),converted(x["price_cents"],rate),x["views"],x["purchases"]) for x in rows]
                hint = "Popularność: liczba sprzedanych sztuk, następnie wyświetleń. Szczegóły zwiększają licznik wyświetleń."
            elif sec == "categories":
                rows = self.backend.list_categories()
                headers = ("ID", "Kategoria", "ID rodzica")
                table_rows = [(x["id"],x["name"],x["parent_id"] or "—") for x in rows]
            elif sec == "cart":
                uid = self.user["id"] if self.user else None
                rows = self.backend.get_cart(uid) if uid else []
                headers = ("ID produktu","Nazwa","Cena PLN","Sztuki","Suma PLN")
                table_rows = [(x["product_id"],x["name"],price_str(x["price_cents"]),x["quantity"],price_str(x["quantity"]*x["price_cents"])) for x in rows]
                hint = "Koszyk: " + (f"{price_str(sum(x['quantity']*x['price_cents'] for x in rows))} PLN  ·  złóż zamówienie poniżej" if uid else "zaloguj się, aby zobaczyć dane")
            elif sec == "orders":
                rows = self.backend.list_orders(None if self._admin() else self.user["id"]) if self.user else []
                headers = ("ID","Data","Klient","Status","Kwota PLN","Pozycji")
                table_rows = [(x["id"],str(x["created_at"])[:19],x["customer"],x["status"],price_str(x["total_cents"]),len(x["lines"])) for x in rows]
                hint = "Historia zamówień zachowuje cenę z chwili zakupu. Szczegóły pokażą pozycje."
            elif sec == "rates":
                rows = rates
                headers = ("Waluta", "Jednostek za 1 PLN")
                table_rows = [(x["code"], x["per_pln"]) for x in rows]
                hint = "Kursy są ustawiane ręcznie. Przykład: 1 PLN = 0.23 EUR."
            elif sec == "users":
                rows = self.backend.list_users() if self._admin() else []
                headers = ("ID", "E-mail", "Imię/nazwisko", "Rola", "Adres")
                table_rows = [(x["id"],x["email"],x["full_name"],x["role"],x["address"]) for x in rows]
                hint = "Dostęp wyłącznie dla administratora."
            else:
                rows = []
                headers = ("Brak danych",)
                table_rows = []
            table = self.query_one("#records", DataTable)
            table.clear(columns=True)
            table.add_columns(*headers)
            for i, row in enumerate(table_rows):
                table.add_row(*[str(v) for v in row], key=str(i))
            self.rows = rows
            self.query_one("#hint", Static).update(f"{hint}  ·  rekordów: {len(rows)}")
        except Exception as exc:
            self.rows = []
            self._error(exc)

    def on_button_pressed(self, event: Button.Pressed) -> None:
        try:
            action = event.button.id
            if action == "refresh":
                self.refresh_data()
            elif action == "seed":
                self._confirm("Wczytać dane demonstracyjne?", "Dodane będą przykładowe produkty, waluty oraz konta.\n\nadmin@demo.local / Demo123!change\nklient@demo.local / Demo123!change\n\nOperacja nie czyści istniejących danych.", self._seed)
            elif action == "login":
                self._login()
            elif action == "register":
                self._register_user()
            elif action == "logout":
                self.user = None
                self.refresh_data()
            elif action == "profile":
                self._profile()
            elif action == "add":
                self._add()
            elif action == "edit":
                self._edit()
            elif action == "delete":
                self._delete()
            elif action == "details":
                self._details()
            elif action == "cart-add":
                self._cart_add()
            elif action == "checkout":
                self._checkout()
        except Exception as exc:
            self._error(exc)

    def _seed(self):
        self.notify(seed_demo(self.backend), timeout=8)

    def _login(self):
        fields = [("email","Adres e-mail","",False),("password","Hasło","",True)]
        def apply(d):
            user = self.backend.get_user_by_email(validate_email(d["email"]))
            require(user is not None and verify_password(d["password"],user["password_hash"]), "Niepoprawny login lub hasło.")
            self.user = user
            self.notify(f"Zalogowano: {user['email']}")
        self._field_modal("Logowanie", fields, apply)

    def _register_user(self):
        fields = [("email","E-mail","",False),("name","Imię i nazwisko","",False),
                  ("address","Adres dostawy (opcjonalnie)","",False),("password","Hasło (min. 8 znaków)","",True)]
        def apply(d):
            email = validate_email(d["email"])
            require(bool(d["name"].strip()), "Podaj imię i nazwisko.")
            self.backend.create_user(email,hash_password(d["password"]),d["name"].strip(),"klient",d["address"].strip())
            self.user = self.backend.get_user_by_email(email)
            self.notify("Konto utworzone i zalogowane.")
        self._field_modal("Rejestracja klienta", fields, apply)

    def _profile(self):
        uid = self._require_user()
        u = self.user
        def apply(d):
            require(bool(d["name"].strip()), "Podaj imię i nazwisko.")
            self.backend.update_user(uid,d["name"].strip(),d["address"].strip(),u["role"])
            self.user = self.backend.get_user_by_email(u["email"])
            self.notify("Dane profilu zaktualizowane.")
        self._field_modal("Mój profil",[("name","Imię i nazwisko",u["full_name"],False),("address","Adres dostawy",u["address"],False)],apply)

    @staticmethod
    def _parent_id(text):
        return positive_int(text,"ID kategorii nadrzędnej") if text.strip() else None

    def _validate_parent(self, id, parent):
        cats = {c["id"]:c["parent_id"] for c in self.backend.list_categories()}
        p = parent
        while p is not None:
            require(p != id,"Hierarchia kategorii zawierałaby cykl.")
            require(p in cats,"Kategoria nadrzędna nie istnieje.")
            p = cats[p]

    def _category_form(self, initial=None):
        initial = initial or {}
        ident = initial.get("id")
        fields = [("name","Nazwa kategorii",initial.get("name", ""),False),
                  ("parent","ID kategorii nadrzędnej (opcjonalne)",str(initial.get("parent_id") or ""),False)]
        def apply(d):
            name = d["name"].strip()
            require(bool(name),"Nazwa nie może być pusta.")
            parent = self._parent_id(d["parent"])
            if ident:
                self._validate_parent(ident,parent)
                self.backend.update_category(ident,name,parent)
            else:
                if parent:
                    self._validate_parent(-1,parent)
                self.backend.add_category(name,parent)
        self._field_modal("Edytuj kategorię" if ident else "Nowa kategoria",fields,apply)

    def _product_form(self, initial=None):
        initial = initial or {}
        ident = initial.get("id")
        cats = self.backend.list_categories()
        require(cats,"Najpierw utwórz kategorię.")
        hint = "Dostępne kategorie: " + ", ".join(f"{x['id']}={x['name']}" for x in cats)
        fields = [("name","Nazwa produktu",initial.get("name", ""),False),
                  ("category_id","ID kategorii",str(initial.get("category_id") or cats[0]["id"]),False),
                  ("description","Opis",initial.get("description", ""),False),
                  ("price","Cena PLN",price_str(initial["price_cents"]) if ident else "0.00",False)]
        def apply(d):
            name = d["name"].strip()
            require(bool(name),"Nazwa jest wymagana.")
            cat = positive_int(d["category_id"],"ID kategorii")
            price = cents(d["price"])
            if ident:
                self.backend.update_product(ident,name,cat,d["description"],price)
            else:
                self.backend.add_product(name,cat,d["description"],price)
        self._field_modal("Edytuj produkt" if ident else "Nowy produkt",fields,apply,hint)

    @staticmethod
    def _validated_rate(code, rate_text):
        code = code.strip().upper()
        require(bool(re.fullmatch(r"[A-Z]{3}",code)),"Kod waluty musi zawierać trzy litery.")
        try:
            rate = Decimal(rate_text.replace(",","."))
            require(rate.is_finite() and rate > 0,"Kurs musi być dodatni i skończony.")
            require(rate.as_tuple().exponent >= -10,"Maksymalnie 10 miejsc po przecinku.")
        except (InvalidOperation,ValueError) as exc:
            if isinstance(exc,ShopError):
                raise
            raise ShopError("Niepoprawny kurs.") from exc
        if code == "PLN":
            require(rate == 1,"Kurs PLN do PLN musi wynosić 1.")
        return code, str(rate)

    def _rate_form(self, initial=None):
        initial = initial or {}
        old = initial.get("code")
        fields = [("code","Kod waluty (np. EUR)",old or "",False),
                  ("rate","Jednostek waluty za 1 PLN",str(initial.get("per_pln","1")),False)]
        def apply(d):
            code, value = self._validated_rate(d["code"],d["rate"])
            if old and old != code:
                require(old != "PLN","Nie można zmienić kodu PLN.")
                self.backend.delete_rate(old)
            self.backend.save_rate(code,value)
        self._field_modal("Edytuj kurs" if old else "Nowy kurs",fields,apply)

    def _add(self):
        self._require_admin()
        section = self._section()
        if section == "products":
            self._product_form()
        elif section == "categories":
            self._category_form()
        elif section == "rates":
            self._rate_form()

    def _edit(self):
        section = self._section()
        row = self._selected()
        if section == "cart":
            uid = self._require_user()
            def apply(d):
                self.backend.set_cart_item(uid,row["product_id"],positive_int(d["quantity"],"Ilość"))
            self._field_modal("Zmień ilość w koszyku",[("quantity","Liczba sztuk",str(row["quantity"]),False)],apply)
            return
        self._require_admin()
        if section == "products":
            self._product_form(row)
        elif section == "categories":
            self._category_form(row)
        elif section == "rates":
            self._rate_form(row)
        elif section == "orders":
            def apply(d):
                status = d["status"].strip().lower()
                require(status in STATUSES, "Statusy: " + ", ".join(STATUSES))
                self.backend.set_order_status(row["id"],status)
            self._field_modal("Status zamówienia",[("status","Status",row["status"],False)],apply,"Możliwe: "+", ".join(STATUSES))
        elif section == "users":
            def apply(d):
                role = d["role"].strip().lower()
                require(role in ROLES,"Rola: klient albo admin.")
                require(not (self.user["id"] == row["id"] and role != "admin"),"Nie można odebrać sobie uprawnień administratora.")
                require(bool(d["name"].strip()), "Imię i nazwisko są wymagane.")
                self.backend.update_user(row["id"],d["name"].strip(),d["address"].strip(),role)
                if self.user["id"] == row["id"]:
                    self.user = self.backend.get_user_by_email(self.user["email"])
            self._field_modal("Edytuj użytkownika",[("name","Imię i nazwisko",row["full_name"],False),
                    ("address","Adres",row["address"],False),("role","Rola (klient/admin)",row["role"],False)],apply)

    def _delete(self):
        section, row = self._section(), self._selected()
        if section == "cart":
            uid = self._require_user()
            self._confirm("Usuń z koszyka",f"Usunąć {row['name']}?",lambda:self.backend.set_cart_item(uid,row["product_id"],0))
            return
        self._require_admin()
        if section == "products":
            self._confirm("Dezaktywacja produktu",f"Produkt «{row['name']}» będzie nieaktywny. Historia zamówień pozostanie.",lambda:self.backend.delete_product(row["id"]))
        elif section == "categories":
            self._confirm("Usuń kategorię",f"Usunąć kategorię «{row['name']}»?",lambda:self.backend.delete_category(row["id"]))
        elif section == "rates":
            self._confirm("Usuń kurs",f"Usunąć kurs {row['code']}?",lambda:self.backend.delete_rate(row["code"]))

    def _details(self):
        section, row = self._section(), self._selected()
        if section in ("products","popular"):
            self.backend.record_view(row["id"])
            text = (f"Produkt: {row['name']}\nID: {row['id']}\nKategoria: {row['category']}\n"
                    f"Cena: {price_str(row['price_cents'])} PLN\nWyświetlenia: {row['views'] + 1}\n"
                    f"Sprzedane sztuki: {row['purchases']}\n\nOpis:\n{row['description']}")
            self.push_screen(MessageDialog("Szczegóły produktu",text))
            self.refresh_data()
        elif section == "orders":
            lines = [f"{x['name']} · {x['quantity']} × {price_str(x['unit_price_cents'])} PLN = {price_str(x['quantity']*x['unit_price_cents'])} PLN" for x in row["lines"]]
            text = (f"Zamówienie nr {row['id']}\nKlient: {row['customer']}\nData: {str(row['created_at'])[:19]}\n"
                    f"Status: {row['status']}\n\n" + "\n".join(lines) + f"\n\nŁĄCZNIE: {price_str(row['total_cents'])} PLN")
            self.push_screen(MessageDialog("Szczegóły zamówienia",text))

    def _cart_add(self):
        uid = self._require_user()
        require(self._section() == "products", "Wybierz produkt.")
        product = self._selected()
        def apply(d):
            quantity = positive_int(d["quantity"],"Liczba sztuk")
            prior = next((i["quantity"] for i in self.backend.get_cart(uid) if i["product_id"] == product["id"]),0)
            self.backend.set_cart_item(uid,product["id"],prior+quantity)
            self.notify("Dodano do koszyka.")
        self._field_modal("Dodaj do koszyka",[("quantity","Ile sztuk dodać?","1",False)],apply,product["name"])

    def _checkout(self):
        uid = self._require_user()
        items = self.backend.get_cart(uid)
        require(items,"Koszyk jest pusty.")
        total = sum(x["price_cents"]*x["quantity"] for x in items)
        def do_checkout():
            order_id = self.backend.checkout(uid)
            self.notify(f"Złożono zamówienie #{order_id} na {price_str(total)} PLN",severity="information",timeout=8)
            self.query_one("#section", Select).value = "orders"
        self._confirm("Złóż zamówienie",f"Pozycji: {len(items)}\nWartość: {price_str(total)} PLN\n\nPotwierdzasz złożenie zamówienia?",do_checkout)


def main():
    EShopApp().run()


if __name__ == "__main__":
    main()
