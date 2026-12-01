from celery import shared_task
from flask import Flask

app = Flask(__name__)


@app.route("/orders/<int:order_id>")
def get_order(order_id):
    return {"id": order_id}


@app.post("/orders")
def create_order():
    return {}


@app.get("/health")
def health():
    return "ok"


@shared_task
def send_receipt(order_id):
    return order_id


def legacy():
    return "old"


app.add_url_rule("/legacy", "legacy", legacy)
