# FileCheck

**Upload a photo or document, and get back a file that passes a strict official spec, first time.**

A customer in India uploads a photo or document on the web or on WhatsApp, pays, and gets back a file that meets an exact official rule: an India passport photo, a UPSC signature, a certificate PDF under 200 KB, a KYC selfie, a PAN card image. The check runs at once and says exactly what to fix ("face too small", "glare on the card", "file is 312 KB, limit is 200 KB"), before anyone pays.

> **This is a demo and portfolio project.** Payments are in **test mode**, and no real money moves. Don't upload real personal documents.

<p align="center">
  <img src="docs/ui-screens/desktop-1b-choose.png" alt="FileCheck: the Choose a document dialog, with the spec card and a before/after preview with rulers" width="62%">
  &nbsp;
  <img src="docs/ui-screens/phone-4-result.png" alt="The check result on a phone" width="22%">
</p>

## Live demo

| | Address |
|---|---|
| Shop | https://filecheck-india.vercel.app |
| Ops dashboard | https://filecheck-india.vercel.app/ops (login `demo@example.com` / `demo-pass-123`) |
| API health | https://filecheck-api-sztc.onrender.com/api/healthz |

The demo backend runs on Render's free plan, which sleeps after 15 minutes without visitors. **The first page can then take about a minute to load**; the site keeps retrying while the server wakes. Nothing keeps it awake on purpose: the free hours are shared by every service in the Render workspace. Uploaded files are wiped on each restart. The `demo` role sees and acts on sample orders only.

## Contents

- [What it does](#what-it-does)
- [How it works](#how-it-works)
- [Tech stack](#tech-stack)
- [Run it on a laptop](#run-it-on-a-laptop)
- [Tests](#tests)
- [Command line](#command-line)
- [Deploy](#deploy)
- [Project layout](#project-layout)
- [Further reading](#further-reading)

## What it does

### V1: one file, start to finish

- A home page with one main action, **Choose a document**: a chooser with the spec's size, KB, format, background and price, a before/after preview with rulers in the spec's real shape, and a link to the official rule. Below it, one tile per document group (Banking and KYC, cards, passport and visa, exams, ID PDFs); each group page is laid out to suit its files, and `/specs` is one searchable list of everything.
- An upload with an instant check that says exactly what to fix.
- A watermarked preview, field confirmation for documents, and a test payment.
- A full WhatsApp order with an AI agent working through MCP tools. The AI suggests, but code decides: it can't take money, approve a file or change an order's state.
- A staff review queue, a private download link that works for 7 days, automatic file deletion, and SLA alerts to Telegram.

### V2: automation and scale

| Feature | Where |
|---|---|
| Auto-approve: hard checks first, then a score and a limit | Ops → Auto-approve |
| Shadow mode: record what the system would do while staff still decide | Ops → Auto-approve, compared in Ops → Analytics |
| A random 10% audit of auto-approved files | Ops → Auto-approve → Open audits |
| Analytics: orders per day, channel split, time per step, share with no human work, why files failed, late items | Ops → Analytics |
| SLA report: a daily summary to Telegram, plus a per-item CSV | Ops → Analytics → Download SLA CSV, or `python -m app.cli report` |
| Family order: many people and files, one payment | Order page → "Add another person or file" |
| Bulk order: one CSV and many files. Bad rows are listed and good rows go ahead | `/bulk` (linked from the home page) |
| Part failure: one bad file doesn't stop the others, and the customer replaces only that file | Order page |
| ZIP result: one private link to a ZIP with clear file names (`01_Asha_in_passport_photo.jpg`) | Order page, once every file is delivered |

### Banking, KYC and card files

Each file type has its own fixed shape, and each spec crops to its own:

| File | Shape | What we do |
|---|---|---|
| KYC selfie, CKYC photo, bank signature | 3:4, 200×230 px, up to 600 px wide | Crop, resize and compress to the lender's numbers |
| PAN or ID card image | ID-1 card shape (1.586:1), colour, 800 to 1600 px wide | Find the card, flatten it, check glare and blur, read the fields, check the PAN's own letters. No Aadhaar |
| Bank statement PDF | The original | Check only: no password, real text, under the limit. The same bytes come back |
| Wallet card art (Apple Pay, Google Pay) | 1536×969 px PNG | Smart crop (faces first, then detail). Refuse transparency, card numbers or expiry dates. Never enlarge |
| App icon for card art | 100×100 px PNG | Smart crop, no transparency |
| Custom card photo | Card shape, 840 px or more | Smart crop that keeps faces whole. Refuse phone numbers and web or email addresses |
| Photo of your card (card check) | Card shape JPEG | Refuse the back, read the number (Luhn), mask all but the first 6 and last 4 digits, read it again, and delete the original at once (PCI DSS, rule R13 in [PLAN.md](PLAN.md)) |

## How it works

```mermaid
flowchart LR
  B[Browser, phone or desktop] --> WEB[React site]
  WA[WhatsApp] --> API
  RZ[Razorpay test mode] --> API
  WEB -->|/api| API[FastAPI: orders, webhooks, ops, live updates]
  API --> PG[(Postgres: data, job queue, rate limits)]
  PG -. LISTEN/NOTIFY .-> API
  API --> FS[(Private files: disk or S3)]
  PG --> WI[Instant worker: one customer's upload]
  PG --> WM[Media worker: bulk, re-runs, delivery]
  PG --> AG[Agent worker]
  WI --> FS
  WM --> FS
  AG --> MCP[MCP tools] --> API
  AG --> LLM[Gemini, or a scripted stand-in]
  API --> TG[Telegram alerts]
```

1. **One order service.** Web, WhatsApp and ops all use the same rules. No channel has logic of its own.
2. **Webhooks answer fast.** Check the signature, save the event, return 200, then do the work in a job.
3. **The job queue is Postgres itself** (`FOR UPDATE SKIP LOCKED`). A job saves in the same transaction as the change it belongs to, and there's no Redis to run.
4. **Every outside service sits behind an interface.** Payments, WhatsApp, the LLM, alerts and file storage each have a `fake` or offline version, so the whole app runs with no accounts at all.
5. **Private by default.** Personal fields are encrypted (Fernet), files are never public, and originals are deleted on a timer.

## Tech stack

| Part | Choice |
|---|---|
| Web | React 19, Vite, TypeScript, Tailwind |
| API | FastAPI, Pydantic, SQLAlchemy 2, Alembic |
| Database and queue | Postgres 17 (data, job queue, shared rate limits, live updates over LISTEN/NOTIFY) |
| Images | Pillow, pillow-heif (iPhone HEIC), OpenCV |
| Faces and OCR | MediaPipe, RapidOCR on ONNX Runtime |
| PDF | img2pdf, pikepdf, pypdfium2 |
| Agent | Official MCP Python SDK, Gemini (or a scripted LLM offline) |
| Tests | pytest (real Postgres, golden files), Vitest, Playwright |
| Hosting | Docker Compose plus Caddy on one server, or Vercel plus Render for the free demo |

## Run it on a laptop

You need Python 3.12 with [uv](https://docs.astral.sh/uv/), Node 22 or newer, and Docker (for Postgres).

```bash
# 1. Postgres on port 55432, with a second database for the tests
docker run -d --name filecheck-pg -p 127.0.0.1:55432:5432 \
  -e POSTGRES_USER=filecheck -e POSTGRES_PASSWORD=filecheck -e POSTGRES_DB=filecheck postgres:16-alpine
docker exec filecheck-pg createdb -U filecheck filecheck_test

# 2. Backend: tables, seed specs, ops users, then one process with the API, the 3 workers and the scheduler
cd backend
cp .env.example .env                 # the dev defaults work offline: fake payments, fake WhatsApp, log alerts
uv sync
uv run python -m app.cli migrate
uv run python -m app.cli seed
FILECHECK_PASSWORD=admin-pass-123 uv run python -m app.cli create-user admin@example.com admin
FILECHECK_PASSWORD=demo-pass-123  uv run python -m app.cli create-user demo@example.com demo
uv run python -m app.cli dev         # API on http://127.0.0.1:8100

# 3. Frontend, in a second terminal
cd frontend
npm install
npm run dev                          # http://127.0.0.1:5173
```

| Page | Address |
|---|---|
| Shop | http://127.0.0.1:5173 |
| Bulk order | http://127.0.0.1:5173/bulk |
| Fake WhatsApp chat | http://127.0.0.1:5173/dev/chat |
| Ops dashboard | http://127.0.0.1:5173/ops |
| API docs | http://127.0.0.1:8100/api/docs |

Run only one `app.cli dev` against a database. Each one runs its own workers on the shared job queue, and an old process still running older code will pick up jobs too.

### Bulk order CSV

There's one row per file. The header row is required, and column names aren't case-sensitive. A bulk order takes up to 50 rows.

```csv
file,spec,name,size_limit_kb
asha_photo.jpg,in_passport_photo,Asha,
asha_sign.jpg,in_passport_signature,Asha,
ravi_marksheet.pdf,id_certificate_pdf,Ravi,200
```

| Column | Required | Meaning |
|---|---|---|
| `file` | yes | The file's name, as uploaded with the CSV |
| `spec` | yes | A spec code. The `/bulk` page lists them |
| `name` | no | Whose file it is (first name only) |
| other columns | no | Any spec form option, such as `size_limit_kb` for document PDFs |

A row with a missing file, an unknown spec or an unreadable file is listed with its row number and the reason. The other rows make one order with one payment. If no row is good, no order is made.

## Tests

```bash
cd backend && uv run pytest -q                 # unit, integration (real Postgres), golden files, agent set, V2
cd frontend && npm test                        # unit (needs Node 22 or newer: jsdom doesn't run on Node 20)
cd frontend && npm run e2e                     # Playwright, phone and desktop sizes; needs the API and ops users above
                                               # (start that API with ORDERS_PER_MINUTE=200, or the order limit fails tests)
```

To run the end-to-end tests next to a Vite server that's already on port 5173, start a second one and point Playwright at it:

```bash
API_URL=http://127.0.0.1:8100 npx vite --port 5174 --strictPort --bypass-lock
E2E_PORT=5174 npm run e2e
```

## Command line

Run each from `backend/` as `uv run python -m app.cli <command>`.

| Command | What it does |
|---|---|
| `migrate` / `seed` | Create or update the tables. Add the seed specs, plus ops users named in `SEED_DEMO_PASSWORD` or `SEED_ADMIN_EMAIL` and `SEED_ADMIN_PASSWORD` (safe to repeat) |
| `create-user EMAIL ROLE` | Make an ops user (`operator`, `admin` or `demo`) |
| `dev` | The API, the 3 workers and the scheduler in one process, on 127.0.0.1 (laptop) |
| `serve-all` | Runs `migrate` and `seed`, then the same single process on `0.0.0.0:$PORT`, trusting proxy headers (Render free plan) |
| `worker instant\|media\|agent`, `scheduler` | The separate processes used in Docker. `instant`: one customer's upload. `media`: bulk rows, staff re-runs, delivery |
| `bench [--quick]` | Time each step of a file check on camera-sized photos (12 MP JPEG and HEIC, 48 MP JPEG) |
| `calibrate [--apply]` | Choose the auto-approve limit on the labelled set ([docs/auto-approve.md](docs/auto-approve.md)) |
| `report` | Send the daily SLA report now, and print its CSV |
| `backup-mark` | Record a finished backup (called by `infra/backup.sh`) |

## Deploy

There are two ways to deploy, depending on what you need.

| | Free demo: Vercel + Render | Real use: one server |
|---|---|---|
| Files | [`frontend/vercel.json`](frontend/vercel.json), [`render.yaml`](render.yaml) | [`infra/docker-compose.yml`](infra/docker-compose.yml), [`infra/Caddyfile`](infra/Caddyfile) |
| Cost | ₹0 | ₹0 on Oracle Always Free, or any VPS |
| Processes | API, workers and scheduler in **one** process | 2 API copies, 3 worker kinds, scheduler, Caddy |
| Files kept | Until the next restart | On a volume or in MinIO/S3, with backups |
| Cold start | About a minute after 15 idle minutes | None |

### Free demo: Vercel (frontend) + Render (backend)

Vercel serves the static React site and proxies every `/api/*` request to Render. To the browser it's one site, so cookies and the CSRF check work with no CORS setup.

```text
browser ──> filecheck-india.vercel.app ──/api/*──> filecheck-api-sztc.onrender.com ──> Render Postgres (free)
```

**Backend on Render.** [`render.yaml`](render.yaml) is a Blueprint for one free Docker web service plus a free Postgres. On each start `serve-all` runs `migrate` and `seed`, then the API, workers and scheduler.

```bash
render login
render ea blueprints create --repo https://github.com/<you>/filecheck --branch main   # plans the first sync
render ea blueprints approve <blueprint-id>   # asks for PII_KEY, PUBLIC_URL and the admin login
```

Make the `PII_KEY` with `python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"` and keep it safe. Without it, the encrypted fields can't be read. Render generates the other secrets itself.

**Frontend on Vercel.** Import the repo, set **Root Directory** to `frontend`, and deploy. With the CLI, run `vercel link` and then `vercel deploy --prod` from the repo root (not from `frontend/`, because the project's root directory already points there). Every push to `main` then deploys by itself. `vercel.json` sets the build and the `/api` proxy. If your Render service has a different address, change the `destination` in [`frontend/vercel.json`](frontend/vercel.json). Then set the Render `PUBLIC_URL` to your Vercel address.

Free-plan limits: the service sleeps after 15 minutes idle (there is no keep-alive ping: one service kept awake all month uses about 744 of the workspace's 750 free hours, which every free service shares), has 512 MB of memory, loses files on restart, and the free Postgres expires after 30 days. To fit the memory, the frontend shrinks photos before upload, and `render.yaml` sets `OCR_DET_SIDE` and the `MALLOC_*` values for ID card reading, `DECODE_MAX_SIDE` to shrink big images on the server too (a 24 MP phone photo alone used to run it out of memory) and `UPLOAD_CONCURRENCY=2`. One file is checked at a time. Large files still come close to the limit.

### Real use: one server with Docker Compose

```bash
cp backend/.env.example infra/.env    # fill in every secret: with ENV=prod the app refuses dev defaults or a live Razorpay key
docker compose -f infra/docker-compose.yml up -d --build
```

This runs Postgres, a one-off migrate step, 2 copies of the API, the instant, media and agent workers, the scheduler, and Caddy for HTTPS. For more instant workers, use `--scale worker-instant=N`. Files stay on a shared volume. To keep them in MinIO instead, set `STORAGE_BACKEND=s3` and the `S3_*` values, then add `--profile s3`. Backups use `infra/backup.sh` and `infra/restore.sh`. The load test is [`risk-tests/load_upload.py`](risk-tests/README.md).

## Project layout

```text
backend/
  app/          api, orders (service, states, auto-approve, calibrate), media (photo, document, card, artwork,
                statement, OCR, signature), specs, payments, whatsapp, agent, mcp, ops (auth, analytics), jobs, core
  migrations/   Alembic
  tests/        pytest: unit, integration, golden files, agent, speed
frontend/
  src/          checkout (incl. bulk), order, ops (queue, analytics, auto-approve), shared
  e2e/          Playwright
  vercel.json   Vercel build and /api proxy
infra/          docker-compose.yml (2 API copies, optional MinIO), Caddyfile, backup and restore scripts
risk-tests/     account checks, server checks, the upload load test
docs/           auto-approve, design notes, speed plan and results, ui-screens/
render.yaml     Render Blueprint for the free demo backend
PLAN.md         the full plan: decisions, risks, specs, architecture, states, security, schedule
```

## Further reading

- [PLAN.md](PLAN.md): the plan, decisions and risks
- [docs/auto-approve.md](docs/auto-approve.md): how auto-approve decides, and how far to trust it
- [docs/design.md](docs/design.md): design changes beyond the plan
- [docs/plan-ui-speed.md](docs/plan-ui-speed.md): the upload flow, big-photo speed and scale, with measured results
