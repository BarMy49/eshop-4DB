# E-Shop: 4 bazy danych + wspólna aplikacja TUI

Projekt na **DBwAS**: cztery działające warianty trwałości danych, jedna aplikacja sklepu w terminalu, przełączanie silnika **bez restartu**.

## Technologie

| Wariant | Silnik | Rzeczywista struktura fizyczna | Plik projektu |
|---|---|---|---|
| Relacyjna | SQLite | 7 tabel relacyjnych + indeksy, FK, widok | `eshop/schemas/01_relational_sqlite.sql` |
| Relacyjno-obiektowa | PostgreSQL 17 | typy `contact_t`, `money_t`, `cart_line_t[]`, `order_line_t[]`, funkcje i widok | `eshop/schemas/02_object_relational_postgres.sql` |
| Obiektowa | ZODB | `Persistent` obiekty Python, referencje między obiektami, `OOBTree`, transakcje | `eshop/backends/zodb_db.py` |
| NoSQL | MongoDB 7 | dokumenty `users`, `products`, `categories`, `carts`, `orders`, `rates` | `eshop/backends/mongo_db.py` |

**Ważne:** każda implementacja przechowuje własne dane. Zmiana silnika nie kopiuje danych. Zalogowany użytkownik pozostaje zalogowany, jeśli w nowej bazie istnieje konto o tym samym e-mailu (ID i rola pochodzą z nowej bazy, hasło nie jest ponownie sprawdzane); w przeciwnym razie następuje wylogowanie. Przełączenie pozwala wykonywać identyczne operacje w czterech modelach danych.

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
3. Zaloguj się jako administrator (`admin@demo.local`) lub klient (`klient@demo.local`). Hasło dla obu: **`Demo123!change`**.
4. Przejdź do produktów, wybierz pozycję, kliknij **Do koszyka +**, przejdź do koszyka i wybierz **Złóż zamówienie**.
5. Na górze wybierz **Relacyjno-obiektowa · PostgreSQL**, **Obiektowa · ZODB** lub **NoSQL · MongoDB**. Dla każdej bazy wczytaj osobno **Dane demo**. Po przełączeniu pozostajesz zalogowany, o ile konto o tym e-mailu istnieje w nowej bazie.
6. Porównaj produkty, kategorie, zagnieżdżone zamówienia, zmiany cen, ranking popularności, role i waluty.

**Nie używaj loginów demonstracyjnych na publicznym serwerze.** Nie ma samodzielnego serwera WWW — TUI jest programem lokalnym, służącym do prezentacji modeli danych.

## Funkcje aplikacji TUI

- Przełączanie aktywnej bazy z listy rozwijanej oraz `Ctrl+1` (SQLite), `Ctrl+2` (PostgreSQL), `Ctrl+3` (ZODB), `Ctrl+4` (MongoDB).
- Rejestracja, logowanie, wylogowanie, aktualizacja profilu; hasła PBKDF2-SHA256 z losową solą.
- Kategorie (w tym `parent_id`), produkty (dodaj/edytuj/dezaktywuj), katalog i opisy.
- Koszyk z modyfikowaniem ilości oraz składanie zamówień.
- Historia zamówień ze snapshotami nazw i cen; status zamówienia zmieniany przez administratora.
- Liczniki popularności: wyświetlenia i sprzedane sztuki.
- Zarządzanie kursami walut (ręczne wartości w przeliczeniu na 1 PLN) i podgląd cen w wybranej walucie.
- Podgląd użytkowników i modyfikowanie ról przez administratora.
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

Do tego potrzebujesz `pip install -e ".[dev]"`. Testy automatyczne obejmują SQLite i zgodność kontraktu czterech adapterów. Testów integracyjnych PostgreSQL, MongoDB i ZODB **nie uruchomiono w środowisku budowania**, ponieważ nie były dostępne ich biblioteki / Docker. Po instalacji uruchom aplikację i wykonaj scenariusz demonstracyjny osobno w każdej z baz.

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
    ├── test_sqlite.py
    └── test_adapter_contract.py
```

## Ograniczenia

Szczegóły: [`docs/limitations.md`](docs/limitations.md). Zwłaszcza MongoDB standalone nie zapewnia tutaj wielodokumentowego ACID podczas checkout. Kursy są demonstracyjne i wpisywane ręcznie, bez pobierania aktualnych danych NBP. Nie jest to system do zastosowania produkcyjnego.

## Podstawa wymagań

Projekt rozwija założenia sklepu z materiału `DBwAS1.pdf`: konta klientów, produkty/kategorie, waluty, popularność, koszyk i zamówienia. Uwzględniono trzy propozycje schematu relacyjnego (m.in. role użytkowników, hierarchia kategorii oraz historia cen poprzez snapshot w zamówieniu).
