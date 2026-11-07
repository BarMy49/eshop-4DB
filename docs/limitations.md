# Zakres demonstracyjny i ograniczenia

- **Autoryzacja:** TUI służy do nauki. Konta `@demo.local` i ich hasła są wyłącznie demonstracyjne. Role (`admin`, `klient`) są egzekwowane w interfejsie, nie stanowią granicy bezpieczeństwa na poziomie usług serwera: użytkownik dysponujący hasłem bazy może ją modyfikować poza TUI.
- **MongoDB:** kontener działa jako serwer samodzielny, bez replica set. Checkout nie korzysta więc z transakcji obejmującej wiele dokumentów. Zamówienie zostaje zapisane, ale w razie awarii między zapisem zamówienia, wyczyszczeniem koszyka i aktualizacją liczników możliwe są niespójności. Dla rozwiązania produkcyjnego trzeba użyć replica set i sesji z transakcją, a ponadto uwzględnić retry i idempotencję.
- **ZODB:** plik FileStorage jest przeznaczony dla pojedynczego procesu klienta; przy dostępie wieloprocesowym należy użyć ZEO. Baza jest transakcyjna.
- **PostgreSQL OR:** pola w `cart_line_t[]` i `order_line_t[]` nie mogą mieć klasycznych FK na każdy element; kontrola referencji odbywa się w operacjach adaptera. Typy złożone są realnymi wartościami PostgreSQL, a nie klasami OO ze stanem/metodami jak w ZODB.
- **Kursy walut:** zapisywane lokalnie przez administratora; nie pobieramy automatycznie kursów NBP. Kurs opisany jest jako jednostki waluty docelowej za 1 PLN.
- **Poprzednie zamówienia:** produkty są usuwane logicznie, a pozycje zamówień mają migawki nazwy i ceny. Nie ma modelu płatności, stanów magazynowych ani rzeczywistej integracji z dostawcą płatności.
- **Walidacja:** TUI sprawdza wprowadzane dane. Pełna egzekucja zasad w środowisku z wieloma klientami wymaga dodatkowych ograniczeń i kontroli uprawnień po stronie usług bazodanowych.
- **Migracja:** przełączenie aktywnej bazy danych nie przenosi rekordów ani sesji — dane każdej implementacji są izolowane.
