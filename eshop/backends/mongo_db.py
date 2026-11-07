"""MongoDB: kolekcje i dokumenty; koszyki i pozycje zamówień zagnieżdżone."""
from __future__ import annotations

from datetime import datetime, timezone
from eshop.core import ROLES, STATUSES, require


class MongoStore:
    label = "MongoDB · NoSQL"

    def __init__(self, uri: str, db_name: str):
        from pymongo import MongoClient, ASCENDING
        self.client = MongoClient(uri, serverSelectionTimeoutMS=4000)
        self.client.admin.command("ping")
        self.db = self.client[db_name]
        self.db.categories.create_index("name", unique=True)
        self.db.products.create_index("category_id")
        self.db.users.create_index("email", unique=True)
        self.db.orders.create_index("user_id")
        self.db.rates.create_index("code", unique=True)

    def close(self):
        self.client.close()

    def _next(self, collection):
        from pymongo import ReturnDocument
        return self.db.counters.find_one_and_update({"_id":collection},{"$inc":{"seq":1}},upsert=True,return_document=ReturnDocument.AFTER)["seq"]

    @staticmethod
    def _normal(doc, remove=()):
        if doc is None:
            return None
        result = dict(doc)
        result["id"] = result.pop("_id")
        for key in remove:
            result.pop(key,None)
        return result

    def list_categories(self):
        return [self._normal(d) for d in self.db.categories.find().sort("name",1)]

    def add_category(self, name, parent_id=None):
        id = self._next("categories")
        self.db.categories.insert_one({"_id":id,"name":name.strip(),"parent_id":parent_id})
        return id

    def update_category(self, id, name, parent_id=None):
        require(id != parent_id, "Nie można ustawić siebie jako rodzica.")
        p = parent_id
        while p is not None:
            require(p != id, "Cykl w hierarchii kategorii.")
            parent = self.db.categories.find_one({"_id":p})
            require(parent is not None, "Nieznany rodzic.")
            p = parent["parent_id"]
        self.db.categories.update_one({"_id":id},{"$set":{"name":name.strip(),"parent_id":parent_id}})

    def delete_category(self, id):
        require(not self.db.categories.find_one({"parent_id":id}), "Kategoria ma podkategorie.")
        require(not self.db.products.find_one({"category_id":id}), "Kategoria ma produkty.")
        self.db.categories.delete_one({"_id":id})

    def list_products(self, include_inactive=False):
        query = {} if include_inactive else {"active":True}
        cats = {c["id"]:c["name"] for c in self.list_categories()}
        rows = [self._normal(d) for d in self.db.products.find(query).sort("_id",1)]
        for r in rows:
            r["category"] = cats.get(r["category_id"], "(brak)")
        return rows

    def get_product(self, id):
        return self._normal(self.db.products.find_one({"_id":id}))

    def add_product(self, name, category_id, description, price_cents):
        require(self.db.categories.find_one({"_id":category_id}) is not None, "Kategoria nie istnieje.")
        id = self._next("products")
        self.db.products.insert_one({"_id":id,"name":name.strip(),"category_id":category_id,"description":description,
                                     "price_cents":price_cents,"views":0,"purchases":0,"active":True})
        return id

    def update_product(self, id, name, category_id, description, price_cents):
        require(self.db.categories.find_one({"_id":category_id}) is not None,"Kategoria nie istnieje.")
        self.db.products.update_one({"_id":id},{"$set":{"name":name.strip(),"category_id":category_id,"description":description,"price_cents":price_cents,"active":True}})

    def delete_product(self, id):
        self.db.products.update_one({"_id":id},{"$set":{"active":False}})
        self.db.carts.update_many({}, {"$pull":{"items":{"product_id":id}}})

    def record_view(self, id):
        self.db.products.update_one({"_id":id,"active":True},{"$inc":{"views":1}})

    def list_users(self):
        return [self._normal(d,remove=("password_hash",)) for d in self.db.users.find().sort("_id",1)]

    def get_user_by_email(self, email):
        return self._normal(self.db.users.find_one({"email":email.lower().strip()}))

    def create_user(self, email, password_hash, full_name, role="klient", address=""):
        require(role in ROLES,"Nieznana rola.")
        id = self._next("users")
        self.db.users.insert_one({"_id":id,"email":email,"password_hash":password_hash,"full_name":full_name,"role":role,"address":address})
        return id

    def update_user(self, id, full_name, address, role):
        require(role in ROLES,"Nieznana rola.")
        self.db.users.update_one({"_id":id},{"$set":{"full_name":full_name,"address":address,"role":role}})

    def get_cart(self, user_id):
        cart = self.db.carts.find_one({"_id":user_id}) or {"items":[]}
        rows = []
        for item in cart["items"]:
            p = self.get_product(item["product_id"])
            if p:
                rows.append({"product_id":p["id"],"name":p["name"],"price_cents":p["price_cents"],"quantity":item["quantity"]})
        return rows

    def set_cart_item(self, user_id, product_id, quantity):
        require(quantity >= 0,"Ilość musi być nieujemna.")
        require(self.db.users.find_one({"_id":user_id}) is not None,"Nieznany użytkownik.")
        if quantity:
            p = self.get_product(product_id)
            require(p is not None and p["active"],"Produkt jest niedostępny.")
        cart = self.db.carts.find_one({"_id":user_id}) or {"items":[]}
        items = [x for x in cart["items"] if x["product_id"] != product_id]
        if quantity:
            items.append({"product_id":product_id,"quantity":quantity})
        self.db.carts.update_one({"_id":user_id},{"$set":{"items":items} },upsert=True)

    def checkout(self, user_id):
        # Uwaga: wersja demonstracyjna MongoDB standalone nie wspiera transakcji
        # wielodokumentowych. Odczyt koszyka, zapis zamówienia i aktualizacje
        # statystyk nie są atomowe. Patrz docs/limitations.md.
        cart = self.db.carts.find_one({"_id":user_id}) or {"items":[]}
        require(cart["items"],"Koszyk jest pusty.")
        lines = []
        for item in cart["items"]:
            p = self.get_product(item["product_id"])
            require(p and p["active"],"Produkt niedostępny.")
            require(item["quantity"] > 0,"Nieprawidłowa ilość.")
            lines.append({"product_id":p["id"],"name":p["name"],"quantity":item["quantity"],"unit_price_cents":p["price_cents"]})
        total = sum(l["quantity"]*l["unit_price_cents"] for l in lines)
        id = self._next("orders")
        self.db.orders.insert_one({"_id":id,"user_id":user_id,"created_at":datetime.now(timezone.utc).isoformat(timespec="seconds"),
                                   "status":"nowe","total_cents":total,"lines":lines})
        self.db.carts.update_one({"_id":user_id},{"$set":{"items":[]}})
        for item in lines:
            self.db.products.update_one({"_id":item["product_id"]},{"$inc":{"purchases":item["quantity"]}})
        return id

    def list_orders(self, user_id=None):
        query = {"user_id":user_id} if user_id is not None else {}
        emails = {u["id"]:u["email"] for u in self.list_users()}
        rows = [self._normal(d) for d in self.db.orders.find(query).sort("_id",-1)]
        for r in rows:
            r["customer"] = emails.get(r["user_id"], "(brak)")
        return rows

    def set_order_status(self, id, status):
        require(status in STATUSES,"Nieznany status.")
        self.db.orders.update_one({"_id":id},{"$set":{"status":status}})

    def list_rates(self):
        return [{"code":d["code"],"per_pln":d["per_pln"]} for d in self.db.rates.find({}, {"_id":0}).sort("code",1)]

    def save_rate(self, code, per_pln):
        self.db.rates.update_one({"code":code.upper()},{"$set":{"per_pln":str(per_pln)}},upsert=True)

    def delete_rate(self, code):
        require(code != "PLN","Nie można usunąć PLN.")
        self.db.rates.delete_one({"code":code})
