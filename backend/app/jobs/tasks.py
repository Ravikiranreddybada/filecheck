"""Job handlers. Each one is safe to run twice (the queue retries, and a stuck job runs again).

Queues: "media" (CPU work, no outside network) and "agent" (WhatsApp and the LLM).
"""
import logging
import re
import threading
import time
from datetime import timedelta

from app.core import clock, crypto, events, logs
from app.core.config import get_settings
from app.core.storage import get_storage
from app.jobs.queue import handler
from app.media import pipeline, timing
from app.media.files import sniff
from app.models import Customer, File, Message, OrderItem
from app.orders import service

log = logging.getLogger("jobs")
# One file check at a time in a process: two at once do not fit a 512 MB server (the one-process demo runs
# both the "instant" and the "media" worker threads).
_ONE_CHECK = threading.Lock()
URL = re.compile(r"https?://\S+")
WA_KINDS = {"jpeg": "image/jpeg", "png": "image/png", "pdf": "application/pdf"}  # rule R4: HEIC goes to the web


@handler("process_item", "media")
def process_item(db, p: dict) -> None:
    item = db.get(OrderItem, p["item_id"])
    if item is None or item.state != "checking":
        return
    original = service.current_file(db, item, "original")
    if original is None:
        return
    logs.order_code.set(item.order.code)
    order_id = item.order_id
    with timing.run(on_step=lambda step: events.progress(order_id, p["item_id"], step)) as ms:
        timing.add("queue_wait", p.get("_waited_ms", 0.0))
        kind, rules, options = item.spec.kind, dict(item.spec.rules), dict(item.options)
        is_sample, item_id, code, key = original.is_sample, item.id, item.spec.code, original.storage_key
        db.commit()  # no transaction stays open during the wait and the slow work
        with _ONE_CHECK:
            with timing.step("read"):
                data = get_storage().get(key)
            size = len(data)
            t = time.perf_counter()
            outcome = pipeline.process(kind, rules, data, options, is_sample)
            timing.add("pipeline", (time.perf_counter() - t) * 1000)
            del data
    t = time.perf_counter()
    service.apply_outcome(db, item_id, outcome, timings=ms)
    log.info("file check %s %d KB %s save=%.0fms", code, size // 1024,
             " ".join(f"{k}={v:.0f}ms" for k, v in ms.items()), (time.perf_counter() - t) * 1000)


@handler("deliver_item", "media")
def deliver_item(db, p: dict) -> None:
    service.deliver(db, p["item_id"])


@handler("payment_event", "media")
def payment_event(db, p: dict) -> None:
    from app.payments import service as payments

    payments.process_event(db, p["event_row_id"])


@handler("wa_send", "agent")
def wa_send(db, p: dict) -> None:
    from app.agent.mask import mask
    from app.whatsapp.client import get_whatsapp

    customer = db.get(Customer, p["customer_id"])
    if customer is None:
        return
    if customer.last_inbound_at is None or customer.last_inbound_at < clock.now() - timedelta(hours=24):
        log.info("not sent: outside the 24-hour window (a template would be needed)")
        return
    phone = crypto.decrypt(customer.phone_enc)
    wa = get_whatsapp()
    text = p.get("text", "")
    f = db.get(File, p["file_id"]) if p.get("file_id") else None
    if f is not None and f.deleted_at is None:
        item = db.get(OrderItem, f.item_id)
        ext = {"image/jpeg": "jpg", "image/png": "png", "application/pdf": "pdf"}.get(f.mime, "bin")
        wa_id = wa.send_document(db, phone, get_storage().get(f.storage_key), f"{item.spec.code}.{ext}", f.mime,
                                 text)
    else:
        f = None
        wa_id = wa.send_text(db, phone, text)
    db.add(Message(wa_id=wa_id, customer_id=customer.id, direction="out", kind="document" if f else "text",
                   text_masked=mask(URL.sub("[link]", text))[:2000], state="sent"))


@handler("wa_inbound", "agent")
def wa_inbound(db, p: dict) -> None:
    from app.agent import runner
    from app.whatsapp.client import get_whatsapp

    message = db.get(Message, p["message_id"])
    customer = db.get(Customer, p["customer_id"])
    if message is None or customer is None or message.state == "handled":
        return
    s = get_settings()
    inbox_id = None
    media = p.get("media")
    if media and media.get("id"):
        data, _mime = get_whatsapp().download_media(db, media["id"])  # at once: the URL ends in 5 minutes
        kind = sniff(data) or ""
        if kind not in WA_KINDS or len(data) > s.max_upload_bytes:
            runner.say(db, customer, "I can't read this file type on WhatsApp. Send a JPEG, PNG or PDF as a "
                                     f"Document, or upload it on the web (HEIC works there): {s.public_url}")
            message.state = "handled"
            return
        f = File(kind="inbox", customer_id=customer.id, storage_key=get_storage().put(data), mime=WA_KINDS[kind],
                 sha256=crypto.sha256_hex(data), size_bytes=len(data), is_sample=False,
                 delete_after=clock.now() + timedelta(hours=24))
        db.add(f)
        db.flush()
        inbox_id = f.id
    message.state = "handled"
    runner.handle(db, customer, message, inbox_id)
