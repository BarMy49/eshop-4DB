"""PostgreSQL: typy obiektowe, tabele typowane, REF (uuid + FK) i NESTED TABLE (tablice typów)."""
from __future__ import annotations

import json
from pathlib import Path

from eshop.core import from_decimal, require, to_decimal
from .utils import json_value


class PostgresORStore:
    label = "PostgreSQL · relacyjno-obiektowa"

    def __init__(self, dsn: str):
        import psycopg
        from psycopg.rows import dict_row
        self.conn = psycopg.connect(dsn, autocommit=True, row_factory=dict_row, connect_timeout=4)
        sql = Path(__file__).resolve().parents[1] / "schemas/02_object_relational_postgres.sql"
        self.conn.execute(sql.read_text(encoding="utf-8"))

    def close(self):
        self.conn.close()

    def _all(self, sql, args=()):
        return [dict(r) for r in self.conn.execute(sql, args).fetchall()]

    def _one(self, sql, args=()):
        row = self.conn.execute(sql, args).fetchone()
        return dict(row) if row is not None else None

    # --- Kategoria_T -----------------------------------------------------
    def list_categories(self):
        return self._all("SELECT id_kategorii::text AS id, nazwa_kategorii AS name FROM eshop.kategoria ORDER BY nazwa_kategorii")

    def add_category(self, name):
        return self._one("INSERT INTO eshop.kategoria(nazwa_kategorii) VALUES (%s) RETURNING id_kategorii::text AS id", (name.strip(),))["id"]

    def update_category(self, id, name):
        self.conn.execute("UPDATE eshop.kategoria SET nazwa_kategorii=%s WHERE id_kategorii=%s", (name.strip(), id))

    def delete_category(self, id):
        self.conn.execute("DELETE FROM eshop.kategoria WHERE id_kategorii=%s", (id,))

    # --- Produkt_T -------------------------------------------------------
    _PRODUCT = ("SELECT p.id_produktu::text AS id, p.kategoria::text AS category_id, k.nazwa_kategorii AS category, "
                "p.nazwa AS name, p.opis AS description, p.cena_pln, p.wskaznik_popularnosci AS popularity "
                "FROM eshop.produkt p JOIN eshop.kategoria k ON k.id_kategorii = p.kategoria")

    @staticmethod
    def _product(row):
        if row is not None:
            row["price_cents"] = from_decimal(row.pop("cena_pln"))
        return row

    def list_products(self):
        return [self._product(r) for r in self._all(self._PRODUCT + " ORDER BY p.nazwa")]

    def get_product(self, id):
        return self._product(self._one(self._PRODUCT + " WHERE p.id_produktu=%s", (id,)))

    def add_product(self, name, category_id, description, price_cents):
        return self._one("INSERT INTO eshop.produkt(nazwa,kategoria,opis,cena_pln) VALUES (%s,%s,%s,%s) RETURNING id_produktu::text AS id",
                         (name.strip(), category_id, description, to_decimal(price_cents)))["id"]

    def update_product(self, id, name, category_id, description, price_cents):
        self.conn.execute("UPDATE eshop.produkt SET nazwa=%s,kategoria=%s,opis=%s,cena_pln=%s WHERE id_produktu=%s",
                          (name.strip(), category_id, description, to_decimal(price_cents), id))

    def delete_product(self, id):
        with self.conn.transaction():
            used = self._one("SELECT 1 FROM eshop.zamowienie z, unnest(z.pozycje) p WHERE (p).produkt=%s LIMIT 1", (id,))
            require(used is None, "Produkt występuje w zamówieniach — nie można go usunąć.")
            self.conn.execute("UPDATE eshop.koszyk SET pozycje=ARRAY(SELECT p FROM unnest(pozycje) p WHERE (p).produkt <> %s)", (id,))
            self.conn.execute("DELETE FROM eshop.produkt WHERE id_produktu=%s", (id,))

    def record_view(self, id):
        self.conn.execute("UPDATE eshop.produkt SET wskaznik_popularnosci=wskaznik_popularnosci+1 WHERE id_produktu=%s", (id,))

    # --- Klient_T --------------------------------------------------------
    _USER = "SELECT id_klienta::text AS id, login, imie AS first_name, nazwisko AS last_name, email"

    def list_users(self):
        return self._all(self._USER + " FROM eshop.klient ORDER BY login")

    def get_user_by_login(self, login):
        return self._one(self._USER + ", haslo_hash AS password_hash FROM eshop.klient WHERE login=%s", (login.strip().lower(),))

    def create_user(self, login, password_hash, first_name, last_name, email):
        return self._one("INSERT INTO eshop.klient(login,haslo_hash,imie,nazwisko,email) VALUES (%s,%s,%s,%s,%s) RETURNING id_klienta::text AS id",
                         (login, password_hash, first_name, last_name, email))["id"]

    def update_user(self, id, first_name, last_name, email):
        self.conn.execute("UPDATE eshop.klient SET imie=%s,nazwisko=%s,email=%s WHERE id_klienta=%s", (first_name, last_name, email, id))

    # --- Koszyk_T (NESTED TABLE Pozycje_Koszyka_Tab) ----------------------
    def _cart(self, user_id, lock=False):
        return self._one("SELECT id_koszyka::text AS id, to_json(pozycje) AS pozycje FROM eshop.koszyk WHERE klient=%s "
                         "ORDER BY id_koszyka LIMIT 1" + (" FOR UPDATE" if lock else ""), (user_id,))

    def get_cart(self, user_id):
        rows = self._all("""
            SELECT (p).produkt::text AS product_id, pr.nazwa AS name, pr.cena_pln, (p).ilosc AS quantity
              FROM eshop.koszyk k CROSS JOIN LATERAL unnest(k.pozycje) AS p
              JOIN eshop.produkt pr ON pr.id_produktu = (p).produkt
             WHERE k.klient = %s ORDER BY pr.nazwa""", (user_id,))
        for r in rows:
            r["price_cents"] = from_decimal(r.pop("cena_pln"))
        return rows

    def _save_cart(self, cart_id, items):
        self.conn.execute("""
            UPDATE eshop.koszyk SET pozycje = ARRAY(
              SELECT ROW(x.produkt, x.ilosc)::eshop.pozycja_koszyka_t
                FROM jsonb_to_recordset(%s::jsonb) AS x(produkt uuid, ilosc int))
             WHERE id_koszyka = %s""", (json.dumps(items), cart_id))

    def set_cart_item(self, user_id, product_id, quantity):
        require(quantity >= 0, "Ilość nie może być ujemna.")
        with self.conn.transaction():
            cart = self._cart(user_id, lock=True)
            if cart is None:
                if quantity == 0:
                    return
                require(self._one("SELECT 1 FROM eshop.klient WHERE id_klienta=%s", (user_id,)) is not None, "Nieznany klient.")
                cart = self._one("INSERT INTO eshop.koszyk(klient) VALUES (%s) RETURNING id_koszyka::text AS id, to_json(pozycje) AS pozycje", (user_id,))
            if quantity:
                require(self.get_product(product_id) is not None, "Produkt jest niedostępny.")
            items = [i for i in json_value(cart["pozycje"]) if i["produkt"] != product_id]
            if quantity:
                items.append({"produkt": product_id, "ilosc": quantity})
            self._save_cart(cart["id"], items)

    # --- Zamowienie_T (NESTED TABLE Pozycje_Zamowienia_Tab) ---------------
    def checkout(self, user_id):
        with self.conn.transaction():
            cart = self._cart(user_id, lock=True)
            require(cart is not None and json_value(cart["pozycje"]), "Koszyk jest pusty.")
            # Pozycje zamówienia budowane w SQL z koszyka; cena z chwili zakupu kopiowana z Produkt_T.
            row = self._one("""
                WITH poz AS (
                  SELECT ARRAY(
                    SELECT ROW((p).produkt, (p).ilosc, pr.cena_pln)::eshop.pozycja_zamowienia_t
                      FROM eshop.koszyk k CROSS JOIN LATERAL unnest(k.pozycje) AS p
                      JOIN eshop.produkt pr ON pr.id_produktu = (p).produkt
                     WHERE k.id_koszyka = %s
                  )::eshop.pozycje_zamowienia_tab AS pozycje
                )
                INSERT INTO eshop.zamowienie(klient, laczna_kwota, pozycje)
                SELECT %s, eshop.oblicz_sume(poz.pozycje), poz.pozycje FROM poz
                RETURNING id_zamowienia::text AS id""", (cart["id"], user_id))
            self.conn.execute("""
                UPDATE eshop.produkt pr SET wskaznik_popularnosci = pr.wskaznik_popularnosci + (p).ilosc
                  FROM eshop.zamowienie z CROSS JOIN LATERAL unnest(z.pozycje) AS p
                 WHERE z.id_zamowienia = %s AND pr.id_produktu = (p).produkt""", (row["id"],))
            self.conn.execute("UPDATE eshop.koszyk SET pozycje='{}' WHERE id_koszyka=%s", (cart["id"],))
            return row["id"]

    def list_orders(self, user_id=None):
        sql = ("SELECT z.id_zamowienia::text AS id, z.klient::text AS user_id, k.login AS customer, "
               "z.data_zlozenia::text AS created_at, z.laczna_kwota, "
               "(SELECT json_agg(json_build_object('product_id', (p).produkt::text, 'name', pr.nazwa, "
               "        'quantity', (p).ilosc, 'cena', (p).cena_w_momencie_zakupu) ORDER BY pr.nazwa) "
               "   FROM unnest(z.pozycje) AS p JOIN eshop.produkt pr ON pr.id_produktu = (p).produkt) AS lines "
               "FROM eshop.zamowienie z JOIN eshop.klient k ON k.id_klienta = z.klient")
        args = ()
        if user_id is not None:
            sql += " WHERE z.klient=%s"
            args = (user_id,)
        rows = self._all(sql + " ORDER BY z.data_zlozenia DESC", args)
        for r in rows:
            r["total_cents"] = from_decimal(r.pop("laczna_kwota"))
            lines = json_value(r["lines"]) or []
            for line in lines:
                line["unit_price_cents"] = from_decimal(line.pop("cena"))
            r["lines"] = lines
        return rows
