"""Ściśle relacyjny wariant: normalizacja, FK, tabele łącznikowe, ACID."""
from __future__ import annotations

import sqlite3
from pathlib import Path
from eshop.core import require, STATUSES, ROLES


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

    def list_categories(self):
        return self._all("SELECT * FROM categories ORDER BY name")

    def add_category(self, name, parent_id=None):
        with self.conn:
            cursor = self.conn.execute("INSERT INTO categories(name,parent_id) VALUES (?,?)", (name.strip(), parent_id))
            return cursor.lastrowid

    def update_category(self, id, name, parent_id=None):
        require(parent_id != id, "Kategoria nie może być swoim rodzicem.")
        with self.conn:
            self.conn.execute("UPDATE categories SET name=?,parent_id=? WHERE id=?", (name.strip(), parent_id, id))

    def delete_category(self, id):
        with self.conn:
            self.conn.execute("DELETE FROM categories WHERE id=?", (id,))

    def list_products(self, include_inactive=False):
        where = "" if include_inactive else "WHERE p.active=1"
        return self._all(f"SELECT p.*, c.name AS category FROM products p JOIN categories c ON c.id=p.category_id {where} ORDER BY p.id")

    def get_product(self, id):
        return self._one("SELECT * FROM products WHERE id=?", (id,))

    def add_product(self, name, category_id, description, price_cents):
        with self.conn:
            cur = self.conn.execute("INSERT INTO products(name,category_id,description,price_cents) VALUES (?,?,?,?)", (name.strip(), category_id, description, price_cents))
            return cur.lastrowid

    def update_product(self, id, name, category_id, description, price_cents):
        with self.conn:
            self.conn.execute("UPDATE products SET name=?,category_id=?,description=?,price_cents=?,active=1 WHERE id=?", (name.strip(), category_id, description, price_cents, id))

    def delete_product(self, id):
        # Soft delete zachowuje historię zamówień.
        with self.conn:
            self.conn.execute("UPDATE products SET active=0 WHERE id=?", (id,))
            self.conn.execute("DELETE FROM cart_items WHERE product_id=?", (id,))

    def record_view(self, id):
        with self.conn:
            self.conn.execute("UPDATE products SET views=views+1 WHERE id=? AND active=1", (id,))

    def list_users(self):
        return self._all("SELECT id,email,full_name,role,address FROM users ORDER BY id")

    def get_user_by_email(self, email):
        return self._one("SELECT * FROM users WHERE email=?", (email.lower().strip(),))

    def create_user(self, email, password_hash, full_name, role="klient", address=""):
        require(role in ROLES, "Nieznana rola.")
        with self.conn:
            return self.conn.execute("INSERT INTO users(email,password_hash,full_name,role,address) VALUES (?,?,?,?,?)", (email, password_hash, full_name, role, address)).lastrowid

    def update_user(self, id, full_name, address, role):
        require(role in ROLES, "Nieznana rola.")
        with self.conn:
            self.conn.execute("UPDATE users SET full_name=?,address=?,role=? WHERE id=?", (full_name, address, role, id))

    def get_cart(self, user_id):
        return self._all("SELECT c.product_id,p.name,p.price_cents,c.quantity FROM cart_items c JOIN products p ON c.product_id=p.id WHERE c.user_id=? ORDER BY c.product_id", (user_id,))

    def set_cart_item(self, user_id, product_id, quantity):
        require(quantity >= 0, "Ilość nie może być ujemna.")
        with self.conn:
            if quantity == 0:
                self.conn.execute("DELETE FROM cart_items WHERE user_id=? AND product_id=?", (user_id, product_id))
            else:
                product = self.get_product(product_id)
                require(product is not None and bool(product["active"]), "Produkt jest niedostępny.")
                self.conn.execute("INSERT INTO cart_items(user_id,product_id,quantity) VALUES(?,?,?) ON CONFLICT(user_id,product_id) DO UPDATE SET quantity=excluded.quantity", (user_id, product_id, quantity))

    def checkout(self, user_id):
        # BEGIN IMMEDIATE gwarantuje jednolite odczytanie cen przy tworzeniu zamówienia.
        self.conn.execute("BEGIN IMMEDIATE")
        try:
            items = self._all("SELECT c.product_id,c.quantity,p.name,p.price_cents,p.active FROM cart_items c JOIN products p ON p.id=c.product_id WHERE c.user_id=?", (user_id,))
            require(bool(items), "Koszyk jest pusty.")
            require(all(x["active"] for x in items), "Koszyk zawiera nieaktywne produkty.")
            total = sum(x["quantity"] * x["price_cents"] for x in items)
            cur = self.conn.execute("INSERT INTO orders(user_id,total_cents) VALUES (?,?)", (user_id, total))
            for item in items:
                self.conn.execute("INSERT INTO order_items(order_id,product_id,name_snapshot,quantity,unit_price_cents) VALUES(?,?,?,?,?)", (cur.lastrowid, item["product_id"], item["name"], item["quantity"], item["price_cents"]))
                self.conn.execute("UPDATE products SET purchases=purchases+? WHERE id=?", (item["quantity"],item["product_id"]))
            self.conn.execute("DELETE FROM cart_items WHERE user_id=?", (user_id,))
            self.conn.commit()
            return cur.lastrowid
        except Exception:
            self.conn.rollback()
            raise

    def list_orders(self, user_id=None):
        sql = "SELECT o.*,u.email AS customer FROM orders o JOIN users u ON u.id=o.user_id"
        args = ()
        if user_id is not None:
            sql += " WHERE o.user_id=?"; args = (user_id,)
        rows = self._all(sql + " ORDER BY o.id DESC", args)
        for row in rows:
            row["lines"] = self._all("SELECT product_id,name_snapshot AS name,quantity,unit_price_cents FROM order_items WHERE order_id=? ORDER BY id", (row["id"],))
        return rows

    def set_order_status(self, id, status):
        require(status in STATUSES, "Nieznany status zamówienia.")
        with self.conn:
            self.conn.execute("UPDATE orders SET status=? WHERE id=?", (status,id))

    def list_rates(self):
        return self._all("SELECT code,per_pln FROM exchange_rates ORDER BY code")

    def save_rate(self, code, per_pln):
        with self.conn:
            self.conn.execute("INSERT INTO exchange_rates(code,per_pln) VALUES (?,?) ON CONFLICT(code) DO UPDATE SET per_pln=excluded.per_pln", (code.upper(), str(per_pln)))

    def delete_rate(self, code):
        require(code != "PLN", "Nie można usunąć waluty bazowej.")
        with self.conn:
            self.conn.execute("DELETE FROM exchange_rates WHERE code=?", (code,))
