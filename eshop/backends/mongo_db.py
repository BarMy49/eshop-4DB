"""MongoDB: 5 kolekcji (klienci, kategorie, produkty, koszyki, zamowienia).

Pozycje koszyka i zamówienia są zagnieżdżonymi tablicami dokumentów;
pozostałe powiązania to referencje ObjectId (klientId, kategoriaId, produktId).
"""
from __future__ import annotations

from datetime import datetime, timezone

from eshop.core import ShopError, from_decimal, require, to_decimal


class MongoStore:
    label = "MongoDB · NoSQL"

    def __init__(self, uri: str, db_name: str, client=None):
        from pymongo import MongoClient
        self.client = client or MongoClient(uri, serverSelectionTimeoutMS=4000)
        self.client.admin.command("ping")
        self.db = self.client[db_name]
        self.db.klienci.create_index("login", unique=True)
        self.db.klienci.create_index("email", unique=True)
        self.db.kategorie.create_index("nazwaKategorii", unique=True)
        self.db.produkty.create_index("kategoriaId")
        self.db.koszyki.create_index("klientId")
        self.db.zamowienia.create_index("klientId")

    def close(self):
        self.client.close()

    @staticmethod
    def _oid(id):
        from bson import ObjectId
        from bson.errors import InvalidId
        try:
            return ObjectId(str(id))
        except (InvalidId, TypeError) as exc:
            raise ShopError("Niepoprawny identyfikator.") from exc

    @staticmethod
    def _money(cents):
        from bson.decimal128 import Decimal128
        return Decimal128(to_decimal(cents))

    # --- kategorie -------------------------------------------------------
    def list_categories(self):
        return [{"id": str(d["_id"]), "name": d["nazwaKategorii"]} for d in self.db.kategorie.find().sort("nazwaKategorii", 1)]

    def add_category(self, name):
        return str(self.db.kategorie.insert_one({"nazwaKategorii": name.strip()}).inserted_id)

    def update_category(self, id, name):
        self.db.kategorie.update_one({"_id": self._oid(id)}, {"$set": {"nazwaKategorii": name.strip()}})

    def delete_category(self, id):
        oid = self._oid(id)
        require(not self.db.produkty.find_one({"kategoriaId": oid}), "Kategoria ma produkty.")
        self.db.kategorie.delete_one({"_id": oid})

    # --- produkty --------------------------------------------------------
    def _product(self, d, cats=None):
        if d is None:
            return None
        if cats is None:
            c = self.db.kategorie.find_one({"_id": d["kategoriaId"]})
            category = c["nazwaKategorii"] if c else "(brak)"
        else:
            category = cats.get(d["kategoriaId"], "(brak)")
        return {"id": str(d["_id"]), "category_id": str(d["kategoriaId"]), "category": category,
                "name": d["nazwa"], "description": d.get("opis", ""), "price_cents": from_decimal(d["cenaPLN"]),
                "popularity": d.get("wskaznikPopularnosci", 0)}

    def list_products(self):
        cats = {c["_id"]: c["nazwaKategorii"] for c in self.db.kategorie.find()}
        return [self._product(d, cats) for d in self.db.produkty.find().sort("nazwa", 1)]

    def get_product(self, id):
        try:
            return self._product(self.db.produkty.find_one({"_id": self._oid(id)}))
        except ShopError:
            return None

    def _category_oid(self, category_id):
        oid = self._oid(category_id)
        require(self.db.kategorie.find_one({"_id": oid}) is not None, "Kategoria nie istnieje.")
        return oid

    def add_product(self, name, category_id, description, price_cents):
        doc = {"kategoriaId": self._category_oid(category_id), "nazwa": name.strip(), "opis": description,
               "cenaPLN": self._money(price_cents), "wskaznikPopularnosci": 0}
        return str(self.db.produkty.insert_one(doc).inserted_id)

    def update_product(self, id, name, category_id, description, price_cents):
        self.db.produkty.update_one({"_id": self._oid(id)}, {"$set": {
            "kategoriaId": self._category_oid(category_id), "nazwa": name.strip(), "opis": description,
            "cenaPLN": self._money(price_cents)}})

    def delete_product(self, id):
        oid = self._oid(id)
        require(not self.db.zamowienia.find_one({"pozycje.produktId": oid}), "Produkt występuje w zamówieniach — nie można go usunąć.")
        self.db.koszyki.update_many({}, {"$pull": {"pozycje": {"produktId": oid}}})
        self.db.produkty.delete_one({"_id": oid})

    def record_view(self, id):
        self.db.produkty.update_one({"_id": self._oid(id)}, {"$inc": {"wskaznikPopularnosci": 1}})

    # --- klienci ---------------------------------------------------------
    @staticmethod
    def _user(d, with_hash=False):
        if d is None:
            return None
        u = {"id": str(d["_id"]), "login": d["login"], "first_name": d["imie"], "last_name": d["nazwisko"], "email": d["email"]}
        if with_hash:
            u["password_hash"] = d["hasloHash"]
        return u

    def list_users(self):
        return [self._user(d) for d in self.db.klienci.find().sort("login", 1)]

    def get_user_by_login(self, login):
        return self._user(self.db.klienci.find_one({"login": login.strip().lower()}), with_hash=True)

    def create_user(self, login, password_hash, first_name, last_name, email):
        doc = {"login": login, "hasloHash": password_hash, "imie": first_name, "nazwisko": last_name, "email": email}
        return str(self.db.klienci.insert_one(doc).inserted_id)

    def update_user(self, id, first_name, last_name, email):
        self.db.klienci.update_one({"_id": self._oid(id)}, {"$set": {"imie": first_name, "nazwisko": last_name, "email": email}})

    # --- koszyki ---------------------------------------------------------
    def _cart(self, user_id):
        return self.db.koszyki.find_one({"klientId": self._oid(user_id)}, sort=[("_id", 1)])

    def get_cart(self, user_id):
        cart = self._cart(user_id)
        rows = []
        for item in (cart or {}).get("pozycje", []):
            p = self.db.produkty.find_one({"_id": item["produktId"]})
            if p:
                rows.append({"product_id": str(p["_id"]), "name": p["nazwa"], "price_cents": from_decimal(p["cenaPLN"]), "quantity": item["ilosc"]})
        return sorted(rows, key=lambda r: r["name"])

    def set_cart_item(self, user_id, product_id, quantity):
        require(quantity >= 0, "Ilość musi być nieujemna.")
        uid, pid = self._oid(user_id), self._oid(product_id)
        cart = self._cart(user_id)
        if cart is None:
            if quantity == 0:
                return
            require(self.db.klienci.find_one({"_id": uid}) is not None, "Nieznany klient.")
            cart = {"_id": self.db.koszyki.insert_one({"klientId": uid, "pozycje": []}).inserted_id}
        if quantity == 0:
            self.db.koszyki.update_one({"_id": cart["_id"]}, {"$pull": {"pozycje": {"produktId": pid}}})
            return
        require(self.db.produkty.find_one({"_id": pid}) is not None, "Produkt jest niedostępny.")
        updated = self.db.koszyki.update_one({"_id": cart["_id"], "pozycje.produktId": pid}, {"$set": {"pozycje.$.ilosc": quantity}})
        if not updated.matched_count:
            self.db.koszyki.update_one({"_id": cart["_id"]}, {"$push": {"pozycje": {"produktId": pid, "ilosc": quantity}}})

    # --- zamówienia ------------------------------------------------------
    def checkout(self, user_id):
        # MongoDB standalone nie wspiera transakcji wielodokumentowych:
        # zapis zamówienia, czyszczenie koszyka i liczniki nie są atomowe (docs/limitations.md).
        cart = self._cart(user_id)
        require(cart is not None and cart.get("pozycje"), "Koszyk jest pusty.")
        pozycje, total = [], 0
        for item in cart["pozycje"]:
            p = self.db.produkty.find_one({"_id": item["produktId"]})
            require(p is not None, "Produkt niedostępny.")
            price = from_decimal(p["cenaPLN"])
            total += price * item["ilosc"]
            pozycje.append({"produktId": p["_id"], "nazwaProduktu": p["nazwa"], "ilosc": item["ilosc"],
                            "cenaWMomencieZakupu": self._money(price)})
        order = {"klientId": cart["klientId"], "dataZlozenia": datetime.now(timezone.utc),
                 "lacznaKwota": self._money(total), "pozycje": pozycje}
        order_id = self.db.zamowienia.insert_one(order).inserted_id
        self.db.koszyki.update_one({"_id": cart["_id"]}, {"$set": {"pozycje": []}})
        for line in pozycje:
            self.db.produkty.update_one({"_id": line["produktId"]}, {"$inc": {"wskaznikPopularnosci": line["ilosc"]}})
        return str(order_id)

    def list_orders(self, user_id=None):
        query = {"klientId": self._oid(user_id)} if user_id is not None else {}
        logins = {d["_id"]: d["login"] for d in self.db.klienci.find({}, {"login": 1})}
        rows = []
        for d in self.db.zamowienia.find(query).sort("dataZlozenia", -1):
            rows.append({"id": str(d["_id"]), "user_id": str(d["klientId"]), "customer": logins.get(d["klientId"], "(brak)"),
                         "created_at": d["dataZlozenia"].isoformat(sep=" ", timespec="seconds"),
                         "total_cents": from_decimal(d["lacznaKwota"]),
                         "lines": [{"product_id": str(x["produktId"]), "name": x["nazwaProduktu"], "quantity": x["ilosc"],
                                    "unit_price_cents": from_decimal(x["cenaWMomencieZakupu"])} for x in d["pozycje"]]})
        return rows
