"""PostgreSQL: złożone typy, zagnieżdżone tablice obiektów i funkcje DB."""
from __future__ import annotations

import json
from pathlib import Path
from eshop.core import ShopError, require, ROLES, STATUSES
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

    def list_categories(self):
        return self._all("SELECT id,name,parent_id FROM eshop.categories ORDER BY name")

    def add_category(self, name, parent_id=None):
        return self._one("INSERT INTO eshop.categories(name,parent_id) VALUES (%s,%s) RETURNING id", (name.strip(),parent_id))["id"]

    def update_category(self, id, name, parent_id=None):
        require(parent_id != id, "Kategoria nie może być swoim rodzicem.")
        self.conn.execute("UPDATE eshop.categories SET name=%s,parent_id=%s WHERE id=%s", (name.strip(), parent_id, id))

    def delete_category(self, id):
        self.conn.execute("DELETE FROM eshop.categories WHERE id=%s", (id,))

    def list_products(self, include_inactive=False):
        where = "" if include_inactive else "WHERE p.active=true"
        return self._all(f"SELECT p.id,p.name,p.category_id,c.name AS category,p.description,eshop.money_to_grosze(p.price) AS price_cents,p.views,p.purchases,p.active FROM eshop.products p JOIN eshop.categories c ON p.category_id=c.id {where} ORDER BY p.id")

    def get_product(self, id):
        return self._one("SELECT id,category_id,name,description,eshop.money_to_grosze(price) AS price_cents, views,purchases,active FROM eshop.products WHERE id=%s", (id,))

    def add_product(self, name, category_id, description, price_cents):
        return self._one("INSERT INTO eshop.products(name,category_id,description,price) VALUES(%s,%s,%s,ROW(%s,'PLN')::eshop.money_t) RETURNING id", (name.strip(),category_id,description,price_cents))["id"]

    def update_product(self, id, name, category_id, description, price_cents):
        self.conn.execute("UPDATE eshop.products SET name=%s,category_id=%s,description=%s,price=ROW(%s,'PLN')::eshop.money_t,active=true WHERE id=%s", (name.strip(),category_id,description,price_cents,id))

    def delete_product(self, id):
        # Soft-delete oraz usunięcie z kolekcji koszyków; historia zamówień bez zmian.
        with self.conn.transaction():
            self.conn.execute("UPDATE eshop.products SET active=false WHERE id=%s", (id,))
            self.conn.execute("UPDATE eshop.carts SET items=ARRAY(SELECT i FROM unnest(items) i WHERE (i).product_id <> %s)", (id,))

    def record_view(self, id):
        self.conn.execute("UPDATE eshop.products SET views=views+1 WHERE id=%s AND active", (id,))

    def list_users(self):
        return self._all("SELECT id,email,(contact).full_name AS full_name, (contact).shipping_address AS address,role FROM eshop.users ORDER BY id")

    def get_user_by_email(self, email):
        return self._one("SELECT id,email,password_hash,(contact).full_name AS full_name,(contact).shipping_address AS address,role FROM eshop.users WHERE email=%s", (email.lower().strip(),))

    def create_user(self, email, password_hash, full_name, role="klient", address=""):
        require(role in ROLES, "Nieznana rola.")
        return self._one("INSERT INTO eshop.users(email,password_hash,role,contact) VALUES (%s,%s,%s,ROW(%s,%s)::eshop.contact_t) RETURNING id", (email,password_hash,role,full_name,address))["id"]

    def update_user(self, id, full_name, address, role):
        require(role in ROLES, "Nieznana rola.")
        self.conn.execute("UPDATE eshop.users SET contact=ROW(%s,%s)::eshop.contact_t,role=%s WHERE id=%s", (full_name,address,role,id))

    def _raw_cart(self, user_id):
        row = self._one("SELECT to_json(items) AS items FROM eshop.carts WHERE user_id=%s", (user_id,))
        return json_value(row["items"]) if row else []

    def get_cart(self, user_id):
        result = []
        for item in self._raw_cart(user_id):
            p = self.get_product(int(item["product_id"]))
            if p:
                result.append({"product_id":p["id"],"name":p["name"],"price_cents":p["price_cents"],"quantity":int(item["quantity"])})
        return result

    def _save_cart(self, user_id, items):
        self.conn.execute("""
            INSERT INTO eshop.carts(user_id,items)
            VALUES (%s, ARRAY(SELECT ROW(x.product_id,x.quantity)::eshop.cart_line_t
                             FROM jsonb_to_recordset(%s::jsonb) AS x(product_id bigint,quantity int)))
            ON CONFLICT(user_id) DO UPDATE SET items=EXCLUDED.items
        """, (user_id,json.dumps(items)))

    def set_cart_item(self, user_id, product_id, quantity):
        require(quantity >= 0, "Ilość nie może być ujemna.")
        with self.conn.transaction():
            self.conn.execute("SELECT id FROM eshop.users WHERE id=%s FOR UPDATE", (user_id,)).fetchone()
            p = self.get_product(product_id)
            if quantity:
                require(p is not None and p["active"], "Produkt jest niedostępny.")
            items = [i for i in self._raw_cart(user_id) if int(i["product_id"]) != product_id]
            if quantity:
                items.append({"product_id":product_id,"quantity":quantity})
            self._save_cart(user_id, items)

    def checkout(self, user_id):
        with self.conn.transaction():
            self.conn.execute("SELECT id FROM eshop.users WHERE id=%s FOR UPDATE", (user_id,)).fetchone()
            cart = self._raw_cart(user_id)
            require(cart, "Koszyk jest pusty.")
            lines = []
            total = 0
            for item in cart:
                row = self._one("SELECT id,name,eshop.money_to_grosze(price) AS price_cents,active FROM eshop.products WHERE id=%s FOR UPDATE", (int(item["product_id"]),))
                require(row is not None and row["active"], "Koszyk zawiera niedostępny produkt.")
                qty = int(item["quantity"])
                require(qty > 0, "Niepoprawna ilość w koszyku.")
                lines.append({"product_id":row["id"], "name":row["name"],"quantity":qty,"unit_price_cents":row["price_cents"]})
                total += qty * row["price_cents"]
            row = self._one("""
                INSERT INTO eshop.orders(user_id,total_cents,lines)
                VALUES (%s,%s,ARRAY(SELECT ROW(x.product_id,x.name,x.quantity,x.unit_price_cents)::eshop.order_line_t
                                    FROM jsonb_to_recordset(%s::jsonb) AS x(product_id bigint,name text,quantity int,unit_price_cents bigint)))
                RETURNING id
            """, (user_id,total,json.dumps(lines)))
            for line in lines:
                self.conn.execute("UPDATE eshop.products SET purchases=purchases+%s WHERE id=%s", (line["quantity"],line["product_id"]))
            self._save_cart(user_id, [])
            return row["id"]

    def list_orders(self, user_id=None):
        sql = "SELECT o.id,o.user_id,o.created_at::text AS created_at,o.status,o.total_cents,to_json(o.lines) AS lines,u.email AS customer FROM eshop.orders o JOIN eshop.users u ON u.id=o.user_id"
        args = ()
        if user_id is not None:
            sql += " WHERE o.user_id=%s"; args = (user_id,)
        rows = self._all(sql+" ORDER BY o.id DESC", args)
        for r in rows:
            r["lines"] = json_value(r["lines"])
        return rows

    def set_order_status(self, id, status):
        require(status in STATUSES, "Nieznany status.")
        self.conn.execute("UPDATE eshop.orders SET status=%s WHERE id=%s", (status,id))

    def list_rates(self):
        rows = self._all("SELECT trim(code) AS code,per_pln FROM eshop.exchange_rates ORDER BY code")
        for r in rows:
            r["per_pln"] = str(r["per_pln"])
        return rows

    def save_rate(self, code, per_pln):
        self.conn.execute("INSERT INTO eshop.exchange_rates(code,per_pln) VALUES(%s,%s) ON CONFLICT(code) DO UPDATE SET per_pln=excluded.per_pln", (code.upper(),str(per_pln)))

    def delete_rate(self, code):
        require(code != "PLN", "Nie można usunąć waluty bazowej.")
        self.conn.execute("DELETE FROM eshop.exchange_rates WHERE code=%s", (code,))
