"""Legal state moves (plan section 6.1). Every change goes through move_item() or move_order().

Extra edges beyond the plan diagram, recorded in docs/design.md:
- awaiting_payment -> open: the customer replaced or removed a file before paying.
- ready -> needs_customer: a late payment arrived after the unpaid files were deleted.
- checking -> in_review: a file replaced after payment goes back to review, no second payment.
- in_review -> checking: staff press "redo"; the pipeline runs again and the item returns to review.
- approved -> refunded: an admin refunds an item that was approved but not yet delivered.
"""
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core import events
from app.models import Order, OrderEvent, OrderItem

ITEM_MOVES: dict[str, set[str]] = {
    "waiting_file": {"checking", "removed"},
    "checking": {"needs_customer", "ready", "in_review"},
    "needs_customer": {"checking", "removed", "refunded"},
    "ready": {"in_review", "checking", "removed", "needs_customer"},
    "in_review": {"approved", "needs_customer", "refunded", "checking"},
    "approved": {"delivered", "refunded"},
    "delivered": set(),
    "refunded": set(),
    "removed": set(),
}
ITEM_DONE = {"delivered", "refunded"}

ORDER_MOVES: dict[str, set[str]] = {
    "open": {"awaiting_payment", "expired"},
    "awaiting_payment": {"paid", "expired", "open"},
    "expired": {"paid"},
    "paid": {"complete"},
    "complete": {"closed"},
    "closed": set(),
}


class IllegalMove(Exception):
    pass


def lock_order(db: Session, order_id: str) -> Order:
    """Lock the order row. Every item and order move for one order runs under this lock."""
    order = db.scalar(select(Order).where(Order.id == order_id).with_for_update())
    if order is None:
        raise LookupError("order not found")
    return order


def move_item(db: Session, item: OrderItem, to: str, actor: str, note: str = "") -> None:
    if to not in ITEM_MOVES[item.state]:
        raise IllegalMove(f"item {item.state} -> {to}")
    db.add(OrderEvent(order_id=item.order_id, item_id=item.id, from_state=item.state, to_state=to,
                      actor=actor, note=note[:500]))
    item.state = to
    events.announce(db, item.order_id, item.id)  # sent when this transaction commits


def move_order(db: Session, order: Order, to: str, actor: str, note: str = "") -> None:
    if to not in ORDER_MOVES[order.state]:
        raise IllegalMove(f"order {order.state} -> {to}")
    db.add(OrderEvent(order_id=order.id, from_state=order.state, to_state=to, actor=actor, note=note[:500]))
    order.state = to
    events.announce(db, order.id)


def note(db: Session, order_id: str, item_id: str | None, state: str, actor: str, text: str) -> None:
    """An event that is not a state move (redo, field change, link resent)."""
    db.add(OrderEvent(order_id=order_id, item_id=item_id, from_state=state, to_state=state, actor=actor,
                      note=text[:500]))
