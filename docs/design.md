# Dokumentacja projektowa — sklep internetowy, 4 modele baz danych

## 1. Wspólny model dziedziny

Wszystkie cztery warianty implementują ten sam model z diagramów projektu — **siedem klas / encji**:

| Encja | Atrybuty |
|---|---|
| Klient | ID_Klienta, Login, Haslo_Hash, Imie, Nazwisko, Email |
| Kategoria | ID_Kategorii, Nazwa_Kategorii |
| Produkt | ID_Produktu, Kategoria (→ Kategoria), Nazwa, Opis, Cena_PLN, Wskaznik_Popularnosci |
| Koszyk | ID_Koszyka, Klient (→ Klient), Pozycje |
| Pozycja koszyka | Produkt (→ Produkt), Ilosc |
| Zamowienie | ID_Zamowienia, Klient (→ Klient), Data_Zlozenia, Laczna_Kwota, Pozycje |
| Pozycja zamówienia | Produkt (→ Produkt), Ilosc, Cena_W_Momencie_Zakupu |

**Liczności:** Klient 1 — 0..* Zamowienie, Klient 1 — 0..* Koszyk, Kategoria 1 — 0..* Produkt, Zamowienie 1 ◆ 0..* Pozycja zamówienia, Koszyk 1 ◆ 0..* Pozycja koszyka, każda pozycja 0..* — 1 Produkt.

**Zasady biznesowe:**

- Identyfikatory to UUID (w MongoDB `ObjectId`). Ceny w PLN z dwoma miejscami po przecinku (`NUMBER(10,2)` / `NUMERIC(10,2)` / `Decimal` / `Decimal128`).
- `Cena_W_Momencie_Zakupu` kopiuje cenę produktu przy składaniu zamówienia — późniejsza zmiana ceny nie zmienia historii.
- `Laczna_Kwota` = suma `Ilosc × Cena_W_Momencie_Zakupu` (metoda `obliczSume`).
- `Wskaznik_Popularnosci`: +1 za każde wyświetlenie szczegółów produktu, +N za N sprzedanych sztuk.
- Klient może mieć wiele koszyków (0..*); aplikacja używa pierwszego, tworząc go przy pierwszym dodaniu produktu. Po złożeniu zamówienia pozycje koszyka są czyszczone.
- Produktu występującego w zamówieniu nie można usunąć (pozycja zamówienia wskazuje produkt). Usunięcie produktu usuwa go z koszyków.
- Kategorii z produktami nie można usunąć.
- Schematy nie mają roli użytkownika ani kursów walut. Administratora wskazuje konfiguracja (`ESHOP_ADMINS`, domyślnie login `admin`), a kursy walut do podglądu cen są stałą aplikacji (`eshop/core.py: RATES`).

## 2. Relacyjna baza danych — SQLite

Model relacyjny odpowiada diagramowi relacyjno-obiektowemu: REF zamienia się w klucz obcy, a NESTED TABLE w osobną tabelę pozycji.

```mermaid
erDiagram
    KLIENT ||--o{ ZAMOWIENIE : sklada
    KLIENT ||--o{ KOSZYK : posiada
    KATEGORIA ||--o{ PRODUKT : zawiera
    ZAMOWIENIE ||--o{ POZYCJA_ZAMOWIENIA : zawiera
    KOSZYK ||--o{ POZYCJA_KOSZYKA : zawiera
    PRODUKT ||--o{ POZYCJA_ZAMOWIENIA : referencja
    PRODUKT ||--o{ POZYCJA_KOSZYKA : referencja

    KLIENT {
        text id_klienta PK
        text login UK
        text haslo_hash
        text imie
        text nazwisko
        text email UK
    }
    KATEGORIA {
        text id_kategorii PK
        text nazwa_kategorii UK
    }
    PRODUKT {
        text id_produktu PK
        text id_kategorii FK
        text nazwa
        text opis
        numeric cena_pln
        int wskaznik_popularnosci
    }
    KOSZYK {
        text id_koszyka PK
        text id_klienta FK
    }
    POZYCJA_KOSZYKA {
        text id_koszyka PK,FK
        text id_produktu PK,FK
        int ilosc
    }
    ZAMOWIENIE {
        text id_zamowienia PK
        text id_klienta FK
        text data_zlozenia
        numeric laczna_kwota
    }
    POZYCJA_ZAMOWIENIA {
        text id_zamowienia PK,FK
        text id_produktu PK,FK
        int ilosc
        numeric cena_w_momencie_zakupu
    }
```

- 7 tabel, klucze główne UUID, klucze obce z `ON DELETE RESTRICT/CASCADE`, `CHECK` na kwotach i ilościach, indeksy na kluczach obcych.
- Pozycje mają klucz złożony `(id_koszyka, id_produktu)` / `(id_zamowienia, id_produktu)`.
- `checkout` to jedna transakcja `BEGIN IMMEDIATE`: zamówienie, pozycje, wskaźnik popularności, wyczyszczenie koszyka.

**DDL:** `eshop/schemas/01_relational_sqlite.sql`.

## 3. Relacyjno-obiektowa baza danych — PostgreSQL

Diagram używa notacji Oracle (`REF`, `NESTED TABLE`, `VARCHAR2`). W PostgreSQL odpowiedniki to:

| Diagram | PostgreSQL |
|---|---|
| `Klient_T`, `Produkt_T`, … (typ obiektowy) | `CREATE TYPE eshop.klient_t AS (...)` |
| tabela obiektów | `CREATE TABLE eshop.klient OF eshop.klient_t` (tabela typowana) |
| `REF Klient_T` | kolumna `uuid` z identyfikatorem obiektu + `FOREIGN KEY` do tabeli obiektów |
| `Pozycje_Zamowienia_Tab` (NESTED TABLE) | `CREATE DOMAIN eshop.pozycje_zamowienia_tab AS eshop.pozycja_zamowienia_t[]` |
| REF w pozycjach zagnieżdżonych | trigger `sprawdz_ref_produktow` (tablic nie obejmuje FK) |
| metody `obliczWartosc`, `obliczSume` | funkcje `eshop.oblicz_wartosc(...)`, `eshop.oblicz_sume(...)` |
| `VARCHAR2` / `NUMBER(10,2)` / `TIMESTAMP` | `varchar` / `numeric(10,2)` / `timestamp` |

```mermaid
classDiagram
    class klient_t {
        id_klienta: uuid
        login, haslo_hash, imie, nazwisko, email: varchar
    }
    class kategoria_t {
        id_kategorii: uuid
        nazwa_kategorii: varchar
    }
    class produkt_t {
        id_produktu: uuid
        kategoria: REF kategoria_t
        nazwa: varchar
        opis: text
        cena_pln: numeric(10,2)
        wskaznik_popularnosci: integer
    }
    class koszyk_t {
        id_koszyka: uuid
        klient: REF klient_t
        pozycje: pozycje_koszyka_tab
    }
    class zamowienie_t {
        id_zamowienia: uuid
        klient: REF klient_t
        data_zlozenia: timestamp
        laczna_kwota: numeric(10,2)
        pozycje: pozycje_zamowienia_tab
    }
    class pozycja_koszyka_t {
        produkt: REF produkt_t
        ilosc: integer
    }
    class pozycja_zamowienia_t {
        produkt: REF produkt_t
        ilosc: integer
        cena_w_momencie_zakupu: numeric(10,2)
    }
    klient_t "1" <-- "0..*" zamowienie_t : REF
    klient_t "1" <-- "0..*" koszyk_t : REF
    kategoria_t "1" <-- "0..*" produkt_t : REF
    zamowienie_t "1" *-- "0..*" pozycja_zamowienia_t : NESTED TABLE
    koszyk_t "1" *-- "0..*" pozycja_koszyka_t : NESTED TABLE
    produkt_t "1" <-- "0..*" pozycja_zamowienia_t : REF
    produkt_t "1" <-- "0..*" pozycja_koszyka_t : REF
```

- 5 tabel obiektów (`klient`, `kategoria`, `produkt`, `koszyk`, `zamowienie`); pozycje istnieją wyłącznie wewnątrz rodzica.
- `checkout` buduje tablicę `pozycja_zamowienia_t` w SQL z koszyka, liczy `laczna_kwota` funkcją `oblicz_sume` i działa w jednej transakcji.

**DDL:** `eshop/schemas/02_object_relational_postgres.sql`.

## 4. Obiektowa baza danych — ZODB

Klasy Pythona dziedziczące po `persistent.Persistent`, 1:1 z diagramem obiektowym.

```mermaid
classDiagram
    class Klient {
        id_klienta: UUID
        login, haslo_hash, imie, nazwisko, email: str
        koszyki: List~Koszyk~
        zamowienia: List~Zamowienie~
    }
    class Kategoria {
        id_kategorii: UUID
        nazwa_kategorii: str
        produkty: List~Produkt~
    }
    class Produkt {
        id_produktu: UUID
        kategoria: Kategoria
        nazwa, opis: str
        cena_pln: Decimal
        wskaznik_popularnosci: int
    }
    class Koszyk {
        id_koszyka: UUID
        klient: Klient
        pozycje: List~PozycjaKoszyka~
        dodaj_produkt(p, ilosc)
        usun_produkt(p)
        oblicz_wartosc() Decimal
    }
    class Zamowienie {
        id_zamowienia: UUID
        klient: Klient
        data_zlozenia: datetime
        laczna_kwota: Decimal
        pozycje: List~PozycjaZamowienia~
        oblicz_sume() Decimal
    }
    class PozycjaKoszyka {
        produkt: Produkt
        ilosc: int
        oblicz_wartosc() Decimal
    }
    class PozycjaZamowienia {
        produkt: Produkt
        ilosc: int
        cena_w_momencie_zakupu: Decimal
        oblicz_wartosc() Decimal
    }
    Klient "1" -- "0..*" Zamowienie : sklada
    Klient "1" -- "0..*" Koszyk : posiada
    Kategoria "1" -- "0..*" Produkt : zawiera
    Zamowienie "1" *-- "0..*" PozycjaZamowienia : zawiera
    Koszyk "1" *-- "0..*" PozycjaKoszyka : zawiera
    PozycjaZamowienia "0..*" --> "1" Produkt : referencja
    PozycjaKoszyka "0..*" --> "1" Produkt : referencja
```

- Powiązania to bezpośrednie referencje obiektowe w obu kierunkach (`Klient.zamowienia` ↔ `Zamowienie.klient`, `Kategoria.produkty` ↔ `Produkt.kategoria`).
- Korzeń bazy ma trzy indeksy `OOBTree` (`klienci`, `kategorie`, `produkty`, klucz = UUID). Koszyki i zamówienia osiąga się wyłącznie przez graf obiektów klienta.
- Logika jest w metodach klas (`Koszyk.dodaj_produkt`, `Zamowienie.oblicz_sume`, …); `transaction.commit()` utrwala zmieniony graf.

**Implementacja:** `eshop/backends/zodb_db.py`.

## 5. Baza NoSQL — MongoDB

Pięć kolekcji zgodnie z diagramem NoSQL:

| Kolekcja | Pola | Indeksy |
|---|---|---|
| `klienci` | `_id: ObjectId`, `login`, `hasloHash`, `imie`, `nazwisko`, `email` | `login` (unikalny), `email` (unikalny) |
| `kategorie` | `_id: ObjectId`, `nazwaKategorii` | `nazwaKategorii` (unikalny) |
| `produkty` | `_id`, `kategoriaId: ObjectId`, `nazwa`, `opis`, `cenaPLN: Decimal128`, `wskaznikPopularnosci: Int32` | `kategoriaId` |
| `koszyki` | `_id`, `klientId: ObjectId`, `pozycje: [PozycjaKoszyka]` | `klientId` |
| `zamowienia` | `_id`, `klientId`, `dataZlozenia: Date`, `lacznaKwota: Decimal128`, `pozycje: [PozycjaZamowienia]` | `klientId` |

`PozycjaKoszyka = {produktId, ilosc}`, `PozycjaZamowienia = {produktId, nazwaProduktu, ilosc, cenaWMomencieZakupu}` — dokumenty zagnieżdżone (kompozycja na diagramie). Pozostałe powiązania to referencje `ObjectId`.

Przykładowy dokument `zamowienia`:

```json
{
  "_id": ObjectId("665f..."),
  "klientId": ObjectId("665e..."),
  "dataZlozenia": ISODate("2026-12-18T19:00:00Z"),
  "lacznaKwota": NumberDecimal("8.98"),
  "pozycje": [
    { "produktId": ObjectId("665d..."), "nazwaProduktu": "Mleko 2% 1 l", "ilosc": 2, "cenaWMomencieZakupu": NumberDecimal("4.49") }
  ]
}
```

- `nazwaProduktu` jest migawką — historia zamówienia nie wymaga odczytu produktu.
- MongoDB działa w trybie standalone, więc checkout nie jest transakcją wielodokumentową (`docs/limitations.md`).

**Implementacja:** `eshop/backends/mongo_db.py`.

## 6. Porównanie modeli

| Kryterium | SQLite (relacyjna) | PostgreSQL (rel.-ob.) | ZODB (obiektowa) | MongoDB (NoSQL) |
|---|---|---|---|---|
| Liczba tabel / kolekcji | 7 tabel | 5 tabel obiektów + 7 typów | 7 klas, 3 indeksy w korzeniu | 5 kolekcji |
| Pozycje zamówienia | tabela `pozycja_zamowienia` | tablica `pozycja_zamowienia_t[]` w wierszu | obiekty `PozycjaZamowienia` | zagnieżdżone `pozycje[]` |
| Powiązania | FK | REF (uuid + FK), trigger dla tablic | referencje obiektowe | `ObjectId` |
| Metody obliczeniowe | zapytania SQL | funkcje na typach | metody klas | w aplikacji |
| Transakcyjny checkout | tak | tak | tak | **nie** (standalone) |

## 7. Scenariusz porównawczy na zajęcia

1. Dla każdej bazy osobno: **Dane demo**.
2. Otwórz szczegóły produktu — wskaźnik popularności rośnie o 1.
3. Zaloguj się jako `klient`, dodaj 2 sztuki produktu do koszyka, złóż zamówienie (wskaźnik rośnie o 2).
4. Zaloguj się jako `admin`, zmień cenę produktu.
5. Otwórz zamówienie — widoczna **stara** cena z chwili zakupu.
6. Zmień walutę na EUR i porównaj kwoty.
7. Porównaj strukturę: tabela `pozycja_zamowienia` w SQLite, kolumna `pozycje` typu `pozycje_zamowienia_tab` w PostgreSQL, `Zamowienie.pozycje` w ZODB, tablica `pozycje[]` w dokumencie MongoDB.
