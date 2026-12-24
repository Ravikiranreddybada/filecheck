"""Status messages to the customer. Web customers watch their order page; WhatsApp customers get a message.

Private links go straight from our server to WhatsApp. The AI agent never sees them (plan 7.2).
"""
from sqlalchemy.orm import Session

from app.core import crypto
from app.core.config import get_settings
from app.jobs.queue import enqueue
from app.models import Order, OrderItem


def order_link(order: Order) -> str:
    return f"{get_settings().public_url}/o/{order.id}?t={crypto.decrypt(order.access_enc)}"


def pay_link(order: Order) -> str:
    return f"{get_settings().public_url}/pay/{order.id}?t={crypto.decrypt(order.access_enc)}"


def rupees(paise: int) -> str:
    return f"₹{paise // 100}" + (f".{paise % 100:02d}" if paise % 100 else "")


def send(db: Session, order: Order, text: str, file_id: str | None = None) -> None:
    if order.channel != "whatsapp" or not order.customer_id:
        return
    enqueue(db, "wa_send", {"customer_id": order.customer_id, "order_id": order.id, "text": text,
                            "file_id": file_id})


def item_failed(db: Session, order: Order, item: OrderItem) -> None:
    send(db, order, f"Your {item.spec.name} did not pass the check: {item.reason} Please send a new file.")


def fields_needed(db: Session, order: Order, item: OrderItem) -> None:
    send(db, order, f"We read your document. Please check the name, date of birth, and number here: "
                    f"{order_link(order)}")


def ready_to_pay(db: Session, order: Order) -> None:
    send(db, order, f"Your file passed the checks. Order {order.code}, total {rupees(order.total_paise)}. "
                    f"Pay here (test mode, no real money): {pay_link(order)}")


def paid(db: Session, order: Order) -> None:
    send(db, order, f"Payment received for order {order.code}. Your file is in review now.")


def needs_new_upload(db: Session, order: Order, item: OrderItem) -> None:
    send(db, order, f"Please send your {item.spec.name} again: {item.reason}")


def delivered(db: Session, order: Order, item: OrderItem, link: str, file_id: str) -> None:
    days = get_settings().file_keep_days
    send(db, order, f"Your {item.spec.name} is ready. Download it here (works for {days} days): {link}",
         file_id=file_id)


def zip_ready(db: Session, order: Order, link: str) -> None:
    days = get_settings().file_keep_days
    send(db, order, f"All files of order {order.code} are in one ZIP here (works for up to {days} days): {link}")


def reminder(db: Session, order: Order) -> None:
    send(db, order, f"Your order {order.code} is waiting for payment: {pay_link(order)}")


def refunded(db: Session, order: Order, item: OrderItem) -> None:
    send(db, order, f"We refunded {rupees(item.price_paise)} for your {item.spec.name} (test mode).")
