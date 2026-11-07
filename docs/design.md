# Dokumentacja projektowa — sklep internetowy, 4 modele baz danych

## 1. Założenia i wspólny model dziedziny

**Dziedzina:** sklep internetowy pozwalający zarządzać katalogiem, rejestrować klientów, dodawać produkty do koszyka i tworzyć zamówienia. Każdy wariant implementuje ten sam zestaw przypadków użycia, lecz inny model trwałości.

**Aktorzy:** gość (przeglądanie katalogu), klient (konto, koszyk, zamówienia), administrator (produkty, kategorie, kursy, role, statusy).

**Encje logiczne:** klient/użytkownik, kategoria, produkt, koszyk i pozycja koszyka, zamówienie i pozycja zamówienia, kurs waluty.

**Zasady biznesowe:**

- Cena bazowa w PLN; w bazie przechowywana jest jako liczba **groszy**, dzięki czemu nie powstają błędy arytmetyki zmiennoprzecinkowej.
- Cena i nazwa kupowanego produktu zostają skopiowane do pozycji zamówienia (historia zachowana po zmianie produktu).
- Produkt „usunięty” staje się nieaktywny; stare zamówienia pozostają.
- Klient widzi swoje koszyki i zamówienia, administrator może widzieć i modyfikować całość (reguła egzekwowana przez TUI).
- Kurs `per_pln` oznacza liczbę jednostek waluty docelowej za **1 PLN**.
- Popularność: `purchases` = liczba sprzedanych sztuk, w drugiej kolejności `views` = liczba wyświetleń szczegółów.
- Kategorie mogą mieć kategorię nadrzędną, ale nie cykl.

## 2. Projekt relacyjnej bazy danych — SQLite

### Model koncepcyjny / relacyjny

```mermaid
erDiagram
    USERS ||--o{ CART_ITEMS : posiada
    USERS ||--o{ ORDERS : sklada
    CATEGORIES ||--o{ PRODUCTS : obejmuje
    CATEGORIES o|--o{ CATEGORIES : nadrzedna
    PRODUCTS ||--o{ CART_ITEMS : w_koszyku
    ORDERS ||--|{ ORDER_ITEMS : zawiera
    PRODUCTS ||--o{ ORDER_ITEMS : historyczny_produkt

    USERS {
        int id PK
        string email UK
        string password_hash
        string full_name
        string role
        string address
    }
    CATEGORIES {
        int id PK
        string name UK
        int parent_id FK
    }
    PRODUCTS {
        int id PK
        int category_id FK
        string name
        int price_cents
        int views
        int purchases
        bool active
    }
    CART_ITEMS {
        int user_id PK,FK
        int product_id PK,FK
        int quantity
    }
    ORDERS {
        int id PK
        int user_id FK
        datetime created_at
        string status
        int total_cents
    }
    ORDER_ITEMS {
        int id PK
        int order_id FK
        int product_id FK
        string name_snapshot
        int quantity
        int unit_price_cents
    }
```

Dodatkowo tabela `exchange_rates(code PK, per_pln)`.

### Reguły integralności i fizyczna implementacja

- Klucze główne `id` w tabelach nadrzędnych, FK w podrzędnych.
- Koszyk realizuje relację wiele-do-wielu użytkownik–produkt przez tabelę `cart_items` z kluczem `(user_id, product_id)`.
- Zamówienie i pozycje zamówienia rozdzielone na `orders` i `order_items` — bez powtarzających się grup i z jednoznaczną relacją 1:N.
- Indeksy wspierają `category_id` i `user_id`. Check ogranicza ceny, liczebności, stany i role.
- `checkout` jest transakcją `BEGIN IMMEDIATE` — atomowy zapis zamówienia, migawki cen, aktualizacja popularności i wyczyszczenie koszyka.
- Widok `product_popularity` eksponuje ranking.

**DDL:** `eshop/schemas/01_relational_sqlite.sql`.

## 3. Projekt relacyjno-obiektowej bazy danych — PostgreSQL

### Model danych

```mermaid
classDiagram
    class contact_t {
        full_name: text
        shipping_address: text
    }
    class money_t {
        cents: bigint
        currency: char3
    }
    class cart_line_t {
        product_id: bigint
        quantity: integer
    }
    class order_line_t {
        product_id: bigint
        name: text
        quantity: integer
        unit_price_cents: bigint
    }
    class users {
        id: bigint
        email: text
        role: text
        contact: contact_t
    }
    class products {
        id: bigint
        category_id: bigint
        price: money_t
    }
    class carts {
        user_id: bigint
        items: cart_line_t array
    }
    class orders {
        id: bigint
        user_id: bigint
        lines: order_line_t array
        total_cents: bigint
    }
    users *-- contact_t
    products *-- money_t
    carts *-- "0..*" cart_line_t
    orders *-- "1..*" order_line_t
```

### Elementy obiektowo-relacyjne

- `CREATE TYPE ... AS (...)` definiuje **złożone typy użytkownika** w PostgreSQL: `contact_t`, `money_t`, `cart_line_t`, `order_line_t`.
- Pola `users.contact` i `products.price` mają typ złożony. Elementami zagnieżdżonej tablicy `carts.items` są wartości typu `cart_line_t`, a `orders.lines` wartości typu `order_line_t`.
- Funkcje `money_to_grosze(money_t)`, `money_convert(money_t, numeric)` i `order_line_total(order_line_t)` operują na typach użytkownika.
- Zachowano klucze obce `users`, `categories`, `products` i własności relacyjne tam, gdzie jest to naturalne.
- Operacje kasowania elementów koszyka wykorzystują `unnest`, a wstawianie grup `jsonb_to_recordset` konwertowane do tablic kompozytów.
- Checkout jest wykonywany transakcyjnie przez PostgreSQL.

**DDL:** `eshop/schemas/02_object_relational_postgres.sql`.

**Różnica względem zwykłej relacyjnej:** koszyk i pozycje zamówienia nie są osobnymi tabelami pozycji, tylko tablicami typów złożonych, dodatkowo pola kontaktowe i ceny są wartościami złożonymi. To realne rozszerzenia PostgreSQL, nie imitacja obiektowości na poziomie aplikacji.

## 4. Projekt obiektowej bazy danych — ZODB

### Model klas i referencji

```mermaid
classDiagram
    class User {
        +id
        +email
        +full_name
        +role
        +cart: PersistentMapping
        +orders: PersistentList
    }
    class Category {
        +id
        +name
        +parent: Category
    }
    class Product {
        +id
        +name
        +category: Category
        +price_cents
        +views
        +purchases
    }
    class CartEntry {
        +product: Product
        +quantity
    }
    class Order {
        +id
        +user: User
        +lines: PersistentList
        +status
        +total_cents
    }
    class OrderLine {
        +product: Product
        +name
        +quantity
        +unit_price_cents
    }
    User "1" *-- "0..*" CartEntry : cart
    User "1" -- "0..*" Order : orders
    Order "1" *-- "1..*" OrderLine : lines
    Product "*" --> "1" Category : category
    CartEntry "*" --> "1" Product : product
    OrderLine "*" --> "1" Product : product
    Category "0..*" --> "0..1" Category : parent
```

### Elementy obiektowe

- Każda klasa dziedziczy po `persistent.Persistent`. Są to **rzeczywiście utrwalane obiekty** o własnej tożsamości (OID w ZODB).
- `Product.category` trzyma referencję do obiektu `Category`; `CartEntry.product` referencję do `Product`; `Order.user` referencję do `User`.
- Koszyki i pozycje zamówień są trwałymi kolekcjami `PersistentMapping` i `PersistentList`.
- `OOBTree` przechowuje indeksy obiektów według ID i kursy walut. Nie ma tabel, SQL, joinów ani ORM.
- `transaction.commit()` zapisuje zmieniony graf obiektów; bazę utrwala lokalny `FileStorage` (`data/object.fs`).
- Migawka ceny w `OrderLine.unit_price_cents` nie zależy od aktualnego stanu obiektu `Product`.

**Implementacja modelu i operacji:** `eshop/backends/zodb_db.py`.

## 5. Projekt NoSQL — MongoDB

### Model kolekcji i dokumentów

```mermaid
flowchart TB
    A[(users)] --> B[(carts)]
    A --> C[(orders)]
    D[(categories)] --> E[(products)]
    E -. "reference product_id" .-> B
    E -. "snapshot / product_id" .-> C
    B --> F[items embedded array]
    C --> G[lines embedded array]
    H[(rates)]
```

**Kolekcje:**

| Kolekcja | Klucz | Struktura / indeks |
|---|---|---|
| `users` | `_id` (int) | email (unikalny), password_hash, full_name, role, address |
| `categories` | `_id` (int) | name (unikalny), parent_id (referencja) |
| `products` | `_id` (int) | category_id (indeks), name, description, price_cents, views, purchases, active |
| `carts` | `_id` = user_id | `items[]` z `product_id`, `quantity` — zagnieżdżony dokument |
| `orders` | `_id` (int) | user_id (indeks), status, total_cents, `lines[]` (migawki) |
| `rates` | `_id` auto | code (unikalny), per_pln |
| `counters` | `_id` = nazwa kolekcji | seq — generowanie identyfikatorów |

Przykładowy dokument `orders`:

```json
{
  "_id": 18,
  "user_id": 3,
  "created_at": "2026-11-06T14:00:00+00:00",
  "status": "nowe",
  "total_cents": 898,
  "lines": [
    { "product_id": 1, "name": "Mleko 2% 1 l", "quantity": 2, "unit_price_cents": 449 }
  ]
}
```

### Uzasadnienie modelu

- Koszyk jest jednym dokumentem użytkownika; pozycje są zagnieżdżone, bo są zwykle pobierane razem.
- Zamówienie jest dokumentem z własną niezmienną migawką pozycji — do odczytu historii nie potrzeba joinów.
- Produkty i kategorie pozostają osobnymi dokumentami, bo mogą być współdzielone i niezależnie zarządzane.
- Liczniki ID generowane przez atomowe `$inc` na kolekcji `counters`.
- Indeksy na `email`, `name`, `category_id`, `user_id`.

**Implementacja:** `eshop/backends/mongo_db.py`. Do demonstracji MongoDB działa w trybie standalone, dlatego checkout nie jest wielodokumentową transakcją ACID. Wdrożenie produkcyjne wymaga konfiguracji replica set (zobacz `docs/limitations.md`).

## 6. Porównanie modeli

| Kryterium | SQLite (relacyjna) | PostgreSQL (rel.-ob.) | ZODB (obiektowa) | MongoDB (NoSQL) |
|---|---|---|---|---|
| Reprezentacja pozycji zamówienia | tabela `order_items` | tablica `order_line_t[]` | obiekty `OrderLine` | zagnieżdżone `lines[]` |
| Relacje | FK | FK + tablice kompozytów | referencje obiektowe | identyfikatory dokumentów |
| Dostęp | SQL | SQL + funkcje na typach | Python / graf obiektów | zapytania dokumentowe |
| Transakcyjny checkout w tej implementacji | tak | tak | tak | **nie** (standalone) |
| Integralność referencji | silne FK | częściowo FK + walidacja tablic | kontrola w aplikacji | kontrola w aplikacji |
| Eksport / migracja danych | standardowy SQL / backup pliku | pg_dump | format trwałych obiektów | mongodump / BSON |

## 7. Scenariusz porównawczy na zajęcia

1. Dla każdej bazy osobno: `Dane demo`.
2. Otwórz produkt — obserwuj licznik wyświetleń.
3. Zaloguj się jako klient, dodaj 2 sztuki produktu do koszyka, złóż zamówienie.
4. Zaloguj się jako administrator, zmień cenę produktu.
5. Zaloguj się ponownie jako klient i otwórz zamówienie — widoczna **stara** cena z momentu zakupu.
6. Jako administrator zmień status zamówienia i sprawdź aktualizację.
7. Zmień walutę na EUR i porównaj kwoty (kursy z danych demo).
8. Porównaj strukturę: tabelę `order_items` w SQLite, pole `lines` o typie tablicy złożonej w PostgreSQL, `Order.lines` w ZODB, tablicę `lines[]` dokumentu MongoDB.

To pokazuje różnice modelowania bez mieszania danych między bazami. Nie jest to benchmark wydajności: do takiego porównania konieczne są identyczne zbiory i odpowiednio przygotowana metodologia.
