# PayBuddy · стартовий проєкт

Інтернет-магазин на Django + DRF. Замовлення вже є, приймати платіжні повідомлення
вчитеся ви.

## Запуск

```bash
python -m venv venv
source venv/bin/activate          # Windows: venv\Scripts\activate
pip install -r requirements.txt
python manage.py migrate
python manage.py seed_orders      # замовлення 1–3 у стані PENDING
python manage.py runserver
```

У **другому терміналі** — платіжний сервіс PayBuddy (готовий код, тека
`../paybuddy-service/`; той самий venv підходить):

```bash
cd ../paybuddy-service
pip install -r requirements.txt
python app.py                     # http://127.0.0.1:9000 — журнал платежів і доставок
```

У **третьому** — швидкі перевірки без браузера:

```bash
python paybuddy.py
```

`seed_orders` можна запускати скільки завгодно: він повертає замовлення 1–3 у
`PENDING` і стирає історію подій. Запускайте його перед кожною новою перевіркою.

## Що тут є

| Файл | Що в ньому |
|---|---|
| `orders/models.py` | модель `Order` |
| `orders/management/commands/seed_orders.py` | три замовлення: Alice 1500.00, Bob 750.00, Charlie 2300.00 |
| `payments/` | приймання webhook-ів, захист від повторів і реєстрація платежу |
| `config/urls.py` | `api/webhooks/` уже веде в `payments/urls.py` |
| `paybuddy.py` | симулятор webhook-повідомлень для швидких перевірок |
| `../paybuddy-service/` | **справжній** платіжний сервіс на Flask — готовий, не ваш |

## Що писати

| Місія | Файли |
|---|---|
| 1 · Прийняти повідомлення | `payments/serializers.py`, `payments/views.py`, `payments/urls.py` |
| 2 · Обробити оплату | `payments/models.py` (`WebhookEvent`) + міграція, `payments/views.py` |
| 3 · Дублі | `payments/models.py`, `payments/services.py`, `payments/views.py` |
| 4 · Реєстрація платежу | `payments/services.py`, `payments/views.py`, `payments/checkout_urls.py`, `paybuddy.py` |
| 5 · Тести | `orders/fixtures/orders.json`, `payments/tests.py`, `test_paybuddy.py` |

Адреси PayBuddy і власного callback уже лежать у `config/settings.py`
(`PAYBUDDY_API_URL`, `SHOP_CALLBACK_URL`) — беріть їх звідти, не з рядка в коді.

Логіку обробки можна винести з view в окремий `payments/services.py`, це
вітається.

## Перевірка руками

Повний цикл, як у житті (місія 4):

```bash
curl -X POST http://127.0.0.1:8000/api/payments/1/start/   # → checkout_url
```

Перевірки автоматизовано запускаються з теки `starter/`:

```bash
python manage.py test
python test_paybuddy.py
```

Для захисту webhook-ів задайте однаковий `PAYBUDDY_WEBHOOK_SECRET` у магазині
та сервісі PayBuddy. Якщо змінну не задано, локальний демо-сервіс працює без
перевірки секрету.

Відкрийте `checkout_url` у браузері, натисніть «Оплатити» і дивіться в журнал
http://127.0.0.1:9000/ та в стан замовлення. Кнопка «Redeliver» надсилає **ту саму**
подію ще раз.

Окремий webhook напряму, без реєстрації платежу:

```bash
curl -i -X POST http://127.0.0.1:8000/api/webhooks/payment/ \
     -H "Content-Type: application/json" \
     -d '{"event_id": "evt_1", "event": "payment.success", "order_id": 1, "amount": "1500.00"}'
```

Успішна доставка повертає `{"received": true}`, а повтор із тим самим
`event_id` — `{"received": true, "duplicate": true}`. Для перевірки симулятора
доступні сценарії `success`, `repeat`, `wrong-amount` та `unknown-order`:

```bash
python paybuddy.py --scenario success
python paybuddy.py --scenario repeat --event-id evt_repeat
python paybuddy.py --scenario wrong-amount
python paybuddy.py --scenario unknown-order
```

Стан замовлень видно в адмінці (`python manage.py createsuperuser`) або так:

```bash
python manage.py shell -c "from orders.models import Order; print(*Order.objects.all(), sep='\n')"
```

## Відповіді на питання рефлексії

1. **Чому платіжний сервіс надсилає webhook, а не магазин постійно питає про статус платежу?**  
   Webhook повідомляє магазин про зміну стану одразу, щойно вона відбулася, без циклічних запитів. Це зменшує зайве навантаження й затримку порівняно з постійним polling.

2. **Чому один webhook може прийти кілька разів?**  
   PayBuddy повторює доставку, якщо не отримав успішну HTTP-відповідь або стався мережевий збій. Перша спроба могла вже змінити замовлення, хоча відповідь загубилася дорогою назад.

3. **Що таке ідемпотентність і чому вона критична саме для платежів?**  
   Ідемпотентний обробник застосовує одну й ту саму подію не більше одного разу, навіть якщо запит повторюється. Унікальний `event_id` у `WebhookEvent` дозволяє розпізнати повтор і не змінювати замовлення вдруге.

4. **Чи можна довіряти даним, які приходять через HTTP?**  
   Ні: endpoint перевіряє структуру запиту, підтримуваний тип події, секрет (якщо налаштований), наявність замовлення та точний збіг суми. Неправильні або неузгоджені дані відхиляються без підтвердження платежу.

5. **Що станеться, якщо магазин обробив webhook, але не встиг відповісти PayBuddy?**  
   PayBuddy повторить доставку з тим самим `event_id`. Магазин знайде вже збережену подію, поверне `{"received": true, "duplicate": true}` і не застосовуватиме платіж повторно.

6. **Чому не можна змінювати статус замовлення лише на основі отриманого JSON?**  
   Вміст запиту сам по собі не доводить, що замовлення існує, ще очікує оплату або має саме цю суму. Обробник перевіряє ці умови та в межах транзакції записує подію й переводить лише `PENDING`-замовлення в `PAID`; якщо умовна зміна не вдалася, запис події відкочується.

7. **Звідки PayBuddy знає адресу вашого endpoint'а і чому ви не могли просто «дати йому доступ до бази»?**  
   Під час реєстрації платежу магазин передає `SHOP_CALLBACK_URL` PayBuddy у запиті до його API. База залишається приватною за межею магазину, а webhook дає окремий контрольований HTTP-контракт замість небезпечного прямого доступу зовнішнього сервісу до даних.
