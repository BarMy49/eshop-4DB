# Przykłady zapytań do prezentacji w sprawozdaniu

## Relacyjna — SQLite

Ranking popularności produktów z liczbą sprzedanych sztuk:

```sql
SELECT p.nazwa, p.wskaznik_popularnosci, COALESCE(SUM(pz.ilosc), 0) AS sprzedane
FROM produkt p
LEFT JOIN pozycja_zamowienia pz ON pz.id_produktu = p.id_produktu
GROUP BY p.id_produktu, p.nazwa, p.wskaznik_popularnosci
ORDER BY p.wskaznik_popularnosci DESC;
```

Zamówienie ze szczegółami i ceną z chwili zakupu:

```sql
SELECT z.id_zamowienia, k.login, p.nazwa, pz.ilosc, pz.cena_w_momencie_zakupu,
       pz.ilosc * pz.cena_w_momencie_zakupu AS wartosc
FROM zamowienie z
JOIN klient k ON k.id_klienta = z.id_klienta
JOIN pozycja_zamowienia pz ON pz.id_zamowienia = z.id_zamowienia
JOIN produkt p ON p.id_produktu = pz.id_produktu
ORDER BY z.data_zlozenia DESC;
```

## Relacyjno-obiektowa — PostgreSQL

Rozwinięcie NESTED TABLE pozycji zamówienia i metoda `oblicz_wartosc`:

```sql
SELECT z.id_zamowienia, pr.nazwa, (p).ilosc, (p).cena_w_momencie_zakupu,
       eshop.oblicz_wartosc(p) AS wartosc
FROM eshop.zamowienie z
CROSS JOIN LATERAL unnest(z.pozycje) AS p
JOIN eshop.produkt pr ON pr.id_produktu = (p).produkt;   -- dereferencja REF Produkt_T
```

Wartość koszyka liczona metodą typu `koszyk_t` (tabela typowana — wiersz jest instancją typu):

```sql
SELECT k.login, eshop.oblicz_wartosc(ko) AS wartosc_koszyka
FROM eshop.koszyk ko JOIN eshop.klient k ON k.id_klienta = ko.klient;
```

Kontrola sumy zamówienia metodą `oblicz_sume`:

```sql
SELECT id_zamowienia, laczna_kwota, eshop.oblicz_sume(pozycje) AS przeliczona
FROM eshop.zamowienie;
```

## Obiektowa — ZODB / Python

Wewnątrz działającego adaptera ZODB (bez SQL i joinów):

```python
for klient in store.root["klienci"].values():
    for zamowienie in klient.zamowienia:
        print(klient.login, zamowienie.data_zlozenia, zamowienie.oblicz_sume())
        for poz in zamowienie.pozycje:
            print("  ", poz.produkt.kategoria.nazwa_kategorii, poz.produkt.nazwa, poz.ilosc, poz.oblicz_wartosc())
```

`klient.zamowienia`, `poz.produkt` i `produkt.kategoria` to bezpośrednie referencje na obiekty trwałe.

## NoSQL — MongoDB / mongosh

Zamówienia klienta z zagnieżdżonymi pozycjami:

```javascript
const k = db.klienci.findOne({ login: "klient" });
db.zamowienia.find({ klientId: k._id }, { dataZlozenia: 1, lacznaKwota: 1, pozycje: 1 });
```

Ranking popularności produktów:

```javascript
db.produkty.find({}, { nazwa: 1, wskaznikPopularnosci: 1 }).sort({ wskaznikPopularnosci: -1 });
```

Liczba sprzedanych sztuk (agregacja po zagnieżdżonych pozycjach):

```javascript
db.zamowienia.aggregate([
  { $unwind: "$pozycje" },
  { $group: { _id: "$pozycje.nazwaProduktu", sprzedane: { $sum: "$pozycje.ilosc" } } },
  { $sort: { sprzedane: -1 } }
]);
```

**Uwaga:** `mongosh` w kontenerze musi być uwierzytelniony. Wariant NoSQL aplikacji korzysta z PyMongo, a nie wywołuje tych komend bezpośrednio.
