"""Relacyjny wariant: 7 znormalizowanych tabel, klucze obce, transakcje ACID."""
from __future__ import annotations

import sqlite3
import uuid
from datetime import datetime, timezone
from pathlib import Path

from eshop.core import from_decimal, require, to_decimal


def _new_id() -> str:
    return str(uuid.uuid4())


class SQLiteStore:
    label = "SQLite · relacyjna"

    def __init__(self, path: str):
        target = Path(path).expanduser().resolve()
        target.parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(target, timeout=10)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA foreign_keys=ON")
        sql = Path(__file__).resolve().parents[1] / "schemas/01_relational_sqlite.sql"
        self.conn.executescript(sql.read_text(encoding="utf-8"))
        self.conn.commit()

    def close(self):
        self.conn.close()

    def _all(self, sql, args=()):
        return [dict(r) for r in self.conn.execute(sql, args).fetchall()]

    def _one(self, sql, args=()):
        row = self.conn.execute(sql, args).fetchone()
        return dict(row) if row is not None else None

    # --- kategorie -------------------------------------------------------
    def list_categories(self):
        return self._all("SELECT id_kategorii AS id, nazwa_kategorii AS name FROM kategoria ORDER BY nazwa_kategorii")

    def add_category(self, name):
        id = _new_id()
        with self.conn:
            self.conn.execute("INSERT INTO kategoria(id_kategorii,nazwa_kategorii) VALUES (?,?)", (id, name.strip()))
        return id

    def update_category(self, id, name):
        with self.conn:
            self.conn.execute("UPDATE kategoria SET nazwa_kategorii=? WHERE id_kategorii=?", (name.strip(), id))

    def delete_category(self, id):
        with self.conn:
            self.conn.execute("DELETE FROM kategoria WHERE id_kategorii=?", (id,))

    # --- produkty --------------------------------------------------------
    _PRODUCT = ("SELECT p.id_produktu AS id, p.id_kategorii AS category_id, k.nazwa_kategorii AS category, "
                "p.nazwa AS name, p.opis AS description, p.cena_pln, p.wskaznik_popularnosci AS popularity "
                "FROM produkt p JOIN kategoria k ON k.id_kategorii=p.id_kategorii")

    @staticmethod
    def _product(row):
        if row is not None:
            row["price_cents"] = from_decimal(row.pop("cena_pln"))
        return row

    def list_products(self):
        return [self._product(r) for r in self._all(self._PRODUCT + " ORDER BY p.nazwa")]

    def get_product(self, id):
        return self._product(self._one(self._PRODUCT + " WHERE p.id_produktu=?", (id,)))

    def add_product(self, name, category_id, description, price_cents):
        id = _new_id()
        with self.conn:
            self.conn.execute("INSERT INTO produkt(id_produktu,id_kategorii,nazwa,opis,cena_pln) VALUES (?,?,?,?,?)",
                              (id, category_id, name.strip(), description, str(to_decimal(price_cents))))
        return id

    def update_product(self, id, name, category_id, description, price_cents):
        with self.conn:
            self.conn.execute("UPDATE produkt SET nazwa=?,id_kategorii=?,opis=?,cena_pln=? WHERE id_produktu=?",
                              (name.strip(), category_id, description, str(to_decimal(price_cents)), id))

    def delete_product(self, id):
        # Pozycje koszyków usuwa ON DELETE CASCADE; pozycje zamówień blokują usunięcie (RESTRICT).
        require(self._one("SELECT 1 FROM pozycja_zamowienia WHERE id_produktu=?", (id,)) is None,
                "Produkt występuje w zamówieniach — nie można go usunąć.")
        with self.conn:
            self.conn.execute("DELETE FROM produkt WHERE id_produktu=?", (id,))

    def record_view(self, id):
        with self.conn:
            self.conn.execute("UPDATE produkt SET wskaznik_popularnosci=wskaznik_popularnosci+1 WHERE id_produktu=?", (id,))

    # --- klienci ---------------------------------------------------------
    _USER = "SELECT id_klienta AS id, login, imie AS first_name, nazwisko AS last_name, email"

    def list_users(self):
        return self._all(self._USER + " FROM klient ORDER BY login")

    def get_user_by_login(self, login):
        return self._one(self._USER + ", haslo_hash AS password_hash FROM klient WHERE login=?", (login.strip().lower(),))

    def create_user(self, login, password_hash, first_name, last_name, email):
        id = _new_id()
        with self.conn:
            self.conn.execute("INSERT INTO klient(id_klienta,login,haslo_hash,imie,nazwisko,email) VALUES (?,?,?,?,?,?)",
                              (id, login, password_hash, first_name, last_name, email))
        return id

    def update_user(self, id, first_name, last_name, email):
        with self.conn:
            self.conn.execute("UPDATE klient SET imie=?,nazwisko=?,email=? WHERE id_klienta=?", (first_name, last_name, email, id))

    # --- koszyk ----------------------------------------------------------
    def _cart_id(self, user_id, create=False):
        row = self._one("SELECT id_koszyka FROM koszyk WHERE id_klienta=? ORDER BY rowid LIMIT 1", (user_id,))
        if row:
            return row["id_koszyka"]
        if not create:
            return None
        require(self._one("SELECT 1 FROM klient WHERE id_klienta=?", (user_id,)) is not None, "Nieznany klient.")
        id = _new_id()
        self.conn.execute("INSERT INTO koszyk(id_koszyka,id_klienta) VALUES (?,?)", (id, user_id))
        return id

    def get_cart(self, user_id):
        rows = self._all("SELECT pk.id_produktu AS product_id, p.nazwa AS name, p.cena_pln, pk.ilosc AS quantity "
                         "FROM koszyk k JOIN pozycja_koszyka pk ON pk.id_koszyka=k.id_koszyka "
                         "JOIN produkt p ON p.id_produktu=pk.id_produktu WHERE k.id_klienta=? ORDER BY p.nazwa", (user_id,))
        for r in rows:
            r["price_cents"] = from_decimal(r.pop("cena_pln"))
        return rows

    def set_cart_item(self, user_id, product_id, quantity):
        require(quantity >= 0, "Ilość nie może być ujemna.")
        with self.conn:
            cart = self._cart_id(user_id, create=quantity > 0)
            if quantity == 0:
                if cart:
                    self.conn.execute("DELETE FROM pozycja_koszyka WHERE id_koszyka=? AND id_produktu=?", (cart, product_id))
                return
            require(self.get_product(product_id) is not None, "Produkt jest niedostępny.")
            self.conn.execute("INSERT INTO pozycja_koszyka(id_koszyka,id_produktu,ilosc) VALUES (?,?,?) "
                              "ON CONFLICT(id_koszyka,id_produktu) DO UPDATE SET ilosc=excluded.ilosc",
                              (cart, product_id, quantity))

    def checkout(self, user_id):
        # BEGIN IMMEDIATE: spójny odczyt cen i atomowy zapis zamówienia z pozycjami.
        self.conn.execute("BEGIN IMMEDIATE")
        try:
            cart = self._cart_id(user_id)
            items = self._all("SELECT pk.id_produktu, pk.ilosc, p.cena_pln FROM pozycja_koszyka pk "
                              "JOIN produkt p ON p.id_produktu=pk.id_produktu WHERE pk.id_koszyka=?", (cart,)) if cart else []
            require(bool(items), "Koszyk jest pusty.")
            total = sum(x["ilosc"] * from_decimal(x["cena_pln"]) for x in items)
            order_id = _new_id()
            now = datetime.now(timezone.utc).isoformat(sep=" ", timespec="seconds")
            self.conn.execute("INSERT INTO zamowienie(id_zamowienia,id_klienta,data_zlozenia,laczna_kwota) VALUES (?,?,?,?)",
                              (order_id, user_id, now, str(to_decimal(total))))
            for x in items:
                self.conn.execute("INSERT INTO pozycja_zamowienia(id_zamowienia,id_produktu,ilosc,cena_w_momencie_zakupu) VALUES (?,?,?,?)",
                                  (order_id, x["id_produktu"], x["ilosc"], str(to_decimal(from_decimal(x["cena_pln"])))))
                self.conn.execute("UPDATE produkt SET wskaznik_popularnosci=wskaznik_popularnosci+? WHERE id_produktu=?",
                                  (x["ilosc"], x["id_produktu"]))
            self.conn.execute("DELETE FROM pozycja_koszyka WHERE id_koszyka=?", (cart,))
            self.conn.commit()
            return order_id
        except Exception:
            self.conn.rollback()
            raise

    # --- zamówienia ------------------------------------------------------
    def list_orders(self, user_id=None):
        sql = ("SELECT z.id_zamowienia AS id, z.id_klienta AS user_id, k.login AS customer, "
               "z.data_zlozenia AS created_at, z.laczna_kwota FROM zamowienie z JOIN klient k ON k.id_klienta=z.id_klienta")
        args = ()
        if user_id is not None:
            sql += " WHERE z.id_klienta=?"
            args = (user_id,)
        rows = self._all(sql + " ORDER BY z.data_zlozenia DESC, z.rowid DESC", args)
        for row in rows:
            row["total_cents"] = from_decimal(row.pop("laczna_kwota"))
            lines = self._all("SELECT pz.id_produktu AS product_id, p.nazwa AS name, pz.ilosc AS quantity, pz.cena_w_momencie_zakupu "
                              "FROM pozycja_zamowienia pz JOIN produkt p ON p.id_produktu=pz.id_produktu "
                              "WHERE pz.id_zamowienia=? ORDER BY p.nazwa", (row["id"],))
            for line in lines:
                line["unit_price_cents"] = from_decimal(line.pop("cena_w_momencie_zakupu"))
            row["lines"] = lines
        return rows
