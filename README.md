# E-Shop: 4 bazy danych + wspólna aplikacja TUI

Projekt na **DBwAS**: cztery działające warianty trwałości danych, jedna aplikacja sklepu w terminalu, przełączanie silnika **bez restartu**.

## Technologie

| Wariant | Silnik | Rzeczywista struktura fizyczna | Plik projektu |
|---|---|---|---|
| Relacyjna | SQLite | 7 tabel: `klient`, `kategoria`, `produkt`, `koszyk`, `pozycja_koszyka`, `zamowienie`, `pozycja_zamowienia` | `eshop/schemas/01_relational_sqlite.sql` |
| Relacyjno-obiektowa | PostgreSQL 17 | 7 typów (`klient_t`, …, `pozycja_zamowienia_t`), 5 tabel typowanych, REF (uuid + FK), NESTED TABLE (tablice typów), funkcje-metody | `eshop/schemas/02_object_relational_postgres.sql` |
| Obiektowa | ZODB | klasy `Klient`, `Kategoria`, `Produkt`, `Koszyk`, `PozycjaKoszyka`, `Zamowienie`, `PozycjaZamowienia` z referencjami i metodami | `eshop/backends/zodb_db.py` |
| NoSQL | MongoDB 7 | 5 kolekcji: `klienci`, `kategorie`, `produkty`, `koszyki`, `zamowienia` (pozycje zagnieżdżone) | `eshop/backends/mongo_db.py` |

Wszystkie cztery schematy odpowiadają diagramom projektu — opis i diagramy w [`docs/design.md`](docs/design.md).

**Ważne:** każda implementacja przechowuje własne dane. Zmiana silnika nie kopiuje danych. Zalogowany użytkownik pozostaje zalogowany, jeśli w nowej bazie istnieje konto o tym samym loginie (ID pochodzi z nowej bazy, hasło nie jest ponownie sprawdzane); w przeciwnym razie następuje wylogowanie. Przełączenie pozwala wykonywać identyczne operacje w czterech modelach danych.

## Uruchomienie — Windows 11 (PowerShell)

Wymagania: Python 3.11–3.13, Docker Desktop (dla PostgreSQL i MongoDB), PowerShell, terminal co najmniej ~100 × 30.

```powershell
cd eshop-4db
Copy-Item .env.example .env
py -3 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e "."
docker compose up -d
.\.venv\Scripts\python.exe -m eshop.app
```

Przy `py -3` musi być zainstalowany zgodny Python. Jeśli Python nie jest dodany do launchera, użyj pełnej ścieżki do python.exe. W PowerShell 7 uruchomienie można uprościć do `./run.ps1` po jednokrotnej instalacji pakietów.

## Uruchomienie — Fedora / Linux

```bash
cd eshop-4db
cp .env.example .env
python3 -m venv .venv
.venv/bin/python -m pip install -e .
docker compose up -d
.venv/bin/python -m eshop.app
```

Jeśli nie chcesz uruchamiać Dockera, **SQLite i ZODB działają lokalnie**. PostgreSQL i MongoDB wymagają dostępnego serwera.

### Konfiguracja `.env`

Skopiuj `.env.example` i zmień hasła przed uruchomieniem. `POSTGRES_PASSWORD` / `MONGO_INITDB_ROOT_PASSWORD` konfigurują kontenery; **odpowiednio zmień też** wartości hasła w `ESHOP_PG_DSN` i `ESHOP_MONGO_URI`. Po zmianie portów zmień je również w URI/DSN. `POSTGRES_PORT` i `MONGO_PORT` są wystawiane **tylko na 127.0.0.1** komputera hosta.

Jeśli zmienisz hasło *po utworzeniu wolumenów*, Postgres/MongoDB nie zmieni istniejącego hasła automatycznie. Trzeba zmienić je w DB lub celowo usunąć wolumeny (to niszczy dane): `docker compose down -v`.

Ścieżki `ESHOP_SQLITE_PATH` i `ESHOP_ZODB_PATH` są względne wobec bieżącego katalogu roboczego. Uruchamiaj aplikację z katalogu `eshop-4db`.

### Szybka ścieżka demonstracyjna

1. Uruchom TUI — domyślnie aktywna jest lokalna **SQLite**.
2. Wybierz przycisk **Dane demo** i zaakceptuj potwierdzenie. Dane nie kasują istniejących rekordów; ponowne uruchomienie jest idempotentne dla nazw produktów, kategorii i kont demonstracyjnych.
3. Zaloguj się loginem `admin` (administrator) lub `klient`. Hasło dla obu: **`Demo123!change`**.
4. Przejdź do produktów, wybierz pozycję, kliknij **Do koszyka +**, przejdź do koszyka i wybierz **Złóż zamówienie**.
5. Na górze wybierz **Relacyjno-obiektowa · PostgreSQL**, **Obiektowa · ZODB** lub **NoSQL · MongoDB**. Dla każdej bazy wczytaj osobno **Dane demo**. Po przełączeniu pozostajesz zalogowany, o ile konto o tym loginie istnieje w nowej bazie.
6. Porównaj produkty, kategorie, zagnieżdżone zamówienia, zmiany cen, wskaźnik popularności i ceny w innych walutach.

**Nie używaj loginów demonstracyjnych na publicznym serwerze.** Nie ma samodzielnego serwera WWW — TUI jest programem lokalnym, służącym do prezentacji modeli danych.

## Funkcje aplikacji TUI

- Przełączanie aktywnej bazy z listy rozwijanej oraz `Ctrl+1` (SQLite), `Ctrl+2` (PostgreSQL), `Ctrl+3` (ZODB), `Ctrl+4` (MongoDB).
- Rejestracja (login, imię, nazwisko, e-mail), logowanie loginem, wylogowanie, aktualizacja profilu; hasła PBKDF2-SHA256 z losową solą.
- Kategorie i produkty (dodaj/edytuj/usuń — administrator), katalog i opisy.
- Koszyk z modyfikowaniem ilości oraz składanie zamówień.
- Historia zamówień z ceną z chwili zakupu.
- Wskaźnik popularności: +1 za wyświetlenie szczegółów, +N za N sprzedanych sztuk.
- Podgląd cen w EUR/USD/GBP (stałe kursy w `eshop/core.py`, nie w bazie).
- Podgląd i edycja danych klientów przez administratora. Administratorzy: loginy z `ESHOP_ADMINS` w `.env` (domyślnie `admin`).
- Potwierdzenia operacji destrukcyjnych i walidacja danych.

## Architektura

```text
                 +--------------------------------------+
                 |           TUI: Textual              |
                 | produkty/kategorie/koszyk/konta/... |
                 +------------------+-------------------+
                                    |
                           wspólny kontrakt API
                                    |
              +---------------------+---------------------+
              |                     |                     |
        +-----v------+  +-----------v------+  +-----------v----+  +----------------+
        | SQLiteStore|  | PostgresORStore  |  | ZODBStore      |  | MongoStore     |
        +-----+------+  +-----------+------+  +-----------+----+  +-------+--------+
              |                     |                     |               |
        plik SQLite          PostgreSQL 17           FileStorage         MongoDB 7
       tabele i FK         typy złożone/SQL         graf obiektów       dokumenty
```

Adaptery mają ten sam interfejs (`list_products`, `get_cart`, `checkout`, `list_orders` itd.) i w każdej chwili tylko **jeden aktywny** adapter. `eshop/core.py` zawiera wspólną walidację, formatowanie kwot i dane demo. Zakres i diagramy czterech projektów: [`docs/design.md`](docs/design.md).

## Diagnostyka dostępności baz

```bash
python -m eshop.smoke --backend all           # sprawdza połączenia i odczyt
python -m eshop.smoke --backend all --write   # UWAGA: dodaje demonstracyjne zamówienia
```

Przykłady zapytań do pokazania na zajęciach: [`docs/query_examples.md`](docs/query_examples.md).

## Testy

```bash
.venv/bin/python -m pytest -q tests              # Linux
.\.venv\Scripts\python.exe -m pytest -q tests     # Windows
```

Do tego potrzebujesz `pip install -e ".[dev]"`. Te same testy uruchamiane są na każdym adapterze: SQLite i ZODB zawsze, MongoDB przez `mongomock` (lub prawdziwy serwer: `ESHOP_TEST_MONGO_URI`), PostgreSQL po ustawieniu `ESHOP_TEST_PG_DSN` (**test usuwa schemat `eshop` w tej bazie** — użyj osobnej bazy testowej).

## Struktura repozytorium

```text
eshop-4db/
├── .env.example
├── compose.yaml
├── pyproject.toml
├── README.md
├── eshop/
│   ├── app.py                  # TUI
│   ├── smoke.py                # diagnostyka
│   ├── theme.tcss              # stylizacja
│   ├── core.py                 # logika wspólna, demo
│   ├── backends/
│   │   ├── sqlite_db.py        # relacyjna
│   │   ├── postgres_or.py      # relacyjno-obiektowa
│   │   ├── zodb_db.py          # obiektowa
│   │   └── mongo_db.py         # NoSQL
│   └── schemas/
│       ├── 01_relational_sqlite.sql
│       └── 02_object_relational_postgres.sql
├── docs/
│   ├── design.md
│   ├── query_examples.md
│   └── limitations.md
└── tests/
    ├── test_backends.py
    └── test_adapter_contract.py
```

## Ograniczenia

Szczegóły: [`docs/limitations.md`](docs/limitations.md). Zwłaszcza MongoDB standalone nie zapewnia tutaj wielodokumentowego ACID podczas checkout. Kursy walut są stałymi demonstracyjnymi w kodzie (nie ma ich w schematach), bez pobierania danych NBP. Nie jest to system do zastosowania produkcyjnego.

## Podstawa wymagań

Projekt rozwija założenia sklepu z materiału `DBwAS1.pdf`: konta klientów, produkty/kategorie, popularność, koszyk i zamówienia. Struktura danych we wszystkich czterech bazach odpowiada diagramom projektu (relacyjno-obiektowy, obiektowy, NoSQL); cena z chwili zakupu jest zachowana w pozycji zamówienia.
