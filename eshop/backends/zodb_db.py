"""ZODB: prawdziwa obiektowa baza danych, tożsamość i referencje obiektowe.

Nie ma SQL ani mappera ORM. Obiekty Persistent zawierają inne trwałe obiekty;
transakcje ZODB utrwalają cały zmieniony graf.
"""
from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path

from eshop.core import ROLES, STATUSES, require


# Klasy definiujemy na poziomie modułu, aby pickle/ZODB umiał odtworzyć graf.
from persistent import Persistent
from persistent.mapping import PersistentMapping
from persistent.list import PersistentList
from BTrees.OOBTree import OOBTree
import transaction
from ZODB import DB, FileStorage


class Category(Persistent):
    def __init__(self, id, name, parent=None):
        self.id, self.name, self.parent = id, name, parent


class Product(Persistent):
    def __init__(self, id, name, category, description, price_cents):
        self.id, self.name, self.category = id, name, category
        self.description, self.price_cents = description, price_cents
        self.views, self.purchases, self.active = 0, 0, True


class User(Persistent):
    def __init__(self, id, email, password_hash, full_name, role, address):
        self.id, self.email, self.password_hash = id, email, password_hash
        self.full_name, self.role, self.address = full_name, role, address
        self.cart = PersistentMapping()  # product_id -> CartEntry (referencja do Product)
        self.orders = PersistentList()    # referencje do Order


class CartEntry(Persistent):
    def __init__(self, product, quantity):
        self.product, self.quantity = product, quantity


class OrderLine(Persistent):
    def __init__(self, product, name, quantity, price_cents):
        self.product, self.name = product, name
        self.quantity, self.unit_price_cents = quantity, price_cents


class Order(Persistent):
    def __init__(self, id, user, lines, total_cents):
        self.id, self.user = id, user
        self.created_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
        self.status, self.total_cents = "nowe", total_cents
        self.lines = PersistentList(lines)


class ZODBStore:
    label = "ZODB · obiektowa"

    def __init__(self, path: str):
        target = Path(path).expanduser().resolve()
        target.parent.mkdir(parents=True, exist_ok=True)
        self.storage = FileStorage.FileStorage(str(target))
        self.db = DB(self.storage)
        self.connection = self.db.open()
        self.root = self.connection.root()
        for key in ("categories", "products", "users", "orders", "rates"):
            if key not in self.root:
                self.root[key] = OOBTree()
        if "seq" not in self.root:
            self.root["seq"] = PersistentMapping()
        transaction.commit()

    def close(self):
        transaction.abort()
        self.connection.close()
        self.db.close()
        # DB.close zamyka FileStorage.

    def _id(self, kind):
        seq = self.root["seq"]
        seq[kind] = seq.get(kind, 0) + 1
        return seq[kind]

    def _save(self):
        transaction.commit()

    def list_categories(self):
        return [{"id":c.id,"name":c.name,"parent_id":c.parent.id if c.parent else None} for c in sorted(self.root["categories"].values(),key=lambda c:c.name)]

    def add_category(self, name, parent_id=None):
        require(not any(c.name == name.strip() for c in self.root["categories"].values()), "Kategoria już istnieje.")
        parent = self.root["categories"].get(parent_id) if parent_id else None
        if parent_id is not None:
            require(parent is not None, "Nie znaleziono kategorii nadrzędnej.")
        id = self._id("categories")
        self.root["categories"][id] = Category(id,name.strip(),parent)
        self._save()
        return id

    def update_category(self, id, name, parent_id=None):
        c = self.root["categories"][id]
        parent = self.root["categories"].get(parent_id) if parent_id else None
        require(parent_id is None or parent is not None, "Nie znaleziono rodzica.")
        node = parent
        while node is not None:
            require(node is not c, "Wykryto cykl w hierarchii kategorii.")
            node = node.parent
        require(not any(x.name == name.strip() and x.id != id for x in self.root["categories"].values()), "Nazwa kategorii jest zajęta.")
        c.name, c.parent = name.strip(), parent
        self._save()

    def delete_category(self, id):
        c = self.root["categories"][id]
        require(not any(p.category is c for p in self.root["products"].values()), "Kategoria ma produkty.")
        require(not any(x.parent is c for x in self.root["categories"].values()), "Kategoria ma podkategorie.")
        del self.root["categories"][id]
        self._save()

    @staticmethod
    def _product(p):
        return {"id":p.id,"category_id":p.category.id,"category":p.category.name,
                "name":p.name,"description":p.description,"price_cents":p.price_cents,
                "views":p.views,"purchases":p.purchases,"active":p.active}

    def list_products(self, include_inactive=False):
        return [self._product(p) for p in self.root["products"].values() if p.active or include_inactive]

    def get_product(self, id):
        p = self.root["products"].get(id)
        return self._product(p) if p else None

    def add_product(self, name, category_id, description, price_cents):
        category = self.root["categories"].get(category_id)
        require(category is not None, "Kategoria nie istnieje.")
        id = self._id("products")
        self.root["products"][id] = Product(id,name.strip(),category,description,price_cents)
        self._save()
        return id

    def update_product(self, id, name, category_id, description, price_cents):
        p = self.root["products"][id]
        category = self.root["categories"].get(category_id)
        require(category is not None, "Kategoria nie istnieje.")
        p.name, p.category, p.description, p.price_cents, p.active = name.strip(), category, description, price_cents, True
        self._save()

    def delete_product(self, id):
        p = self.root["products"][id]
        p.active = False
        for user in self.root["users"].values():
            user.cart.pop(id, None)
        self._save()

    def record_view(self, id):
        p = self.root["products"].get(id)
        if p and p.active:
            p.views += 1
            self._save()

    @staticmethod
    def _user(u, with_hash=False):
        data = {"id":u.id,"email":u.email,"full_name":u.full_name,"role":u.role,"address":u.address}
        if with_hash:
            data["password_hash"] = u.password_hash
        return data

    def list_users(self):
        return [self._user(u) for u in self.root["users"].values()]

    def get_user_by_email(self, email):
        for u in self.root["users"].values():
            if u.email == email.lower().strip():
                return self._user(u, with_hash=True)
        return None

    def create_user(self, email, password_hash, full_name, role="klient", address=""):
        require(role in ROLES, "Nieznana rola.")
        require(self.get_user_by_email(email) is None, "E-mail już istnieje.")
        id = self._id("users")
        self.root["users"][id] = User(id,email,password_hash,full_name,role,address)
        self._save()
        return id

    def update_user(self, id, full_name, address, role):
        require(role in ROLES, "Nieznana rola.")
        u = self.root["users"][id]
        u.full_name, u.address, u.role = full_name, address, role
        self._save()

    def get_cart(self, user_id):
        u = self.root["users"][user_id]
        return [{"product_id":e.product.id,"name":e.product.name,"price_cents":e.product.price_cents,"quantity":e.quantity} for e in u.cart.values()]

    def set_cart_item(self, user_id, product_id, quantity):
        require(quantity >= 0, "Ilość musi być nieujemna.")
        u = self.root["users"][user_id]
        if quantity == 0:
            u.cart.pop(product_id,None)
        else:
            p = self.root["products"].get(product_id)
            require(p is not None and p.active, "Produkt jest niedostępny.")
            if product_id in u.cart:
                u.cart[product_id].quantity = quantity
            else:
                u.cart[product_id] = CartEntry(p, quantity)
        self._save()

    def checkout(self, user_id):
        u = self.root["users"][user_id]
        require(bool(u.cart), "Koszyk jest pusty.")
        lines = []
        for entry in u.cart.values():
            require(entry.quantity > 0 and entry.product.active, "Nieprawidłowy lub niedostępny produkt.")
            lines.append(OrderLine(entry.product, entry.product.name, entry.quantity, entry.product.price_cents))
        total = sum(x.quantity * x.unit_price_cents for x in lines)
        id = self._id("orders")
        order = Order(id,u,lines,total)
        self.root["orders"][id] = order
        u.orders.append(order)
        for line in lines:
            line.product.purchases += line.quantity
        u.cart.clear()
        self._save()
        return id

    def list_orders(self, user_id=None):
        rows = []
        for o in self.root["orders"].values():
            if user_id is not None and o.user.id != user_id:
                continue
            rows.append({"id":o.id,"user_id":o.user.id,"customer":o.user.email,"created_at":o.created_at,
                         "status":o.status,"total_cents":o.total_cents,
                         "lines":[{"product_id":x.product.id,"name":x.name,"quantity":x.quantity,"unit_price_cents":x.unit_price_cents} for x in o.lines]})
        return sorted(rows,key=lambda x:x["id"],reverse=True)

    def set_order_status(self, id, status):
        require(status in STATUSES, "Nieznany status zamówienia.")
        self.root["orders"][id].status = status
        self._save()

    def list_rates(self):
        return [{"code":c,"per_pln":v} for c,v in self.root["rates"].items()]

    def save_rate(self, code, per_pln):
        self.root["rates"][code.upper()] = str(per_pln)
        self._save()

    def delete_rate(self, code):
        require(code != "PLN", "Nie można usunąć PLN.")
        if code in self.root["rates"]:
            del self.root["rates"][code]
            self._save()
