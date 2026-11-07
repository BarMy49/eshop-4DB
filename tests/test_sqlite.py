"""Uruchamiane bez Dockera; testy logiki sklepu na relacyjnej implementacji."""
import pytest
from eshop.backends.sqlite_db import SQLiteStore
from eshop.core import ShopError, seed_demo, cents, converted, verify_password


@pytest.fixture
def store(tmp_path):
    db = SQLiteStore(str(tmp_path / "eshop.sqlite"))
    yield db
    db.close()


def test_demo_and_auth(store):
    seed_demo(store)
    seed_demo(store)
    assert len(store.list_categories()) == 4
    assert len(store.list_products()) == 8
    assert len(store.list_users()) == 2
    admin = store.get_user_by_email("admin@demo.local")
    assert admin["role"] == "admin"
    assert verify_password("Demo123!change", admin["password_hash"])
    assert not verify_password("wrongpassword", admin["password_hash"])
    assert len(store.list_rates()) == 4


def test_checkout_and_historical_price(store):
    seed_demo(store)
    customer = store.get_user_by_email("klient@demo.local")
    pid = store.list_products()[0]["id"]
    price = store.get_product(pid)["price_cents"]
    store.set_cart_item(customer["id"], pid, 3)
    cart = store.get_cart(customer["id"])
    assert cart[0]["quantity"] == 3
    order_id = store.checkout(customer["id"])
    assert store.get_cart(customer["id"]) == []
    store.update_product(pid, "Produkt po zmianie", store.get_product(pid)["category_id"], "nowy opis", 99999)
    order = next(x for x in store.list_orders(customer["id"]) if x["id"] == order_id)
    assert order["lines"][0]["unit_price_cents"] == price
    assert order["total_cents"] == price * 3
    assert store.get_product(pid)["purchases"] == 3
    store.set_order_status(order_id, "wyslane")
    assert store.list_orders(customer["id"])[0]["status"] == "wyslane"


def test_product_soft_delete_and_fk(store):
    seed_demo(store)
    product = store.list_products()[0]
    customer = store.get_user_by_email("klient@demo.local")
    store.set_cart_item(customer["id"], product["id"], 1)
    with pytest.raises(Exception):
        store.delete_category(product["category_id"])
    store.delete_product(product["id"])
    assert store.get_product(product["id"])["active"] == 0
    assert all(x["id"] != product["id"] for x in store.list_products())
    assert store.get_cart(customer["id"]) == []
    with pytest.raises(ShopError):
        store.set_cart_item(customer["id"], product["id"], 1)


def test_rollback_when_cart_empty(store):
    seed_demo(store)
    user = store.get_user_by_email("klient@demo.local")
    with pytest.raises(ShopError):
        store.checkout(user["id"])
    assert store.list_orders() == []


def test_money():
    assert cents("1,235") == 124
    assert converted(10000,"0.23") == "23.00"
    with pytest.raises(ShopError):
        cents("NaN")
    with pytest.raises(ShopError):
        cents("-1")
