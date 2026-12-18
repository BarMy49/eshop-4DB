"""Logika dziedziny niezależna od modelu bazy danych."""
from __future__ import annotations

import hashlib
import hmac
import os
import re
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP

# Kursy walut nie są częścią schematów baz (diagramy ich nie przewidują):
# stała konfiguracja aplikacji, liczba jednostek waluty za 1 PLN.
RATES = {"PLN": "1", "EUR": "0.23", "USD": "0.25", "GBP": "0.20"}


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


def to_decimal(price_cents: int) -> Decimal:
    """Grosze -> kwota PLN z dwoma miejscami (NUMBER(10,2) / BigDecimal / Decimal128)."""
    return (Decimal(int(price_cents)) / 100).quantize(Decimal("0.01"))


def from_decimal(value) -> int:
    """Kwota PLN z bazy (Decimal, float, str, Decimal128) -> grosze."""
    if hasattr(value, "to_decimal"):
        value = value.to_decimal()
    return int((Decimal(str(value)) * 100).quantize(Decimal("1"), rounding=ROUND_HALF_UP))


def price_str(price_cents: int) -> str:
    return f"{Decimal(price_cents) / 100:.2f}"


def converted(price_cents: int, rate: str | Decimal) -> str:
    value = Decimal(price_cents) / Decimal(100) * Decimal(str(rate))
    return f"{value.quantize(Decimal('0.01'), rounding=ROUND_HALF_UP):.2f}"


def validate_email(email: str) -> str:
    email = email.strip().lower()
    require(bool(re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+", email)), "Niepoprawny e-mail.")
    return email


def validate_login(login: str) -> str:
    login = login.strip().lower()
    require(bool(re.fullmatch(r"[a-z0-9_.-]{3,50}", login)), "Login: 3–50 znaków (litery, cyfry, _ . -).")
    return login


def admin_logins() -> set[str]:
    """Diagramy nie mają kolumny roli; administratorów wskazuje konfiguracja."""
    return {x.strip().lower() for x in os.getenv("ESHOP_ADMINS", "admin").split(",") if x.strip()}


def is_admin(user: dict | None) -> bool:
    return bool(user) and user["login"] in admin_logins()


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
    existing_categories = {x["name"]: x["id"] for x in store.list_categories()}
    for name in ("Nabiał", "Pieczywo", "Napoje", "Owoce i warzywa"):
        if name not in existing_categories:
            existing_categories[name] = store.add_category(name)
    existing_products = {x["name"] for x in store.list_products()}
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
    for login, first, last, email in (("admin", "Adam", "Administrator", "admin@demo.local"),
                                      ("klient", "Krystyna", "Klient", "klient@demo.local")):
        if not store.get_user_by_login(login):
            store.create_user(login, hash_password("Demo123!change"), first, last, email)
    return "Załadowano przykładowe kategorie, produkty i konta (admin / klient)."
