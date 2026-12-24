"""Local test server for WhatsApp and Razorpay webhooks.

Run: python3 server.py whatsapp    or    python3 server.py razorpay
It listens on this computer only. A tunnel gives it a public address.
"""
import base64
import hashlib
import html
import json
import sys
import threading
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse
from common import call, setting, signature_ok

PORT = 8765
MAX_BODY = 1_000_000
GRAPH = "https://graph.facebook.com/v27.0"
SAMPLE = Path(__file__).with_name("sample.jpg")
MODE = sys.argv[1] if len(sys.argv) == 2 else ""
if MODE not in ("whatsapp", "razorpay"):
    raise SystemExit(__doc__)
if MODE == "whatsapp":
    CONFIG = {n: setting(n) for n in ("WHATSAPP_TOKEN", "WHATSAPP_PHONE_NUMBER_ID",
                                      "WHATSAPP_APP_SECRET", "WHATSAPP_VERIFY_TOKEN")}
    if not SAMPLE.exists():
        raise SystemExit("sample.jpg is missing. Run the local media test first.")
else:
    CONFIG = {n: setting(n) for n in ("RAZORPAY_KEY_ID", "RAZORPAY_KEY_SECRET", "RAZORPAY_WEBHOOK_SECRET")}
    if not CONFIG["RAZORPAY_KEY_ID"].startswith("rzp_test_"):
        raise SystemExit("Stopped: this is not a TEST key. Use a key that starts with rzp_test_.")


def auth():
    return {"Authorization": f"Bearer {CONFIG['WHATSAPP_TOKEN']}"}


def send_sample(to):
    """Upload sample.jpg, then send it as a document so WhatsApp should not compress it."""
    mark = uuid.uuid4().hex
    parts = (f'--{mark}\r\nContent-Disposition: form-data; name="messaging_product"\r\n\r\nwhatsapp\r\n'
             f'--{mark}\r\nContent-Disposition: form-data; name="file"; filename="sample.jpg"\r\n'
             f'Content-Type: image/jpeg\r\n\r\n').encode() + SAMPLE.read_bytes() + f"\r\n--{mark}--\r\n".encode()
    phone = CONFIG["WHATSAPP_PHONE_NUMBER_ID"]
    status, raw = call(f"{GRAPH}/{phone}/media", body=parts,
                       headers={**auth(), "Content-Type": f"multipart/form-data; boundary={mark}"})
    print(f"upload: HTTP {status}")
    if status != 200:
        return print(raw.decode(errors="replace")[:500])
    status, raw = call(f"{GRAPH}/{phone}/messages", headers=auth(), body={
        "messaging_product": "whatsapp", "recipient_type": "individual", "to": to, "type": "document",
        "document": {"id": json.loads(raw)["id"], "filename": "sample.jpg",
                     "caption": "Test file. Please send this file back to me as a document."}})
    print(f"send document: HTTP {status}", "" if status == 200 else raw.decode(errors="replace")[:500])


def check_media(media_id, kind):
    status, raw = call(f"{GRAPH}/{media_id}", headers=auth())
    if status != 200:
        return print(f"media lookup: HTTP {status}", raw.decode(errors="replace")[:500])
    status, data = call(json.loads(raw)["url"], headers=auth())
    same = hashlib.sha256(data).digest() == hashlib.sha256(SAMPLE.read_bytes()).digest()
    print(f"received {kind}: HTTP {status}, {len(data) / 1024:.0f} KB, same as sample.jpg: {'YES' if same else 'NO'}")


def handle_whatsapp(event):
    for entry in event.get("entry", []):
        for change in entry.get("changes", []):
            value = change.get("value", {})
            for state in value.get("statuses", []):
                print("delivery state:", state.get("status"), state.get("errors", ""))
            for message in value.get("messages", []):
                kind = message.get("type")
                print("PASS message reached the webhook, type:", kind)
                if kind == "text":
                    send_sample(message["from"])
                elif kind in ("image", "document"):
                    check_media(message[kind]["id"], kind)


def run_job(event):
    try:
        handle_whatsapp(event)
    except Exception as error:  # a background thread must report, not die quietly
        print(f"ERROR {type(error).__name__}: {error}")


def create_order():
    pair = f"{CONFIG['RAZORPAY_KEY_ID']}:{CONFIG['RAZORPAY_KEY_SECRET']}".encode()
    status, raw = call("https://api.razorpay.com/v1/orders", body={"amount": 4900, "currency": "INR", "receipt": "risk-test"},
                       headers={"Authorization": "Basic " + base64.b64encode(pair).decode()})
    if status != 200:
        raise SystemExit(f"FAIL create order: HTTP {status} {raw.decode(errors='replace')[:500]}")
    print("PASS test order created")
    return json.loads(raw)["id"]


def checkout_page():
    options = json.dumps({"key": CONFIG["RAZORPAY_KEY_ID"], "order_id": ORDER_ID, "name": "Risk test",
                          "callback_url": f"http://localhost:{PORT}/paid"})
    return (f"<!doctype html><meta charset=utf-8><title>Razorpay test</title><h1>Test payment of ₹49</h1>"
            f"<p>Order {html.escape(ORDER_ID)}. No real money.</p><button id=pay>Pay in test mode</button>"
            f"<script src=https://checkout.razorpay.com/v1/checkout.js></script>"
            f"<script>document.getElementById('pay').onclick=()=>new Razorpay({options}).open()</script>")


class Handler(BaseHTTPRequestHandler):
    def reply(self, status, text="", kind="text/plain"):
        data = text.encode()
        self.send_response(status)
        self.send_header("Content-Type", f"{kind}; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *args):
        """Quiet: the verify token is in the address, so do not log addresses."""

    def do_GET(self):
        url = urlparse(self.path)
        query = {k: v[0] for k, v in parse_qs(url.query).items()}
        if MODE == "razorpay" and url.path == "/":
            return self.reply(200, checkout_page(), "text/html")
        if MODE == "whatsapp" and url.path == "/whatsapp":
            good = query.get("hub.mode") == "subscribe" and query.get("hub.verify_token") == CONFIG["WHATSAPP_VERIFY_TOKEN"]
            print("webhook check from Meta:", "PASS" if good else "FAIL, the verify token is different")
            return self.reply(200, query.get("hub.challenge", "")) if good else self.reply(403)
        return self.reply(404)

    def do_POST(self):
        size = self.headers.get("Content-Length", "")
        if not size.isdigit() or int(size) > MAX_BODY:
            return self.reply(413)
        body = self.rfile.read(int(size))
        if MODE == "whatsapp" and self.path == "/whatsapp":
            received = (self.headers.get("X-Hub-Signature-256") or "").removeprefix("sha256=")
            if not signature_ok(CONFIG["WHATSAPP_APP_SECRET"], body, received):
                print("FAIL WhatsApp webhook signature is wrong")
                return self.reply(401)
            self.reply(200)
            return threading.Thread(target=run_job, args=(json.loads(body),), daemon=True).start()
        if MODE == "razorpay" and self.path == "/razorpay":
            if not signature_ok(CONFIG["RAZORPAY_WEBHOOK_SECRET"], body, self.headers.get("X-Razorpay-Signature")):
                print("FAIL Razorpay webhook signature is wrong")
                return self.reply(401)
            print("PASS Razorpay webhook:", json.loads(body).get("event"), "| event id present:",
                  bool(self.headers.get("x-razorpay-event-id")))
            return self.reply(200)
        if MODE == "razorpay" and self.path == "/paid":
            form = {k: v[0] for k, v in parse_qs(body.decode()).items()}
            signed = f"{ORDER_ID}|{form.get('razorpay_payment_id', '')}".encode()
            good = signature_ok(CONFIG["RAZORPAY_KEY_SECRET"], signed, form.get("razorpay_signature"))
            print("payment result from the browser:", "PASS" if good else "FAIL")
            return self.reply(200, "Payment checked. You can close this page." if good else "Payment failed the check.")
        return self.reply(404)


if __name__ == "__main__":
    sys.stdout.reconfigure(line_buffering=True)
    ORDER_ID = create_order() if MODE == "razorpay" else ""
    print(f"{MODE} test server is ready on http://localhost:{PORT}")
    ThreadingHTTPServer(("127.0.0.1", PORT), Handler).serve_forever()
