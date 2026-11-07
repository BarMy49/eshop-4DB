# Przykłady zapytań do prezentacji w sprawozdaniu

## Relacyjna — SQLite

Ranking produktów na podstawie ilości zamówionych sztuk:

```sql
SELECT p.id, p.name, COALESCE(SUM(oi.quantity), 0) AS units_sold
FROM products p
LEFT JOIN order_items oi ON oi.product_id = p.id
WHERE p.active = 1
GROUP BY p.id, p.name
ORDER BY units_sold DESC;
```

Zamówienie ze szczegółami i historyczną ceną:

```sql
SELECT o.id, u.email, oi.name_snapshot, oi.quantity,
       oi.unit_price_cents, oi.quantity * oi.unit_price_cents AS line_total_cents
FROM orders o
JOIN users u ON u.id = o.user_id
JOIN order_items oi ON oi.order_id = o.id
WHERE o.id = 1;
```

## Relacyjno-obiektowa — PostgreSQL

Odczyt pola typu złożonego:

```sql
SELECT email, (contact).full_name, (contact).shipping_address
FROM eshop.users;
```

Przetworzenie kolekcji pozycji zamówienia bez tabeli pośredniej:

```sql
SELECT o.id, (item).name AS product,
       (item).quantity,
       eshop.order_line_total(item) AS line_total_cents
FROM eshop.orders AS o
CROSS JOIN LATERAL unnest(o.lines) AS item;
```

Metoda/funkcja na typie złożonym:

```sql
SELECT id, name, eshop.money_convert(price, 0.23) AS price_eur
FROM eshop.products WHERE active;
```

## Obiektowa — ZODB / Python

Wewnątrz działającego adaptera ZODB (bez SQL i joinów):

```python
for user in store.root["users"].values():
    for order in user.orders:
        print(user.email, order.id, order.total_cents)
        for line in order.lines:
            print(line.product.category.name, line.name, line.quantity)
```

Tutaj `user.orders`, `line.product` i `product.category` są bezpośrednimi referencjami na obiekty trwałe.

## NoSQL — MongoDB / mongosh

Zamówienia użytkownika ze zagnieżdżonymi pozycjami:

```javascript
db.orders.find({ user_id: 2 }, { _id: 1, status: 1, lines: 1 });
```

Ranking popularności produktów:

```javascript
db.products.find({active: true}, {name: 1, purchases: 1, views: 1})
           .sort({purchases: -1, views: -1});
```

Produkty z danej kategorii:

```javascript
db.products.find({category_id: 1, active: true});
```

**Uwaga:** `mongosh` w kontenerze musi być uwierzytelniony; numer `_id` zależy od kolejności dodania rekordów. Wariant NoSQL aplikacji korzysta z PyMongo, a nie wywołuje tych komend bezpośrednio.
