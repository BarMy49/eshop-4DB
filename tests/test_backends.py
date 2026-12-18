"""Testy logiki sklepu na wszystkich adapterach.

SQLite i ZODB działają zawsze. MongoDB: przez mongomock (jeśli zainstalowany)
lub prawdziwy serwer z ESHOP_TEST_MONGO_URI. PostgreSQL: ESHOP_TEST_PG_DSN
(UWAGA: test czyści schemat `eshop` w tej bazie).
"""
import os
import uuid

import pytest

from eshop.core import ShopError, cents, converted, is_admin, seed_demo, verify_password


def _sqlite(tmp_path):
    from eshop.backends.sqlite_db import SQLiteStore
    return SQLiteStore(str(tmp_path / "eshop.sqlite"))


def _zodb(tmp_path):
    pytest.importorskip("ZODB")
    from eshop.backends.zodb_db import ZODBStore
    return ZODBStore(str(tmp_path / "eshop.fs"))


def _mongo(tmp_path):
    from eshop.backends.mongo_db import MongoStore
    uri = os.getenv("ESHOP_TEST_MONGO_URI")
    if uri:
        return MongoStore(uri, f"eshop_test_{uuid.uuid4().hex[:8]}")
    mongomock = pytest.importorskip("mongomock")
    return MongoStore("", "eshop_test", client=mongomock.MongoClient())


def _postgres(tmp_path):
    dsn = os.getenv("ESHOP_TEST_PG_DSN")
    if not dsn:
        pytest.skip("brak ESHOP_TEST_PG_DSN")
    import psycopg
    with psycopg.connect(dsn, autocommit=True) as conn:
        conn.execute("DROP SCHEMA IF EXISTS eshop CASCADE")
    from eshop.backends.postgres_or import PostgresORStore
    return PostgresORStore(dsn)


@pytest.fixture(params=[_sqlite, _zodb, _mongo, _postgres], ids=["sqlite", "zodb", "mongo", "postgres"])
def store(request, tmp_path):
    db = request.param(tmp_path)
    yield db
    if hasattr(db, "db") and hasattr(db, "client") and os.getenv("ESHOP_TEST_MONGO_URI"):
        db.client.drop_database(db.db.name)
    db.close()


def test_demo_and_auth(store):
    seed_demo(store)
    seed_demo(store)
    assert len(store.list_categories()) == 4
    assert len(store.list_products()) == 8
    assert len(store.list_users()) == 2
    admin = store.get_user_by_login("admin")
    assert is_admin(admin) and not is_admin(store.get_user_by_login("klient"))
    assert admin["email"] == "admin@demo.local" and admin["first_name"] == "Adam"
    assert verify_password("Demo123!change", admin["password_hash"])
    assert not verify_password("wrongpassword", admin["password_hash"])
    assert "password_hash" not in store.list_users()[0]


def test_checkout_and_historical_price(store):
    seed_demo(store)
    customer = store.get_user_by_login("klient")
    p1, p2 = store.list_products()[:2]
    store.set_cart_item(customer["id"], p1["id"], 1)
    store.set_cart_item(customer["id"], p1["id"], 3)
    store.set_cart_item(customer["id"], p2["id"], 2)
    cart = {x["product_id"]: x["quantity"] for x in store.get_cart(customer["id"])}
    assert cart == {p1["id"]: 3, p2["id"]: 2}
    order_id = store.checkout(customer["id"])
    assert store.get_cart(customer["id"]) == []
    store.update_product(p1["id"], p1["name"], p1["category_id"], "nowy opis", 99999)
    order = next(x for x in store.list_orders(customer["id"]) if x["id"] == order_id)
    lines = {x["product_id"]: x for x in order["lines"]}
    assert lines[p1["id"]]["unit_price_cents"] == p1["price_cents"]
    assert order["total_cents"] == p1["price_cents"] * 3 + p2["price_cents"] * 2
    assert order["customer"] == "klient"
    assert store.get_product(p1["id"])["price_cents"] == 99999
    assert store.get_product(p1["id"])["popularity"] == 3
    store.record_view(p1["id"])
    assert store.get_product(p1["id"])["popularity"] == 4
    assert len(store.list_orders()) == 1
    with pytest.raises(ShopError):
        store.delete_product(p1["id"])


def test_delete_product_removes_from_cart(store):
    seed_demo(store)
    customer = store.get_user_by_login("klient")
    product = store.list_products()[0]
    store.set_cart_item(customer["id"], product["id"], 1)
    with pytest.raises(Exception):
        store.delete_category(product["category_id"])
    store.delete_product(product["id"])
    assert store.get_product(product["id"]) is None
    assert len(store.list_products()) == 7
    assert store.get_cart(customer["id"]) == []
    with pytest.raises(ShopError):
        store.set_cart_item(customer["id"], product["id"], 1)


def test_update_user_and_category(store):
    seed_demo(store)
    user = store.get_user_by_login("klient")
    store.update_user(user["id"], "Jan", "Kowalski", "jan@demo.local")
    user = store.get_user_by_login("klient")
    assert (user["first_name"], user["last_name"], user["email"]) == ("Jan", "Kowalski", "jan@demo.local")
    cat = store.add_category("Słodycze")
    store.update_category(cat, "Słodycze i przekąski")
    assert "Słodycze i przekąski" in {c["name"] for c in store.list_categories()}
    store.delete_category(cat)
    assert len(store.list_categories()) == 4


def test_empty_cart_checkout(store):
    seed_demo(store)
    user = store.get_user_by_login("klient")
    with pytest.raises(ShopError):
        store.checkout(user["id"])
    assert store.list_orders() == []


def test_money():
    assert cents("1,235") == 124
    assert converted(10000, "0.23") == "23.00"
    with pytest.raises(ShopError):
        cents("NaN")
    with pytest.raises(ShopError):
        cents("-1")
