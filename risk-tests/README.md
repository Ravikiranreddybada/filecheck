# Risk tests

Put keys only in `accounts/.env`. Never paste them in chat. That file is ignored by Git.

```bash
cp accounts/env.example accounts/.env
```

## 1. Gemini (free key from Google AI Studio, project with no billing)

```bash
cd accounts && uv run --no-project --python 3.12 --with google-genai python gemini_test.py
```

Pass: 4 PASS lines for one model. Also write down the limits that AI Studio shows.

## 2. Razorpay (test keys only)

```bash
cd accounts && python3 server.py razorpay
```

1. Open http://localhost:8765 and pay with a test method from the Razorpay docs.
2. Pass: `payment result from the browser: PASS`.
3. For the webhook: start the tunnel below. In the Razorpay test dashboard, add `<tunnel address>/razorpay`, your webhook secret, and the event `payment.captured`. Pay again.

## 3. WhatsApp (Meta app with a test number, your phone on the allowed list)

```bash
cd accounts && python3 server.py whatsapp
```

1. Start the tunnel. In the Meta app, set the webhook to `<tunnel address>/whatsapp`, add your verify token, and subscribe to `messages`.
2. Send "hi" from your phone to the test number. Pass: the message reaches the webhook.
3. You get `sample.jpg` as a document. Send it back as a document. `same as sample.jpg: YES` means WhatsApp did not change it.
4. Send any photo the normal way. This shows how much WhatsApp shrinks it.

## Tunnel (a free public address for tests 2 and 3; stop it after the test)

```bash
docker run --rm cloudflare/cloudflared:latest tunnel --url http://host.docker.internal:8765
```

## 4. Oracle server

Copy the `local` folder to the server, then run these there. Compare with section 1.5 of the plan.

```bash
docker build -t filecheck-risk local
```

```bash
docker run --rm --network none filecheck-risk python ocr_test.py rapidocr
```

```bash
docker run --rm --network none filecheck-risk python media_test.py
```

## 5. Load test: 50 uploads at once

From `backend/`, run the API on its own port so its memory is measured alone, plus some instant workers:

```bash
uv run python -m uvicorn app.main:app --port 8101 &      # note its PID
uv run python -m app.cli worker instant &                 # repeat for more workers
uv run python ../risk-tests/load_upload.py --users 50 --base http://127.0.0.1:8101 --api-pid <PID>
```

Pass: `PASS`, meaning no errors and the API under 500 MB. Each customer uses its own `X-Forwarded-For`
address, so the per-IP limits treat them as different people. Results on the laptop are in
[docs/plan-ui-speed.md](../docs/plan-ui-speed.md), section 6.
