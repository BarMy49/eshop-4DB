-- POSTGRESQL: rozszerzenie modelu relacyjnego o obiekty (composite types),
-- tablice obiektów, funkcje operujące na typach i widoki.
CREATE SCHEMA IF NOT EXISTS eshop;

DO $$ BEGIN
  CREATE TYPE eshop.contact_t AS (full_name text, shipping_address text);
EXCEPTION WHEN duplicate_object THEN NULL; END $$;
DO $$ BEGIN
  CREATE TYPE eshop.money_t AS (cents bigint, currency char(3));
EXCEPTION WHEN duplicate_object THEN NULL; END $$;
DO $$ BEGIN
  CREATE TYPE eshop.cart_line_t AS (product_id bigint, quantity integer);
EXCEPTION WHEN duplicate_object THEN NULL; END $$;
DO $$ BEGIN
  CREATE TYPE eshop.order_line_t AS (product_id bigint, name text, quantity integer, unit_price_cents bigint);
EXCEPTION WHEN duplicate_object THEN NULL; END $$;

CREATE TABLE IF NOT EXISTS eshop.categories (
  id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  name text NOT NULL UNIQUE,
  parent_id bigint REFERENCES eshop.categories(id)
);
CREATE TABLE IF NOT EXISTS eshop.products (
  id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  category_id bigint NOT NULL REFERENCES eshop.categories(id),
  name text NOT NULL,
  description text NOT NULL DEFAULT '',
  price eshop.money_t NOT NULL,
  views integer NOT NULL DEFAULT 0 CHECK (views >= 0),
  purchases integer NOT NULL DEFAULT 0 CHECK (purchases >= 0),
  active boolean NOT NULL DEFAULT true,
  CONSTRAINT positive_price CHECK (((price).cents) >= 0 AND (price).currency = 'PLN')
);
CREATE INDEX IF NOT EXISTS idx_or_products_category ON eshop.products(category_id);
CREATE TABLE IF NOT EXISTS eshop.users (
  id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  email text NOT NULL UNIQUE,
  password_hash text NOT NULL,
  role text NOT NULL DEFAULT 'klient' CHECK (role IN ('klient','admin')),
  contact eshop.contact_t NOT NULL
);
CREATE TABLE IF NOT EXISTS eshop.carts (
  user_id bigint PRIMARY KEY REFERENCES eshop.users(id),
  items eshop.cart_line_t[] NOT NULL DEFAULT ARRAY[]::eshop.cart_line_t[]
);
CREATE TABLE IF NOT EXISTS eshop.orders (
  id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  user_id bigint NOT NULL REFERENCES eshop.users(id),
  created_at timestamptz NOT NULL DEFAULT CURRENT_TIMESTAMP,
  status text NOT NULL DEFAULT 'nowe' CHECK (status IN ('nowe','oplacone','wyslane','zrealizowane','anulowane')),
  total_cents bigint NOT NULL CHECK (total_cents >= 0),
  lines eshop.order_line_t[] NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_or_orders_user ON eshop.orders(user_id);
CREATE TABLE IF NOT EXISTS eshop.exchange_rates (
  code char(3) PRIMARY KEY,
  per_pln numeric(20,10) NOT NULL CHECK (per_pln > 0)
);

-- Operacje na instancjach typów złożonych (logika blisko danych).
CREATE OR REPLACE FUNCTION eshop.money_to_grosze(m eshop.money_t)
RETURNS bigint LANGUAGE sql IMMUTABLE STRICT AS $$ SELECT (m).cents $$;
CREATE OR REPLACE FUNCTION eshop.money_convert(m eshop.money_t, rate numeric)
RETURNS numeric LANGUAGE sql IMMUTABLE STRICT AS $$
 SELECT round(((m).cents::numeric / 100.0) * rate, 2)
$$;
CREATE OR REPLACE FUNCTION eshop.order_line_total(item eshop.order_line_t)
RETURNS bigint LANGUAGE sql IMMUTABLE STRICT AS $$
 SELECT (item).quantity::bigint * (item).unit_price_cents
$$;

CREATE OR REPLACE VIEW eshop.product_popularity AS
SELECT id, name, views, purchases, eshop.money_to_grosze(price) AS price_cents
FROM eshop.products WHERE active = true
ORDER BY purchases DESC, views DESC, id;
