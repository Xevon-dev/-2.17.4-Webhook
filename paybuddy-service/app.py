"""PayBuddy — платіжний сервіс на Flask. Код викладача: читати можна, писати не треба.

Це той «чужий сервер», який надсилає магазину webhook-и. Він працює так само, як
справжні платіжні сервіси:

1. магазин реєструє платіж і **сам повідомляє свою адресу** (`callback_url`);
2. покупець натискає «Оплатити» на сторінці PayBuddy (не на сторінці магазину);
3. PayBuddy ставить доставку webhook-а в чергу і надсилає її на ту адресу;
4. якщо магазин не відповів 2xx — PayBuddy **повторює** з паузами 1, 2, 4, 8 с,
   і кожна спроба повторює **той самий `event_id`**;
5. усі спроби видно в журналі доставок: http://127.0.0.1:9000/

Запуск (третій термінал, окремий venv не потрібен):

    pip install -r requirements.txt
    python app.py                       # http://127.0.0.1:9000

Опційно: секрет, яким PayBuddy підписує запити (бонус A в завданні) —

    PAYBUDDY_WEBHOOK_SECRET=my-secret-token python app.py

Дані живуть у пам'яті процесу: перезапуск = чистий сервіс.
"""
import itertools
import os
import threading
import time
import uuid
from queue import Queue

import requests
from flask import Flask, abort, jsonify, redirect, render_template_string, request

app = Flask(__name__)

SECRET = os.environ.get("PAYBUDDY_WEBHOOK_SECRET", "")
MAX_ATTEMPTS = int(os.environ.get("PAYBUDDY_MAX_ATTEMPTS", "6"))
TIMEOUT = float(os.environ.get("PAYBUDDY_TIMEOUT", "5"))

# Сховище в пам'яті. Один lock на все: сервіс навчальний, швидкодія не мета.
LOCK = threading.Lock()
PAYMENTS = {}          # payment_id -> dict
DELIVERIES = {}        # delivery_id -> dict
DELIVERY_IDS = itertools.count(1)
OUTBOX = Queue()       # delivery_id, які чекають на відправлення

EVENT_TYPES = {"success": "payment.success", "failed": "payment.failed"}


# --------------------------------------------------------------------------- API


@app.post("/payments")
def create_payment():
    """Магазин реєструє платіж. Саме тут він ВПЕРШЕ повідомляє свою адресу.

    Очікує JSON: {"order_id": 1, "amount": "1500.00", "callback_url": "http://..."}
    Повертає: {"payment_id": "pay_...", "checkout_url": "http://127.0.0.1:9000/pay/pay_..."}
    """
    data = request.get_json(silent=True) or {}
    missing = [f for f in ("order_id", "amount", "callback_url") if not data.get(f)]
    if missing:
        return jsonify({"error": "missing_fields", "fields": missing}), 400

    payment_id = f"pay_{uuid.uuid4().hex[:10]}"
    payment = {
        "payment_id": payment_id,
        "order_id": data["order_id"],
        "amount": str(data["amount"]),
        "callback_url": data["callback_url"],
        "status": "AWAITING_PAYMENT",
        "created_at": time.strftime("%H:%M:%S"),
    }
    with LOCK:
        PAYMENTS[payment_id] = payment
    return jsonify({
        "payment_id": payment_id,
        "checkout_url": f"{request.host_url.rstrip('/')}/pay/{payment_id}",
        "status": payment["status"],
    }), 201


@app.get("/payments/<payment_id>")
def get_payment(payment_id):
    with LOCK:
        payment = PAYMENTS.get(payment_id)
    if payment is None:
        abort(404)
    return jsonify(payment)


@app.post("/pay/<payment_id>/<outcome>")
def pay(payment_id, outcome):
    """Покупець натиснув кнопку на сторінці PayBuddy. Магазин про це ще не знає."""
    if outcome not in EVENT_TYPES:
        abort(404)
    with LOCK:
        payment = PAYMENTS.get(payment_id)
        if payment is None:
            abort(404)
        payment["status"] = "PAID" if outcome == "success" else "FAILED"
        delivery = _new_delivery(payment, EVENT_TYPES[outcome])
    OUTBOX.put(delivery["id"])
    if request.form.get("ui"):
        return redirect("/")
    return jsonify(delivery), 202


@app.post("/deliveries/<int:delivery_id>/redeliver")
def redeliver(delivery_id):
    """Надіслати ту саму подію ще раз — той самий event_id. Кнопка «Redeliver»
    є в кожного справжнього провайдера; у магазині це має дати `duplicate`."""
    with LOCK:
        source = DELIVERIES.get(delivery_id)
        if source is None:
            abort(404)
        payment = PAYMENTS[source["payment_id"]]
        delivery = _new_delivery(payment, source["event_type"], event_id=source["event_id"])
    OUTBOX.put(delivery["id"])
    if request.form.get("ui"):
        return redirect("/")
    return jsonify(delivery), 202


@app.get("/deliveries")
def list_deliveries():
    with LOCK:
        return jsonify(sorted(DELIVERIES.values(), key=lambda d: d["id"], reverse=True))


def _new_delivery(payment, event_type, event_id=None):
    """Викликати лише під LOCK."""
    delivery = {
        "id": next(DELIVERY_IDS),
        "payment_id": payment["payment_id"],
        "callback_url": payment["callback_url"],
        "event_id": event_id or f"evt_{uuid.uuid4().hex[:12]}",
        "event_type": event_type,
        "payload": {
            "event_id": event_id or "",  # буде заповнено нижче
            "event": event_type,
            "order_id": payment["order_id"],
            "amount": payment["amount"],
        },
        "state": "PENDING",
        "attempts": [],
    }
    delivery["payload"]["event_id"] = delivery["event_id"]
    DELIVERIES[delivery["id"]] = delivery
    return delivery


# ------------------------------------------------------------------- доставка


def deliver(delivery):
    """Надсилає webhook, повторюючи, поки магазин не відповість 2xx.

    Правила ті самі, що в Stripe чи LiqPay:
      2xx  — доставлено, більше не повторюємо;
      4xx  — магазин сказав «твої дані неправильні», повтор нічого не змінить;
      5xx або немає відповіді — проблема на боці магазину, повторюємо з паузою.
    """
    headers = {"X-Webhook-Secret": SECRET} if SECRET else {}
    delay = 1
    for attempt in range(1, MAX_ATTEMPTS + 1):
        record = {"n": attempt, "at": time.strftime("%H:%M:%S")}
        try:
            response = requests.post(
                delivery["callback_url"],
                json=delivery["payload"],
                headers=headers,
                timeout=TIMEOUT,
            )
        except requests.RequestException as exc:
            record["result"] = f"немає відповіді ({type(exc).__name__})"
            record["ok"] = False
        else:
            record["result"] = f"{response.status_code} {response.text[:120]}"
            record["ok"] = response.ok
            record["status_code"] = response.status_code

        with LOCK:
            delivery["attempts"].append(record)
            if record["ok"]:
                delivery["state"] = "DELIVERED"
            elif record.get("status_code", 500) < 500:
                delivery["state"] = "REJECTED"
            else:
                delivery["state"] = "RETRYING"
            state = delivery["state"]

        if state != "RETRYING":
            return
        if attempt < MAX_ATTEMPTS:
            time.sleep(delay)
            delay *= 2  # 1, 2, 4, 8 — не добиваємо сервер, якому й так погано

    with LOCK:
        delivery["state"] = "FAILED"


def worker():
    while True:
        delivery_id = OUTBOX.get()
        with LOCK:
            delivery = DELIVERIES[delivery_id]
        try:
            deliver(delivery)
        except Exception as exc:  # воркер не має права померти
            with LOCK:
                delivery["state"] = "ERROR"
                delivery["attempts"].append({"n": 0, "result": repr(exc), "ok": False})
        finally:
            OUTBOX.task_done()


# ------------------------------------------------------------------ сторінки

BASE_CSS = """
body { font-family: -apple-system, system-ui, sans-serif; margin: 2rem auto; max-width: 54rem;
       color: #1c1c1e; }
h1 { font-size: 1.4rem; } h2 { font-size: 1.05rem; margin-top: 2rem; }
table { border-collapse: collapse; width: 100%; font-size: .85rem; }
th, td { border-bottom: 1px solid #e3e3e6; padding: .4rem .5rem; text-align: left;
         vertical-align: top; }
th { color: #6b6b70; font-weight: 600; }
code { background: #f2f2f4; padding: .1rem .3rem; border-radius: 3px; }
button { font: inherit; padding: .25rem .6rem; border: 1px solid #c7c7cc; border-radius: 5px;
         background: #fff; cursor: pointer; }
.s { font-weight: 600; } .DELIVERED { color: #1a7f37; } .FAILED, .ERROR { color: #b3261e; }
.REJECTED { color: #9a6700; } .RETRYING, .PENDING { color: #6b6b70; }
.empty { color: #6b6b70; font-size: .85rem; }
"""

DASHBOARD = """
<!doctype html><html lang="uk"><head><meta charset="utf-8">
<title>PayBuddy</title><meta http-equiv="refresh" content="3">
<style>{{ css }}</style></head><body>
<h1>PayBuddy <span class=empty>· платіжний сервіс · сторінка сама оновлюється кожні 3 с</span></h1>

<h2>Платежі</h2>
{% if payments %}
<table><tr><th>payment_id<th>замовлення<th>сума<th>callback_url<th>стан<th></tr>
{% for p in payments %}
<tr><td><code>{{ p.payment_id }}</code><td>#{{ p.order_id }}<td>{{ p.amount }}
    <td class=empty>{{ p.callback_url }}<td class="s {{ p.status }}">{{ p.status }}
    <td><form method=post action="/pay/{{ p.payment_id }}/success" style="display:inline">
          <input type=hidden name=ui value=1><button>Оплатити</button></form>
        <form method=post action="/pay/{{ p.payment_id }}/failed" style="display:inline">
          <input type=hidden name=ui value=1><button>Відхилити</button></form></tr>
{% endfor %}</table>
{% else %}
<p class=empty>Ще жодного платежу. Магазин має зареєструвати його сам:<br>
<code>POST /api/payments/1/start/</code> на боці магазину → той викличе
<code>POST http://127.0.0.1:9000/payments</code>.</p>
{% endif %}

<h2>Доставки webhook-ів</h2>
{% if deliveries %}
<table><tr><th>#<th>event_id<th>подія<th>стан<th>спроби<th></tr>
{% for d in deliveries %}
<tr><td>{{ d.id }}<td><code>{{ d.event_id }}</code><td>{{ d.event_type }}
    <td class="s {{ d.state }}">{{ d.state }}
    <td>{% for a in d.attempts %}{{ a.n }}) {{ a.at }} — {{ a.result }}<br>{% endfor %}
    <td><form method=post action="/deliveries/{{ d.id }}/redeliver">
          <input type=hidden name=ui value=1><button>Redeliver</button></form></tr>
{% endfor %}</table>
<p class=empty>Redeliver надсилає <b>той самий event_id</b> — магазин має відповісти
<code>200 {"duplicate": true}</code>, а не оплатити замовлення вдруге.</p>
{% else %}
<p class=empty>Доставок ще не було: зареєструйте платіж і натисніть «Оплатити».</p>
{% endif %}
</body></html>
"""

CHECKOUT = """
<!doctype html><html lang="uk"><head><meta charset="utf-8">
<title>Оплата {{ p.payment_id }}</title><style>{{ css }}</style></head><body>
<h1>Оплата замовлення #{{ p.order_id }}</h1>
<p>Сума до сплати: <b>{{ p.amount }}</b><br>
<span class=empty>Це сторінка PayBuddy, не магазину. Магазин зараз не знає нічого.</span></p>
<form method=post action="/pay/{{ p.payment_id }}/success" style="display:inline">
  <input type=hidden name=ui value=1><button>Оплатити</button></form>
<form method=post action="/pay/{{ p.payment_id }}/failed" style="display:inline">
  <input type=hidden name=ui value=1><button>Відхилити</button></form>
<p class=empty>Після натискання PayBuddy надішле webhook на<br><code>{{ p.callback_url }}</code></p>
</body></html>
"""


@app.get("/")
def dashboard():
    with LOCK:
        payments = list(PAYMENTS.values())
        deliveries = sorted(DELIVERIES.values(), key=lambda d: d["id"], reverse=True)
    return render_template_string(DASHBOARD, css=BASE_CSS, payments=payments, deliveries=deliveries)


@app.get("/pay/<payment_id>")
def checkout(payment_id):
    with LOCK:
        payment = PAYMENTS.get(payment_id)
    if payment is None:
        abort(404)
    return render_template_string(CHECKOUT, css=BASE_CSS, p=payment)


threading.Thread(target=worker, daemon=True, name="paybuddy-outbox").start()

if __name__ == "__main__":
    print(f"PayBuddy: http://127.0.0.1:9000  (секрет {'увімкнено' if SECRET else 'вимкнено'})")
    app.run(port=9000, threaded=True, use_reloader=False)
