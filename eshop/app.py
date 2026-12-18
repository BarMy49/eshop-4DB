"""Tekstowy sklep z przełączaniem czterech rzeczywistych magazynów danych.

    python -m eshop.app
"""
from __future__ import annotations

import os
from pathlib import Path

from dotenv import load_dotenv
from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.screen import ModalScreen
from textual.widgets import Button, DataTable, Footer, Header, Input, Label, Select, Static

from eshop.core import (RATES, ShopError, cents, converted, hash_password, is_admin,
                        positive_int, price_str, require, seed_demo, validate_email,
                        validate_login, verify_password)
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
    ("Popularność", "popular"), ("Klienci", "users"),
)


def short(id) -> str:
    """Skrócony UUID/ObjectId do wyświetlenia w tabeli (pełny w szczegółach)."""
    return str(id)[:8]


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
                yield Select([(x, x) for x in RATES], value="PLN", allow_blank=False, id="currency")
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
        # Sesja przechodzi do nowej bazy po loginie: każda baza ma własne konta,
        # więc ID pochodzi z rekordu w nowej bazie.
        login = self.user["login"] if self.user else None
        user = None
        if login:
            try:
                user = new.get_user_by_login(login)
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
            self.notify(f"Aktywna baza: {new.label}\nNadal zalogowano: {user['login']}", severity="information")
        elif login:
            self.notify(f"Aktywna baza: {new.label}\nKonto {login} nie istnieje w tej bazie — wylogowano.", severity="warning", timeout=8)
        else:
            self.notify(f"Aktywna baza: {new.label}", severity="information")
        self.refresh_data()

    def _admin(self) -> bool:
        return is_admin(self.user)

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
            text = "Wartość musi być unikalna (login, e-mail lub nazwa kategorii)."
        elif "FOREIGN KEY constraint" in text or "foreign key constraint" in text:
            text = "Nie można usunąć rekordu, ponieważ istnieją powiązane rekordy."
        self.notify(text[:350], severity="error", timeout=8)

    def _update_toolbar(self) -> None:
        logged = self.user is not None
        self.query_one("#identity", Static).update(
            f"{self.user['first_name']} {self.user['last_name']}  ·  {self.user['login']}  ·  {'ADMIN' if self._admin() else 'KLIENT'}" if logged else "Gość · przeglądanie katalogu"
        )
        for id, visible in (("login",not logged),("register",not logged),("profile",logged),("logout",logged)):
            self.query_one(f"#{id}", Button).display = visible
        section = self._section()
        admin = self._admin()
        self.query_one("#add", Button).display = admin and section in ("products", "categories")
        self.query_one("#edit", Button).display = (admin and section in ("products","categories","users")) or (logged and section == "cart")
        self.query_one("#delete", Button).display = (admin and section in ("products","categories")) or (logged and section == "cart")
        self.query_one("#cart-add", Button).display = logged and section == "products"
        self.query_one("#checkout", Button).display = logged and section == "cart"
        self.query_one("#details", Button).display = section in ("products", "popular", "orders")

    def refresh_data(self) -> None:
        if self.backend is None:
            return
        self._update_toolbar()
        try:
            rate = RATES.get(self._currency(), "1")
            sec = self._section()
            hint = "Wybierz wiersz. Dane pozostają osobno w każdej bazie."
            if sec in ("products", "popular"):
                rows = self.backend.list_products()
                if sec == "popular":
                    rows.sort(key=lambda x:(-x["popularity"],x["name"]))
                headers = ("ID","Produkt","Kategoria","PLN","Cena " + self._currency(),"Wskaźnik popularności")
                table_rows = [(short(x["id"]),x["name"],x["category"],price_str(x["price_cents"]),converted(x["price_cents"],rate),x["popularity"]) for x in rows]
                hint = "Wskaźnik popularności: +1 za wyświetlenie szczegółów, +N za N kupionych sztuk."
            elif sec == "categories":
                rows = self.backend.list_categories()
                headers = ("ID", "Kategoria")
                table_rows = [(short(x["id"]),x["name"]) for x in rows]
            elif sec == "cart":
                uid = self.user["id"] if self.user else None
                rows = self.backend.get_cart(uid) if uid else []
                headers = ("ID produktu","Nazwa","Cena PLN","Sztuki","Suma PLN")
                table_rows = [(short(x["product_id"]),x["name"],price_str(x["price_cents"]),x["quantity"],price_str(x["quantity"]*x["price_cents"])) for x in rows]
                hint = "Koszyk: " + (f"{price_str(sum(x['quantity']*x['price_cents'] for x in rows))} PLN  ·  złóż zamówienie poniżej" if uid else "zaloguj się, aby zobaczyć dane")
            elif sec == "orders":
                rows = self.backend.list_orders(None if self._admin() else self.user["id"]) if self.user else []
                headers = ("ID","Data","Klient","Kwota PLN","Pozycji")
                table_rows = [(short(x["id"]),str(x["created_at"])[:19],x["customer"],price_str(x["total_cents"]),len(x["lines"])) for x in rows]
                hint = "Historia zamówień zachowuje cenę z chwili zakupu. Szczegóły pokażą pozycje."
            elif sec == "users":
                rows = self.backend.list_users() if self._admin() else []
                headers = ("ID", "Login", "Imię", "Nazwisko", "E-mail")
                table_rows = [(short(x["id"]),x["login"],x["first_name"],x["last_name"],x["email"]) for x in rows]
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
                self._confirm("Wczytać dane demonstracyjne?", "Dodane będą przykładowe kategorie, produkty oraz konta.\n\nadmin / Demo123!change\nklient / Demo123!change\n\nOperacja nie czyści istniejących danych.", self._seed)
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
        fields = [("login","Login","",False),("password","Hasło","",True)]
        def apply(d):
            user = self.backend.get_user_by_login(d["login"].strip().lower())
            require(user is not None and verify_password(d["password"],user["password_hash"]), "Niepoprawny login lub hasło.")
            self.user = user
            self.notify(f"Zalogowano: {user['login']}")
        self._field_modal("Logowanie", fields, apply)

    @staticmethod
    def _person(d):
        first, last = d["first_name"].strip(), d["last_name"].strip()
        require(bool(first) and bool(last), "Podaj imię i nazwisko.")
        return first, last, validate_email(d["email"])

    def _register_user(self):
        fields = [("login","Login","",False),("first_name","Imię","",False),("last_name","Nazwisko","",False),
                  ("email","E-mail","",False),("password","Hasło (min. 8 znaków)","",True)]
        def apply(d):
            login = validate_login(d["login"])
            first, last, email = self._person(d)
            self.backend.create_user(login,hash_password(d["password"]),first,last,email)
            self.user = self.backend.get_user_by_login(login)
            self.notify("Konto utworzone i zalogowane.")
        self._field_modal("Rejestracja klienta", fields, apply)

    def _person_fields(self, u):
        return [("first_name","Imię",u["first_name"],False),("last_name","Nazwisko",u["last_name"],False),
                ("email","E-mail",u["email"],False)]

    def _profile(self):
        uid = self._require_user()
        u = self.user
        def apply(d):
            self.backend.update_user(uid,*self._person(d))
            self.user = self.backend.get_user_by_login(u["login"])
            self.notify("Dane profilu zaktualizowane.")
        self._field_modal("Mój profil",self._person_fields(u),apply)

    def _category_form(self, initial=None):
        initial = initial or {}
        ident = initial.get("id")
        fields = [("name","Nazwa kategorii",initial.get("name", ""),False)]
        def apply(d):
            name = d["name"].strip()
            require(bool(name),"Nazwa nie może być pusta.")
            if ident:
                self.backend.update_category(ident,name)
            else:
                self.backend.add_category(name)
        self._field_modal("Edytuj kategorię" if ident else "Nowa kategoria",fields,apply)

    def _product_form(self, initial=None):
        initial = initial or {}
        ident = initial.get("id")
        cats = self.backend.list_categories()
        require(cats,"Najpierw utwórz kategorię.")
        by_name = {c["name"].lower(): c["id"] for c in cats}
        hint = "Dostępne kategorie: " + ", ".join(x["name"] for x in cats)
        fields = [("name","Nazwa produktu",initial.get("name", ""),False),
                  ("category","Kategoria (nazwa)",initial.get("category") or cats[0]["name"],False),
                  ("description","Opis",initial.get("description", ""),False),
                  ("price","Cena PLN",price_str(initial["price_cents"]) if ident else "0.00",False)]
        def apply(d):
            name = d["name"].strip()
            require(bool(name),"Nazwa jest wymagana.")
            cat = by_name.get(d["category"].strip().lower())
            require(cat is not None,"Nie ma takiej kategorii.")
            price = cents(d["price"])
            if ident:
                self.backend.update_product(ident,name,cat,d["description"],price)
            else:
                self.backend.add_product(name,cat,d["description"],price)
        self._field_modal("Edytuj produkt" if ident else "Nowy produkt",fields,apply,hint)

    def _add(self):
        self._require_admin()
        section = self._section()
        if section == "products":
            self._product_form()
        elif section == "categories":
            self._category_form()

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
        elif section == "users":
            def apply(d):
                self.backend.update_user(row["id"],*self._person(d))
                if self.user["id"] == row["id"]:
                    self.user = self.backend.get_user_by_login(self.user["login"])
            self._field_modal(f"Edytuj klienta {row['login']}",self._person_fields(row),apply)

    def _delete(self):
        section, row = self._section(), self._selected()
        if section == "cart":
            uid = self._require_user()
            self._confirm("Usuń z koszyka",f"Usunąć {row['name']}?",lambda:self.backend.set_cart_item(uid,row["product_id"],0))
            return
        self._require_admin()
        if section == "products":
            self._confirm("Usuń produkt",f"Usunąć produkt «{row['name']}»? Zostanie też usunięty z koszyków. Produktu występującego w zamówieniach nie można usunąć.",lambda:self.backend.delete_product(row["id"]))
        elif section == "categories":
            self._confirm("Usuń kategorię",f"Usunąć kategorię «{row['name']}»?",lambda:self.backend.delete_category(row["id"]))

    def _details(self):
        section, row = self._section(), self._selected()
        if section in ("products","popular"):
            self.backend.record_view(row["id"])
            text = (f"Produkt: {row['name']}\nID: {row['id']}\nKategoria: {row['category']}\n"
                    f"Cena: {price_str(row['price_cents'])} PLN\nWskaźnik popularności: {row['popularity'] + 1}\n\n"
                    f"Opis:\n{row['description']}")
            self.push_screen(MessageDialog("Szczegóły produktu",text))
            self.refresh_data()
        elif section == "orders":
            lines = [f"{x['name']} · {x['quantity']} × {price_str(x['unit_price_cents'])} PLN = {price_str(x['quantity']*x['unit_price_cents'])} PLN" for x in row["lines"]]
            text = (f"Zamówienie nr {row['id']}\nKlient: {row['customer']}\nData: {str(row['created_at'])[:19]}\n"
                    "\n" + "\n".join(lines) + f"\n\nŁĄCZNIE: {price_str(row['total_cents'])} PLN")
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
