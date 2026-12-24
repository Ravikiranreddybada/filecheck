# FileCheck

A customer in India uploads a photo or document on the web or WhatsApp, pays, and gets back a file that meets a strict official spec. Examples: an India passport photo, a UPSC signature, a certificate PDF under 200 KB.

This is a demo and portfolio project. Payments are in **test mode** and no real money moves. Don't upload real personal documents.

- The plan, decisions and risks: [PLAN.md](PLAN.md)
- How auto-approve decides, and how far to trust it: [docs/auto-approve.md](docs/auto-approve.md)
- Design changes beyond the plan: [docs/design.md](docs/design.md)
- Upload flow, big-photo speed and scale (built, with measured results): [docs/plan-ui-speed.md](docs/plan-ui-speed.md)
- PhotoAiD flow and APIs, as measured: [docs/research/photoaid/README.md](docs/research/photoaid/README.md)

## What works

**V1**
- Spec list, and an upload with an instant check that says exactly what to fix.
- A watermarked preview, field confirmation for documents, and a test payment.
- A full WhatsApp order with an AI agent working through MCP tools.
- The staff review queue, a private download link for 7 days, automatic file deletion, and SLA alerts to Telegram.

**V2**

| Feature | Where |
|---|---|
| Auto-approve: hard checks first, then a score and a limit | Ops → Auto-approve |
| Shadow mode: record what the system would do; staff still decide | Ops → Auto-approve, compared in Ops → Analytics |
| Random 10% audit of auto-approved files | Ops → Auto-approve → Open audits |
| Analytics: orders per day, channel split, time per step, share with no human work, why files failed, late items | Ops → Analytics |
| SLA report: a daily summary to Telegram, and a per-item CSV | Ops → Analytics → Download SLA CSV, or `python -m app.cli report` |
| Family order: many people and files, one payment | Order page → "Add another person or file" |
| Bulk order: one CSV and many files. Bad rows are listed; good rows go on | `/bulk` (linked from the home page) |
| Part failure: one bad file does not stop the others; the customer replaces only that file | Order page |
| ZIP result: one private link to a ZIP with clear file names (`01_Asha_in_passport_photo.jpg`) | Order page, once every file is delivered |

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

Open these pages:

| Page | Address |
|---|---|
| Shop | http://127.0.0.1:5173 |
| Bulk order | http://127.0.0.1:5173/bulk |
| Fake WhatsApp chat | http://127.0.0.1:5173/dev/chat |
| Ops dashboard | http://127.0.0.1:5173/ops |
| API docs | http://127.0.0.1:8100/api/docs |

**Demo login:** `demo@example.com` / `demo-pass-123`. The demo role sees and acts on sample orders only.

Run only one `app.cli dev` against a database. Each one runs its own workers on the shared job queue. An old process still running older code will pick up jobs too.

### Bulk order CSV

There is one row per file. The header row is required, and the column names are not case-sensitive. A bulk order takes up to 50 rows.

```csv
file,spec,name,size_limit_kb
asha_photo.jpg,in_passport_photo,Asha,
asha_sign.jpg,in_passport_signature,Asha,
ravi_marksheet.pdf,id_certificate_pdf,Ravi,200
```

| Column | Required | Meaning |
|---|---|---|
| `file` | yes | The file's name, as uploaded with the CSV |
| `spec` | yes | A spec code; the `/bulk` page lists them |
| `name` | no | Whose file it is (first name only) |
| other columns | no | Any spec form option, such as `size_limit_kb` for document PDFs |

A row with a missing file, an unknown spec or an unreadable file is listed with its row number and the reason. The other rows make one order with one payment. If no row is good, no order is made.

## Tests

```bash
cd backend && uv run pytest -q                 # unit, integration (real Postgres), golden files, agent set, V2
cd frontend && npm test                        # unit (needs Node 22 or newer: jsdom does not run on Node 20)
cd frontend && npm run e2e                     # Playwright, phone and desktop sizes; needs the API and ops users above
```

To run the end-to-end tests next to a Vite server that is already on port 5173, start a second one and point Playwright at it:

```bash
API_URL=http://127.0.0.1:8100 npx vite --port 5174 --strictPort --bypass-lock
E2E_PORT=5174 npm run e2e
```

## Command line

Run each from `backend/` as `uv run python -m app.cli <command>`.

| Command | What it does |
|---|---|
| `migrate` / `seed` | Create or update the tables; add the seed specs |
| `create-user EMAIL ROLE` | Make an ops user (`operator`, `admin` or `demo`) |
| `dev` | The API, the 3 workers and the scheduler in one process (laptop only) |
| `worker instant\|media\|agent`, `scheduler` | The separate processes used in Docker. `instant`: one customer's upload; `media`: bulk rows, staff re-runs, delivery |
| `bench [--quick]` | Time each step of a file check on camera-sized photos (12 MP JPEG and HEIC, 48 MP JPEG) |
| `calibrate [--apply]` | Choose the auto-approve limit on the labelled set ([docs/auto-approve.md](docs/auto-approve.md)) |
| `report` | Send the daily SLA report now, and print its CSV |
| `backup-mark` | Record a finished backup (called by `infra/backup.sh`) |

## Deploy

See `infra/`. It has `docker-compose.yml` (Postgres, migrate, 2 copies of the API, workers, scheduler, and Caddy for HTTPS), `backup.sh` and `restore.sh`. More instant workers: `--scale worker-instant=N`. Files stay on a shared volume by default; to keep them in MinIO instead, set `STORAGE_BACKEND=s3` and the `S3_*` values (see `backend/.env.example`) and add `--profile s3`. Load test: `risk-tests/load_upload.py` (see [risk-tests/README.md](risk-tests/README.md)). Copy `backend/.env.example` to `infra/.env` and fill in every secret. With `ENV=prod`, the app refuses to start on a dev default secret or a live Razorpay key.

## Layout

```text
backend/app/   api, orders (service, states, auto-approve, calibrate), media, specs, payments,
               whatsapp, agent, mcp, ops (auth, analytics), jobs, core
backend/tests/
frontend/src/  checkout (incl. bulk), order, ops (queue, analytics, auto-approve), shared
infra/         docker-compose.yml (2 API copies, optional MinIO), Caddyfile, backup and restore scripts
risk-tests/    account checks, server checks, the upload load test
docs/          auto-approve, design notes, frontend research, speed plan and results, ui-screens/ (our own screens),
               research/ (competitor captures; screenshots are not in Git)
```
