"""Ręczny test integracyjny wybranej bazy, wykonywany po instalacji zależności.

Dla --write tworzy przykładowe zamówienie w testowanym magazynie.
"""
from __future__ import annotations

import argparse
import sys

from eshop.app import make_backend
from eshop.core import seed_demo

ENGINES = ("sqlite", "postgres", "zodb", "mongo")


def main() -> int:
    parser = argparse.ArgumentParser(description="Diagnostyka wszystkich 4 backendów E-Shop")
    parser.add_argument("--backend", choices=(*ENGINES,"all"), default="all")
    parser.add_argument("--write", action="store_true", help="Test zapisu (DODATKOWE DEMO ZAMÓWIENIA w DB)")
    args = parser.parse_args()
    failed = 0
    for name in (ENGINES if args.backend == "all" else (args.backend,)):
        store = None
        try:
            store = make_backend(name)
            if args.write:
                seed_demo(store)
                user = store.get_user_by_email("klient@demo.local")
                products = store.list_products()
                assert user and products
                pid = products[0]["id"]
                store.set_cart_item(user["id"], pid, 2)
                order_id = store.checkout(user["id"])
                assert any(x["id"] == order_id for x in store.list_orders(user["id"]))
            print(f"OK {name:10s} · categories={len(store.list_categories())} products={len(store.list_products())} users={len(store.list_users())} orders={len(store.list_orders())}")
        except Exception as exc:
            failed += 1
            print(f"FAIL {name:10s} · {type(exc).__name__}: {exc}",file=sys.stderr)
        finally:
            if store:
                store.close()
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
