"""Statyczne sprawdzenie jednakowego publicznego kontraktu adapterów."""
import ast
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1] / "eshop" / "backends"
METHODS = {
    "close", "list_categories", "add_category", "update_category", "delete_category",
    "list_products", "get_product", "add_product", "update_product", "delete_product", "record_view",
    "list_users", "get_user_by_email", "create_user", "update_user",
    "get_cart", "set_cart_item", "checkout", "list_orders", "set_order_status",
    "list_rates", "save_rate", "delete_rate",
}


def test_all_backends_implement_same_interface():
    for file in ("sqlite_db.py", "postgres_or.py", "zodb_db.py", "mongo_db.py"):
        source = ast.parse((ROOT / file).read_text(encoding="utf8"))
        cls = next(c for c in source.body if isinstance(c, ast.ClassDef) and c.name.endswith("Store"))
        methods = {n.name for n in cls.body if isinstance(n, ast.FunctionDef)}
        assert METHODS <= methods, f"{file}: brak {METHODS-methods}"
