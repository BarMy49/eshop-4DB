"""Logika dziedziny niezależna od modelu bazy danych."""
from __future__ import annotations

import hashlib
import hmac
import os
import re
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP

STATUSES = ("nowe", "oplacone", "wyslane", "zrealizowane", "anulowane")
ROLES = ("klient", "admin")


class ShopError(ValueError):
    """Oczekiwany błąd walidacyjny lub biznesowy."""


def require(condition: bool, message: str) -> None:
    if not condition:
        raise ShopError(message)


def cents(value: str | float | int | Decimal) -> int:
    try:
        amount = Decimal(str(value).replace(",", "."))
        require(amount.is_finite() and amount >= 0, "Kwota musi być nieujemna i skończona.")
        return int((amount * 100).quantize(Decimal("1"), rounding=ROUND_HALF_UP))
    except (InvalidOperation, ValueError) as exc:
        if isinstance(exc, ShopError):
            raise
        raise ShopError("Nieprawidłowa kwota.") from exc


def price_str(price_cents: int) -> str:
    return f"{Decimal(price_cents) / 100:.2f}"


def converted(price_cents: int, rate: str | Decimal) -> str:
    value = Decimal(price_cents) / Decimal(100) * Decimal(str(rate))
    return f"{value.quantize(Decimal('0.01'), rounding=ROUND_HALF_UP):.2f}"


def validate_email(email: str) -> str:
    email = email.strip().lower()
    require(bool(re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+", email)), "Niepoprawny e-mail.")
    return email


def hash_password(password: str) -> str:
    require(len(password) >= 8, "Hasło musi mieć minimum 8 znaków.")
    salt = os.urandom(16)
    iterations = 280_000
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, iterations)
    return f"pbkdf2_sha256${iterations}${salt.hex()}${digest.hex()}"


def verify_password(password: str, encoded: str) -> bool:
    try:
        algorithm, rounds, salt, digest = encoded.split("$")
        if algorithm != "pbkdf2_sha256":
            return False
        attempt = hashlib.pbkdf2_hmac("sha256", password.encode(), bytes.fromhex(salt), int(rounds))
        return hmac.compare_digest(attempt, bytes.fromhex(digest))
    except (ValueError, TypeError, AttributeError):
        return False


def positive_int(value: str | int, field: str = "Liczba") -> int:
    try:
        x = int(value)
    except (ValueError, TypeError) as exc:
        raise ShopError(f"{field}: oczekiwano liczby całkowitej.") from exc
    require(x > 0, f"{field}: musi być większa od zera.")
    return x


def seed_demo(store) -> str:
    """Idempotentne demo, świadomie włączane przez operatora TUI."""
    existing_rates = {r["code"] for r in store.list_rates()}
    for code, rate in (("PLN", "1"), ("EUR", "0.23"), ("USD", "0.25"), ("GBP", "0.20")):
        if code not in existing_rates:
            store.save_rate(code, rate)
    existing_categories = {x["name"]: x["id"] for x in store.list_categories()}
    for name in ("Nabiał", "Pieczywo", "Napoje", "Owoce i warzywa"):
        if name not in existing_categories:
            existing_categories[name] = store.add_category(name, None)
    existing_products = {x["name"] for x in store.list_products(include_inactive=True)}
    items = [
        ("Mleko 2% 1 l", "Nabiał", "Mleko pasteryzowane", 449),
        ("Jogurt naturalny 400 g", "Nabiał", "Jogurt bez dodatku cukru", 329),
        ("Ser gouda 200 g", "Nabiał", "Ser żółty dojrzewający", 749),
        ("Chleb żytni 500 g", "Pieczywo", "Chleb na zakwasie", 699),
        ("Bułka pszenna", "Pieczywo", "Świeże pieczywo", 119),
        ("Woda mineralna 1,5 l", "Napoje", "Woda niegazowana", 249),
        ("Sok jabłkowy 1 l", "Napoje", "Sok 100%", 529),
        ("Jabłka 1 kg", "Owoce i warzywa", "Polskie jabłka", 599),
    ]
    for name, category, desc, amount in items:
        if name not in existing_products:
            store.add_product(name, existing_categories[category], desc, amount)
    if not store.get_user_by_email("admin@demo.local"):
        store.create_user("admin@demo.local", hash_password("Demo123!change"), "Administrator", "admin", "Białystok")
    if not store.get_user_by_email("klient@demo.local"):
        store.create_user("klient@demo.local", hash_password("Demo123!change"), "Klient Demo", "klient", "Białystok")
    return "Załadowano przykładowe kategorie, produkty, kursy i konta."
