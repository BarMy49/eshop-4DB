-- POSTGRESQL: model relacyjno-obiektowy odpowiadający diagramowi
-- Klient_T, Kategoria_T, Produkt_T, Koszyk_T, Zamowienie_T, Pozycja_Koszyka_T, Pozycja_Zamowienia_T.
--
-- Odpowiedniki konstrukcji obiektowych (PostgreSQL nie ma REF ani NESTED TABLE jak Oracle):
--   * typ obiektowy  -> CREATE TYPE ... AS (...)            (typ złożony)
--   * tabela obiektów -> CREATE TABLE ... OF typ             (tabela typowana, wiersz = obiekt)
--   * REF typ         -> uuid identyfikatora obiektu + FOREIGN KEY do tabeli obiektów
--   * NESTED TABLE    -> DOMAIN nad tablicą typu złożonego, przechowywaną w wierszu rodzica
--   * metody          -> funkcje SQL przyjmujące instancję typu
-- 5 tabel obiektów; pozycje koszyka i zamówienia żyją wyłącznie wewnątrz rodzica.
CREATE SCHEMA IF NOT EXISTS eshop;

DO $$ BEGIN
  CREATE TYPE eshop.klient_t AS (
    id_klienta uuid,
    login      varchar(50),
    haslo_hash varchar(255),
    imie       varchar(100),
    nazwisko   varchar(100),
    email      varchar(255)
  );
EXCEPTION WHEN duplicate_object THEN NULL; END $$;

DO $$ BEGIN
  CREATE TYPE eshop.kategoria_t AS (
    id_kategorii    uuid,
    nazwa_kategorii varchar(100)
  );
EXCEPTION WHEN duplicate_object THEN NULL; END $$;

DO $$ BEGIN
  CREATE TYPE eshop.produkt_t AS (
    id_produktu           uuid,
    kategoria             uuid,           -- REF Kategoria_T
    nazwa                 varchar(200),
    opis                  text,
    cena_pln              numeric(10,2),
    wskaznik_popularnosci integer
  );
EXCEPTION WHEN duplicate_object THEN NULL; END $$;

DO $$ BEGIN
  CREATE TYPE eshop.pozycja_koszyka_t AS (
    produkt uuid,                         -- REF Produkt_T
    ilosc   integer
  );
EXCEPTION WHEN duplicate_object THEN NULL; END $$;
DO $$ BEGIN
  CREATE DOMAIN eshop.pozycje_koszyka_tab AS eshop.pozycja_koszyka_t[];
EXCEPTION WHEN duplicate_object THEN NULL; END $$;

DO $$ BEGIN
  CREATE TYPE eshop.pozycja_zamowienia_t AS (
    produkt                uuid,          -- REF Produkt_T
    ilosc                  integer,
    cena_w_momencie_zakupu numeric(10,2)
  );
EXCEPTION WHEN duplicate_object THEN NULL; END $$;
DO $$ BEGIN
  CREATE DOMAIN eshop.pozycje_zamowienia_tab AS eshop.pozycja_zamowienia_t[];
EXCEPTION WHEN duplicate_object THEN NULL; END $$;

DO $$ BEGIN
  CREATE TYPE eshop.koszyk_t AS (
    id_koszyka uuid,
    klient     uuid,                      -- REF Klient_T
    pozycje    eshop.pozycje_koszyka_tab  -- NESTED TABLE
  );
EXCEPTION WHEN duplicate_object THEN NULL; END $$;

DO $$ BEGIN
  CREATE TYPE eshop.zamowienie_t AS (
    id_zamowienia uuid,
    klient        uuid,                   -- REF Klient_T
    data_zlozenia timestamp,
    laczna_kwota  numeric(10,2),
    pozycje       eshop.pozycje_zamowienia_tab  -- NESTED TABLE
  );
EXCEPTION WHEN duplicate_object THEN NULL; END $$;

-- Tabele obiektów (typed tables).
CREATE TABLE IF NOT EXISTS eshop.klient OF eshop.klient_t (
  id_klienta WITH OPTIONS DEFAULT gen_random_uuid(),
  login      WITH OPTIONS NOT NULL UNIQUE,
  haslo_hash WITH OPTIONS NOT NULL,
  imie       WITH OPTIONS NOT NULL,
  nazwisko   WITH OPTIONS NOT NULL,
  email      WITH OPTIONS NOT NULL UNIQUE,
  PRIMARY KEY (id_klienta)
);

CREATE TABLE IF NOT EXISTS eshop.kategoria OF eshop.kategoria_t (
  id_kategorii    WITH OPTIONS DEFAULT gen_random_uuid(),
  nazwa_kategorii WITH OPTIONS NOT NULL UNIQUE,
  PRIMARY KEY (id_kategorii)
);

CREATE TABLE IF NOT EXISTS eshop.produkt OF eshop.produkt_t (
  id_produktu           WITH OPTIONS DEFAULT gen_random_uuid(),
  kategoria             WITH OPTIONS NOT NULL,
  nazwa                 WITH OPTIONS NOT NULL,
  opis                  WITH OPTIONS NOT NULL DEFAULT '',
  cena_pln              WITH OPTIONS NOT NULL CHECK (cena_pln >= 0),
  wskaznik_popularnosci WITH OPTIONS NOT NULL DEFAULT 0 CHECK (wskaznik_popularnosci >= 0),
  PRIMARY KEY (id_produktu),
  FOREIGN KEY (kategoria) REFERENCES eshop.kategoria(id_kategorii) ON DELETE RESTRICT
);
CREATE INDEX IF NOT EXISTS idx_produkt_kategoria ON eshop.produkt(kategoria);

CREATE TABLE IF NOT EXISTS eshop.koszyk OF eshop.koszyk_t (
  id_koszyka WITH OPTIONS DEFAULT gen_random_uuid(),
  klient     WITH OPTIONS NOT NULL,
  pozycje    WITH OPTIONS NOT NULL DEFAULT '{}',
  PRIMARY KEY (id_koszyka),
  FOREIGN KEY (klient) REFERENCES eshop.klient(id_klienta) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS idx_koszyk_klient ON eshop.koszyk(klient);

CREATE TABLE IF NOT EXISTS eshop.zamowienie OF eshop.zamowienie_t (
  id_zamowienia WITH OPTIONS DEFAULT gen_random_uuid(),
  klient        WITH OPTIONS NOT NULL,
  data_zlozenia WITH OPTIONS NOT NULL DEFAULT LOCALTIMESTAMP,
  laczna_kwota  WITH OPTIONS NOT NULL CHECK (laczna_kwota >= 0),
  pozycje       WITH OPTIONS NOT NULL,
  PRIMARY KEY (id_zamowienia),
  FOREIGN KEY (klient) REFERENCES eshop.klient(id_klienta) ON DELETE RESTRICT
);
CREATE INDEX IF NOT EXISTS idx_zamowienie_klient ON eshop.zamowienie(klient);

-- Metody typów (Pozycja*.obliczWartosc, Koszyk.obliczWartosc, Zamowienie.obliczSume).
CREATE OR REPLACE FUNCTION eshop.oblicz_wartosc(p eshop.pozycja_zamowienia_t)
RETURNS numeric(10,2) LANGUAGE sql IMMUTABLE STRICT AS $$
  SELECT ((p).ilosc * (p).cena_w_momencie_zakupu)::numeric(10,2)
$$;

CREATE OR REPLACE FUNCTION eshop.oblicz_wartosc(p eshop.pozycja_koszyka_t)
RETURNS numeric(10,2) LANGUAGE sql STABLE STRICT AS $$
  SELECT ((p).ilosc * pr.cena_pln)::numeric(10,2) FROM eshop.produkt pr WHERE pr.id_produktu = (p).produkt
$$;

CREATE OR REPLACE FUNCTION eshop.oblicz_sume(pozycje eshop.pozycje_zamowienia_tab)
RETURNS numeric(10,2) LANGUAGE sql IMMUTABLE AS $$
  SELECT COALESCE(sum(eshop.oblicz_wartosc(p)), 0)::numeric(10,2) FROM unnest(pozycje) AS p
$$;

CREATE OR REPLACE FUNCTION eshop.oblicz_wartosc(k eshop.koszyk_t)
RETURNS numeric(10,2) LANGUAGE sql STABLE AS $$
  SELECT COALESCE(sum(eshop.oblicz_wartosc(p)), 0)::numeric(10,2) FROM unnest((k).pozycje) AS p
$$;

-- Integralność REF w zagnieżdżonych tablicach: tablic nie obejmuje FOREIGN KEY,
-- więc trigger sprawdza, czy każdy REF wskazuje istniejący produkt.
CREATE OR REPLACE FUNCTION eshop.sprawdz_ref_produktow() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF EXISTS (SELECT 1 FROM unnest(NEW.pozycje) AS p
             WHERE NOT EXISTS (SELECT 1 FROM eshop.produkt pr WHERE pr.id_produktu = (p).produkt)) THEN
    RAISE EXCEPTION 'Pozycja wskazuje nieistniejący produkt (REF Produkt_T)';
  END IF;
  RETURN NEW;
END $$;

DROP TRIGGER IF EXISTS trg_koszyk_ref ON eshop.koszyk;
CREATE TRIGGER trg_koszyk_ref BEFORE INSERT OR UPDATE ON eshop.koszyk
  FOR EACH ROW EXECUTE FUNCTION eshop.sprawdz_ref_produktow();
DROP TRIGGER IF EXISTS trg_zamowienie_ref ON eshop.zamowienie;
CREATE TRIGGER trg_zamowienie_ref BEFORE INSERT OR UPDATE ON eshop.zamowienie
  FOR EACH ROW EXECUTE FUNCTION eshop.sprawdz_ref_produktow();
