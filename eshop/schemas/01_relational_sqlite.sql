-- SQLITE: model relacyjny odpowiadający diagramom (7 tabel).
-- Klient, Kategoria, Produkt, Koszyk, Pozycja_Koszyka, Zamowienie, Pozycja_Zamowienia.
-- Identyfikatory to UUID (TEXT), kwoty NUMERIC(10,2) w PLN.
PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS klient (
    id_klienta  TEXT PRIMARY KEY,
    login       TEXT NOT NULL UNIQUE COLLATE NOCASE,
    haslo_hash  TEXT NOT NULL,
    imie        TEXT NOT NULL,
    nazwisko    TEXT NOT NULL,
    email       TEXT NOT NULL UNIQUE COLLATE NOCASE
);

CREATE TABLE IF NOT EXISTS kategoria (
    id_kategorii     TEXT PRIMARY KEY,
    nazwa_kategorii  TEXT NOT NULL UNIQUE
);

CREATE TABLE IF NOT EXISTS produkt (
    id_produktu            TEXT PRIMARY KEY,
    id_kategorii           TEXT NOT NULL REFERENCES kategoria(id_kategorii) ON DELETE RESTRICT,
    nazwa                  TEXT NOT NULL,
    opis                   TEXT NOT NULL DEFAULT '',
    cena_pln               NUMERIC(10,2) NOT NULL CHECK (cena_pln >= 0),
    wskaznik_popularnosci  INTEGER NOT NULL DEFAULT 0 CHECK (wskaznik_popularnosci >= 0)
);
CREATE INDEX IF NOT EXISTS idx_produkt_kategoria ON produkt(id_kategorii);

-- Klient 1 — 0..* Koszyk
CREATE TABLE IF NOT EXISTS koszyk (
    id_koszyka  TEXT PRIMARY KEY,
    id_klienta  TEXT NOT NULL REFERENCES klient(id_klienta) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS idx_koszyk_klient ON koszyk(id_klienta);

-- Koszyk 1 ◆— 0..* Pozycja_Koszyka 0..* — 1 Produkt
CREATE TABLE IF NOT EXISTS pozycja_koszyka (
    id_koszyka   TEXT NOT NULL REFERENCES koszyk(id_koszyka) ON DELETE CASCADE,
    id_produktu  TEXT NOT NULL REFERENCES produkt(id_produktu) ON DELETE CASCADE,
    ilosc        INTEGER NOT NULL CHECK (ilosc > 0),
    PRIMARY KEY (id_koszyka, id_produktu)
);

-- Klient 1 — 0..* Zamowienie
CREATE TABLE IF NOT EXISTS zamowienie (
    id_zamowienia  TEXT PRIMARY KEY,
    id_klienta     TEXT NOT NULL REFERENCES klient(id_klienta) ON DELETE RESTRICT,
    data_zlozenia  TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    laczna_kwota   NUMERIC(10,2) NOT NULL CHECK (laczna_kwota >= 0)
);
CREATE INDEX IF NOT EXISTS idx_zamowienie_klient ON zamowienie(id_klienta);

-- Zamowienie 1 ◆— 0..* Pozycja_Zamowienia 0..* — 1 Produkt
CREATE TABLE IF NOT EXISTS pozycja_zamowienia (
    id_zamowienia           TEXT NOT NULL REFERENCES zamowienie(id_zamowienia) ON DELETE CASCADE,
    id_produktu             TEXT NOT NULL REFERENCES produkt(id_produktu) ON DELETE RESTRICT,
    ilosc                   INTEGER NOT NULL CHECK (ilosc > 0),
    cena_w_momencie_zakupu  NUMERIC(10,2) NOT NULL CHECK (cena_w_momencie_zakupu >= 0),
    PRIMARY KEY (id_zamowienia, id_produktu)
);
