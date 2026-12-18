"""ZODB: obiektowa baza danych — trwałe obiekty, referencje i metody.

Klasy odpowiadają diagramowi: Klient, Kategoria, Produkt, Koszyk, PozycjaKoszyka,
Zamowienie, PozycjaZamowienia. Nie ma SQL ani ORM: obiekty trzymają bezpośrednie
referencje do innych obiektów, a transakcja ZODB utrwala zmieniony graf.
"""
from __future__ import annotations

import uuid
from datetime import datetime
from decimal import Decimal
from pathlib import Path

from persistent import Persistent
from persistent.list import PersistentList
from BTrees.OOBTree import OOBTree
import transaction
from ZODB import DB, FileStorage

from eshop.core import from_decimal, require, to_decimal


# Klasy na poziomie modułu, aby ZODB (pickle) umiał odtworzyć graf obiektów.
class Kategoria(Persistent):
    def __init__(self, nazwa_kategorii: str):
        self.id_kategorii = uuid.uuid4()
        self.nazwa_kategorii = nazwa_kategorii
        self.produkty = PersistentList()          # List<Produkt>


class Produkt(Persistent):
    def __init__(self, kategoria: Kategoria, nazwa: str, opis: str, cena_pln: Decimal):
        self.id_produktu = uuid.uuid4()
        self.kategoria = kategoria                # referencja do Kategoria
        self.nazwa, self.opis, self.cena_pln = nazwa, opis, cena_pln
        self.wskaznik_popularnosci = 0


class PozycjaKoszyka(Persistent):
    def __init__(self, produkt: Produkt, ilosc: int):
        self.produkt, self.ilosc = produkt, ilosc

    def oblicz_wartosc(self) -> Decimal:
        return self.produkt.cena_pln * self.ilosc


class Koszyk(Persistent):
    def __init__(self, klient: "Klient"):
        self.id_koszyka = uuid.uuid4()
        self.klient = klient
        self.pozycje = PersistentList()           # List<PozycjaKoszyka>

    def _pozycja(self, p: Produkt):
        return next((x for x in self.pozycje if x.produkt is p), None)

    def dodaj_produkt(self, p: Produkt, ilosc: int) -> None:
        """Ustawia ilość danego produktu w koszyku (dodaje pozycję, jeśli jej nie ma)."""
        pozycja = self._pozycja(p)
        if pozycja is None:
            self.pozycje.append(PozycjaKoszyka(p, ilosc))
        else:
            pozycja.ilosc = ilosc

    def usun_produkt(self, p: Produkt) -> None:
        pozycja = self._pozycja(p)
        if pozycja is not None:
            self.pozycje.remove(pozycja)

    def oblicz_wartosc(self) -> Decimal:
        return sum((x.oblicz_wartosc() for x in self.pozycje), Decimal("0.00"))


class PozycjaZamowienia(Persistent):
    def __init__(self, produkt: Produkt, ilosc: int, cena_w_momencie_zakupu: Decimal):
        self.produkt, self.ilosc = produkt, ilosc
        self.cena_w_momencie_zakupu = cena_w_momencie_zakupu

    def oblicz_wartosc(self) -> Decimal:
        return self.cena_w_momencie_zakupu * self.ilosc


class Zamowienie(Persistent):
    def __init__(self, klient: "Klient", pozycje: list[PozycjaZamowienia]):
        self.id_zamowienia = uuid.uuid4()
        self.klient = klient
        self.data_zlozenia = datetime.now()
        self.pozycje = PersistentList(pozycje)    # List<PozycjaZamowienia>
        self.laczna_kwota = self.oblicz_sume()

    def oblicz_sume(self) -> Decimal:
        return sum((x.oblicz_wartosc() for x in self.pozycje), Decimal("0.00"))


class Klient(Persistent):
    def __init__(self, login, haslo_hash, imie, nazwisko, email):
        self.id_klienta = uuid.uuid4()
        self.login, self.haslo_hash = login, haslo_hash
        self.imie, self.nazwisko, self.email = imie, nazwisko, email
        self.koszyki = PersistentList()           # List<Koszyk>
        self.zamowienia = PersistentList()        # List<Zamowienie>


class ZODBStore:
    label = "ZODB · obiektowa"
    ROOTS = ("klienci", "kategorie", "produkty")  # indeksy OOBTree: str(UUID) -> obiekt

    def __init__(self, path: str):
        target = Path(path).expanduser().resolve()
        target.parent.mkdir(parents=True, exist_ok=True)
        self.storage = FileStorage.FileStorage(str(target))
        self.db = DB(self.storage)
        self.connection = self.db.open()
        self.root = self.connection.root()
        for key in self.ROOTS:
            if key not in self.root:
                self.root[key] = OOBTree()
        transaction.commit()

    def close(self):
        transaction.abort()
        self.connection.close()
        self.db.close()

    def _save(self):
        transaction.commit()

    def _get(self, kind, id):
        obj = self.root[kind].get(str(id))
        require(obj is not None, "Nie znaleziono obiektu.")
        return obj

    # --- Kategoria -------------------------------------------------------
    def list_categories(self):
        cats = sorted(self.root["kategorie"].values(), key=lambda c: c.nazwa_kategorii)
        return [{"id": str(c.id_kategorii), "name": c.nazwa_kategorii} for c in cats]

    def _name_free(self, name, current=None):
        require(not any(c.nazwa_kategorii == name and c is not current for c in self.root["kategorie"].values()),
                "Kategoria o tej nazwie już istnieje.")

    def add_category(self, name):
        self._name_free(name.strip())
        c = Kategoria(name.strip())
        self.root["kategorie"][str(c.id_kategorii)] = c
        self._save()
        return str(c.id_kategorii)

    def update_category(self, id, name):
        c = self._get("kategorie", id)
        self._name_free(name.strip(), c)
        c.nazwa_kategorii = name.strip()
        self._save()

    def delete_category(self, id):
        c = self._get("kategorie", id)
        require(not c.produkty, "Kategoria ma produkty.")
        del self.root["kategorie"][str(id)]
        self._save()

    # --- Produkt ---------------------------------------------------------
    @staticmethod
    def _product(p):
        return {"id": str(p.id_produktu), "category_id": str(p.kategoria.id_kategorii), "category": p.kategoria.nazwa_kategorii,
                "name": p.nazwa, "description": p.opis, "price_cents": from_decimal(p.cena_pln),
                "popularity": p.wskaznik_popularnosci}

    def list_products(self):
        return sorted((self._product(p) for p in self.root["produkty"].values()), key=lambda x: x["name"])

    def get_product(self, id):
        p = self.root["produkty"].get(str(id))
        return self._product(p) if p else None

    def add_product(self, name, category_id, description, price_cents):
        k = self._get("kategorie", category_id)
        p = Produkt(k, name.strip(), description, to_decimal(price_cents))
        k.produkty.append(p)
        self.root["produkty"][str(p.id_produktu)] = p
        self._save()
        return str(p.id_produktu)

    def update_product(self, id, name, category_id, description, price_cents):
        p = self._get("produkty", id)
        k = self._get("kategorie", category_id)
        if p.kategoria is not k:
            p.kategoria.produkty.remove(p)
            k.produkty.append(p)
            p.kategoria = k
        p.nazwa, p.opis, p.cena_pln = name.strip(), description, to_decimal(price_cents)
        self._save()

    def delete_product(self, id):
        p = self._get("produkty", id)
        for klient in self.root["klienci"].values():
            require(not any(x.produkt is p for z in klient.zamowienia for x in z.pozycje),
                    "Produkt występuje w zamówieniach — nie można go usunąć.")
        for klient in self.root["klienci"].values():
            for koszyk in klient.koszyki:
                koszyk.usun_produkt(p)
        p.kategoria.produkty.remove(p)
        del self.root["produkty"][str(id)]
        self._save()

    def record_view(self, id):
        p = self.root["produkty"].get(str(id))
        if p:
            p.wskaznik_popularnosci += 1
            self._save()

    # --- Klient ----------------------------------------------------------
    @staticmethod
    def _user(k, with_hash=False):
        u = {"id": str(k.id_klienta), "login": k.login, "first_name": k.imie, "last_name": k.nazwisko, "email": k.email}
        if with_hash:
            u["password_hash"] = k.haslo_hash
        return u

    def list_users(self):
        return sorted((self._user(k) for k in self.root["klienci"].values()), key=lambda x: x["login"])

    def _by_login(self, login):
        return next((k for k in self.root["klienci"].values() if k.login == login.strip().lower()), None)

    def get_user_by_login(self, login):
        k = self._by_login(login)
        return self._user(k, with_hash=True) if k else None

    def _email_free(self, email, current=None):
        require(not any(k.email == email and k is not current for k in self.root["klienci"].values()), "E-mail jest już zajęty.")

    def create_user(self, login, password_hash, first_name, last_name, email):
        require(self._by_login(login) is None, "Login jest już zajęty.")
        self._email_free(email)
        k = Klient(login, password_hash, first_name, last_name, email)
        self.root["klienci"][str(k.id_klienta)] = k
        self._save()
        return str(k.id_klienta)

    def update_user(self, id, first_name, last_name, email):
        k = self._get("klienci", id)
        self._email_free(email, k)
        k.imie, k.nazwisko, k.email = first_name, last_name, email
        self._save()

    # --- Koszyk ----------------------------------------------------------
    def _koszyk(self, klient, create=False):
        if not klient.koszyki and create:
            klient.koszyki.append(Koszyk(klient))
        return klient.koszyki[0] if klient.koszyki else None

    def get_cart(self, user_id):
        koszyk = self._koszyk(self._get("klienci", user_id))
        rows = [{"product_id": str(x.produkt.id_produktu), "name": x.produkt.nazwa,
                 "price_cents": from_decimal(x.produkt.cena_pln), "quantity": x.ilosc} for x in (koszyk.pozycje if koszyk else [])]
        return sorted(rows, key=lambda r: r["name"])

    def set_cart_item(self, user_id, product_id, quantity):
        require(quantity >= 0, "Ilość musi być nieujemna.")
        klient = self._get("klienci", user_id)
        p = self.root["produkty"].get(str(product_id))
        if quantity == 0:
            koszyk = self._koszyk(klient)
            if koszyk and p:
                koszyk.usun_produkt(p)
        else:
            require(p is not None, "Produkt jest niedostępny.")
            self._koszyk(klient, create=True).dodaj_produkt(p, quantity)
        self._save()

    # --- Zamowienie ------------------------------------------------------
    def checkout(self, user_id):
        klient = self._get("klienci", user_id)
        koszyk = self._koszyk(klient)
        require(koszyk is not None and bool(koszyk.pozycje), "Koszyk jest pusty.")
        try:
            pozycje = [PozycjaZamowienia(x.produkt, x.ilosc, x.produkt.cena_pln) for x in koszyk.pozycje]
            zamowienie = Zamowienie(klient, pozycje)
            klient.zamowienia.append(zamowienie)
            for x in pozycje:
                x.produkt.wskaznik_popularnosci += x.ilosc
            del koszyk.pozycje[:]
            self._save()
        except Exception:
            transaction.abort()
            raise
        return str(zamowienie.id_zamowienia)

    def list_orders(self, user_id=None):
        klienci = [self._get("klienci", user_id)] if user_id is not None else list(self.root["klienci"].values())
        rows = []
        for k in klienci:
            for z in k.zamowienia:
                rows.append({"id": str(z.id_zamowienia), "user_id": str(k.id_klienta), "customer": k.login,
                             "created_at": z.data_zlozenia.isoformat(sep=" ", timespec="seconds"),
                             "total_cents": from_decimal(z.laczna_kwota),
                             "lines": [{"product_id": str(x.produkt.id_produktu), "name": x.produkt.nazwa, "quantity": x.ilosc,
                                        "unit_price_cents": from_decimal(x.cena_w_momencie_zakupu)} for x in z.pozycje]})
        return sorted(rows, key=lambda r: r["created_at"], reverse=True)
