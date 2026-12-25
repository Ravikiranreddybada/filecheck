# Plan: a competitor-grade upload flow, fast big-photo handling, and room to scale

Date: 2026-12-24. Status: **built** (phases 1–6), with a few items left; see [§6](#6-status-and-measured-results) for what was built, what changed from this plan, and the measured results.

Inputs:
- What PhotoAiD does, measured: [research/photoaid/README.md](research/photoaid/README.md)
- The current system: [../PLAN.md](../PLAN.md) (sections 5 and 8), [design.md](design.md)

## 1. Where we start

### 1.1 What already works

- HEIC, JPEG, PNG and WebP upload. The real type is read from the bytes (`backend/app/media/files.py`).
- Limits: 15 MB and 50 megapixels. EXIF rotation and sRGB conversion are done.
- Exact-KB JPEG output: the highest quality that fits the range (`backend/app/media/jpeg.py`).
- A job queue on Postgres (`FOR UPDATE SKIP LOCKED`), with media workers separate from the API (`infra/docker-compose.yml`).
- Storage behind a small `Storage` interface (`backend/app/core/storage.py`). Only local disk exists today.
- The order page asks the server for changes every 2 s (`frontend/src/order/OrderPage.tsx`).

### 1.2 Measured today (this laptop, one process, `in_passport_photo`)

| Input | File | Decode | Whole pipeline |
|---|---|---|---|
| 12 MP JPEG | 2.0 MB | 0.15 s | 0.88 s |
| 12 MP HEIC (iPhone class) | 10.1 MB | 1.3 s | 1.7–2.0 s |
| 48 MP JPEG | 5.5 MB | 0.38 s | 1.0 s |
| 48 MP HEIC | 29.7 MB | (4.0 s) | Refused: over 15 MB |

The test files have added sensor-like noise, so they are larger than most real phone files.

**What this means:**
- The server is already about as fast as PhotoAiD's (under 4 s).
- The slow part for a real customer is **sending 10 MB over a phone connection**: about 8 s on good 4G, and much longer on a weak signal.
- So the biggest win is to **shrink the photo in the browser before upload**. The next biggest is to tell the browser the moment the result is ready.

### 1.3 Targets (they become tests in phase 6)

| Measure | Target |
|---|---|
| File chosen → result shown, 12 MP HEIC from an iPhone, "Fast 4G" | p95 ≤ 6 s |
| Same, a 10 MB file on "Slow 4G" | p95 ≤ 12 s, with a working progress bar |
| Server: upload received → checks saved | p95 ≤ 2.5 s |
| 50 uploads at once (10 MB each) on the one server | No errors. The API stays under 500 MB of memory. |
| A bulk order of 50 files | Does not delay a single web customer by more than 1 s |

## 2. The design

```text
Phone / browser
  │ 1. shrink on the main thread (canvas)   ── HEIC that the browser can't decode: send the original
  │ 2. upload with progress, retry, idempotency key
  ▼
Caddy (HTTPS, static site; CDN later)
  ▼
API (FastAPI, stateless, N copies)
  │ stream the body to a temp file, never whole into memory
  │ save the original to storage, insert the item and an "instant" job in one transaction
  │ SSE stream /api/orders/{id}/events  ◄── Postgres LISTEN/NOTIFY
  ▼
Postgres: orders, items, checks, jobs (queues: instant, media, agent)
  ▼
Workers
  instant  (1 process per core, highest priority): single customer files
  media    (bulk, documents, OCR, re-runs)
  agent    (WhatsApp)
  │ fast decode (JPEG draft / one HEIC decode) → working copy ≤ 1600 px for the checks
  │ crop box from the working copy → crop the FULL image → resize once → exact-KB JPEG
  │ write each step as an event → NOTIFY → the browser's stepper moves
  ▼
Storage: local disk now → S3-compatible (MinIO local, R2 or S3 live) behind the same interface
```

Why each choice:

| Choice | Why | Rejected |
|---|---|---|
| Shrink in the browser | It cuts upload size 5–10× and removes GPS EXIF before the file leaves the phone | Upload the original always: slow on Indian mobile networks |
| Keep server HEIC decoding | Chrome and Android can't decode HEIC in a canvas. Server decoding is already built and takes about 1.3 s. | A WASM HEIC decoder in the browser: about 1 MB+ to download, and slow on low-end phones |
| Keep `image/heic` in `accept` on photo specs (changed while building) | Safari decodes HEIC in a canvas, so the browser shrink works there; leaving it out hides HEIC photos in some Android pickers. | Leaving it out, as PhotoAiD does |
| A separate `instant` queue | A 50-file bulk order must not hold up one customer | Priorities in one queue: harder to reason about |
| SSE + LISTEN/NOTIFY | The result shows the moment it's ready, with no extra service. Polling stays as the fallback. | WebSockets: two-way traffic isn't needed. Redis pub/sub: one more service. |
| Rulers drawn by the browser from numbers | Sharp on every screen. We don't have to make a second image. | A server-made "image with lines", as PhotoAiD does |
| Pillow now, pyvips later | Pillow is fast enough (§1.2) | pyvips now: a new native dependency for no measured gain |
| Postgres queue now | Handles hundreds of jobs a second. Its queue wait is measured. | Redis or RabbitMQ now (see the scale trigger in §3, phase 4) |

**One rule must not change:** specs that allow **no change** (the UK check only) send the original file unchanged. The browser shrink is skipped for those specs. The only exception is HEIC to JPEG, which the spec allows.

## 3. Phases

Each phase can ship by itself, and each one ends with tests and doc updates.

### Phase 1: measure first (½ day)

- Add step timings to the job and the logs: received, queued, picked, decoded, checked, output, preview.
  Put them in `order_events`, so analytics can read them.
- Add a `bench` command (`python -m app.cli bench`) that runs §1.2. Its numbers go in this file.
- **Done when:** one upload shows its time per step in the logs and in Ops → Analytics → time per step.

### Phase 2: shrink in the browser and upload with progress (1–2 days)

New files:
- `frontend/src/shared/shrink.ts`, and a worker `frontend/src/shared/shrink.worker.ts`

What they do:
- `createImageBitmap(file, {imageOrientation: "from-image"})`, then an `OffscreenCanvas` (or a plain canvas where that is missing).
- Make the long side at most `max(2400, 3 × spec output long side)` px, then save as JPEG at quality 0.92.
- Shrink only when it makes the file smaller. Otherwise send the original.
- If the decode fails (HEIC on Chrome or Android), send the original.
- Never shrink when the spec's `allowed` list is empty (check-only specs).
- Upload through XHR (`frontend/src/shared/api.ts`), with a progress bar, Cancel, and 2 retries with growing waits.
- Send an `Idempotency-Key` with each upload. The server stores it on the item, so a retry never processes twice.
- `Dropzone` gets two buttons on desktop, **Upload photo** and **Take photo**. Take photo uses `capture="user"` and works on phones. On a phone the box becomes one big button.
- `accept` for photo specs: `image/jpeg,image/png,image/webp`. For document specs, add `application/pdf`.
- **Done when:**
  - A vitest test shows a 4032×3024 JPEG comes out at 2400 px or less and under 1.5 MB.
  - A Playwright test uploads `photo_good.heic` and a 10 MB JPEG and sees the progress bar move.
  - The UK spec still receives the original bytes.

### Phase 3: server fast path and live updates (2 days)

- **Stream uploads.** Spool the body to a temp file, with a byte counter. Refuse at once when `Content-Length` is over the limit. Stop reading `await file.read()` into memory.
- **Faster decode.**
  - JPEG: use `Image.draft("RGB", target)` before loading. It decodes at 1/2–1/8 scale for the checks.
  - HEIC: decode once.
  - Run face detection and the background check on a working copy of 1600 px or less, then scale the box back up.
    Today both run on the full-size pixel array (`np.array(img)` in `backend/app/media/photo.py`), which is the
    main cost after decoding.
  - Keep the current order for the output: crop the full-size image to the box, then resize once.
- **Thread limits per worker process:** `cv2.setNumThreads(1)`, and ONNX intra-op 1. Run one process per core, so cores aren't shared badly.
- **`instant` queue:**
  - New worker service `worker-instant` in `infra/docker-compose.yml`.
  - Single web and WhatsApp files go to it. Bulk orders and re-runs stay on `media`.
  - Set the memory per process from the measured peak: 48 MP is about 150 MB as RGB.
- **Live updates:**
  - `GET /api/orders/{id}/events` (SSE, order token required).
  - Workers `NOTIFY order_<id>` after each step.
  - The order page uses `EventSource` and falls back to the 2 s poll.
  - Caddy needs `flush_interval -1` on that path.
- **Overlay data:** the result returns `overlay: {out_w, out_h, head_top_pct, head_height_pct, crop_box}`, so the browser can draw the rulers.
- **Done when:**
  - The server p95 for a 12 MP HEIC is 2.5 s or less.
  - A bulk order of 50 files running at the same time doesn't slow a single upload by more than 1 s.
  - The stepper moves on events, with no polling in the network log.

### Phase 4: room to scale (1–2 days, mostly config)

- **S3-compatible storage:**
  - `S3Storage` behind the same `Storage` interface. MinIO in compose for the laptop.
  - Presigned PUT for uploads over 5 MB, so the API doesn't carry the bytes. The API checks the object's size and type after the upload.
  - Delivery links stay signed and short-lived. User files never go to a public CDN.
- **More copies of the API:** run `api` in 2 copies behind Caddy. Its rate limits must move from memory to Postgres, so they are shared. Workers scale with `docker compose up --scale worker-instant=N`.
- **Capacity (from §1.2):**
  - About 2 s of CPU per photo, so one core handles about 30 photos a minute.
  - One 8-core server handles about 240 a minute (about 14,000 an hour).
  - That is well above an exam-deadline peak for a new product.
- **Triggers for the next step (the V3 list):**

  | Trigger | Next step |
  |---|---|
  | Instant queue wait p95 over 2 s | More workers, then a second server |
  | Over 50 jobs a second | Move the queue to Redis Streams |
  | Memory over 70% on 48 MP files | pyvips |

- **Load test:** `risk-tests/load_upload.py` (locust or k6) sends 50 users uploading 10 MB HEIC files and checks the §1.3 targets.
- **Done when:** the load test passes on the laptop, and the same compose file runs with MinIO.

### Phase 5: the UI (3–4 days)

We copy the patterns, never the brand. We keep our own colours, font and wording (`frontend/src/index.css`).

| Screen | What to build | Pattern taken from |
|---|---|---|
| Spec page | H1, a promise line, a dashed drop box with Upload and Take photo, a requirements table (px, KB, background, head height, official link), how it works in 3 steps, FAQ accordion. On the phone: one big button and a sticky bottom CTA after scrolling. | PhotoAiD document page |
| Upload state | A progress bar with %, KB sent and Cancel | (ours) |
| Processing | A full-screen panel. Left: a stepper of the **real** steps (checking, cropping to W×H, head size, background, compressing to N KB, final checks). Right: the photo with a CSS scan band. Each step shows for at least 600 ms so it can be read; the total is usually 3–5 s. No fake 30 s wait. `aria-live` for screen readers. | PhotoAiD "Preparing your photo" |
| Result | A check list with Passed / Fixed / Fix-this pills (the fix message comes from `CheckResult.message`). The preview has SVG rulers (width, height, head %) and a KB badge. Buttons: Continue to payment (primary) and Retake (outlined). On the phone the photo is on top, with a sticky CTA. | PhotoAiD "Initial check passed" |
| URL state | `?item=<id>` right after upload, so a refresh or a shared link reopens the same file | PhotoAiD `?photoId=` |
| Checkout | Step 1/2 with a progress bar, option cards (digital file now; prints are V3), and an order summary (desktop: a sticky right panel; phone: a top banner). Then Razorpay test mode. | PhotoAiD checkout |
| Home | A hero with a document chooser, how it works, specs by group (passport and visa, exams, documents), FAQ | PhotoAiD home (layout only) |

- **Design tokens:** pill buttons about 56 px tall, cards with 16 px radius, a short accent line under headings, a pale green "passed" pill, a pale red "fix this" pill, alternating paper and white sections. All motion stops under `prefers-reduced-motion` (already in `index.css`).
- **Done when:**
  - The Playwright e2e covers phone and desktop: upload → stepper → result with rulers → pay → download.
  - Screenshots of each screen are saved for review.
  - Lighthouse mobile scores 90 or more for performance and accessibility on the spec page.

### Phase 6: tests, docs, cleanup (1 day)

- Tests:
  - Unit: shrink sizes, idempotency, SSE auth (wrong token → 403), the overlay numbers
  - Integration: streamed upload over the limit is refused without reading it all
  - Perf: `bench` must stay inside the §1.3 server budget in CI (with a loose margin)
- Docs:
  - README: new services, MinIO, and how to run the bench and the load test
  - `design.md`: the instant queue, SSE, idempotency, the browser shrink rule
  - PLAN.md §5: the new diagram
  - This file: phase status and measured results

## 4. How their API maps to ours

| PhotoAiD | FileCheck now | Change |
|---|---|---|
| `GET /api/document-data` | `GET /api/specs` (the whole list) | None needed. We already show the price and pixel size before upload. |
| `POST /api/upload` → `photoKey` | `POST /api/orders/{id}/items/{item}/file` | Streaming, `Idempotency-Key`, `?item=` in the URL |
| `GET /api/status` + `GET /api/result` (polled) | `GET /api/orders/{id}` (polled every 2 s) | Add `GET /api/orders/{id}/events` (SSE); keep the poll as the fallback |
| `result[]` `{test, label, isValid, canBeFixed, isMandatory}` | `checks` `{rule, passed, measured, message}` | Add `fixed: bool`, so "we fixed it" differs from "it was already right" |
| `preview-image-with-lines` | Watermarked preview | Add `overlay` numbers; the browser draws the rulers |
| `payment-token` + Braintree | Razorpay order + signed webhook | No change |

## 5. Open questions for the owner

1. Printed photos by post (PhotoAiD sells them for ₹579). Keep them out until V3? *Suggested: yes.*
2. Should the processing screen ever wait longer than the real work, as PhotoAiD does for trust? *Suggested: no. Show the real steps with a short minimum per step.*
3. Is MinIO in the laptop compose file acceptable (one more container), or should S3 stay optional behind a setting? *Suggested: optional, with local disk as the default.*

## 6. Status and measured results

Built on 2026-12-24. All on this laptop (32 cores), against the dev Postgres.

### What was built

| Phase | Built | Where |
|---|---|---|
| 1. Measure | Step timings per check, saved on the item and shown in Ops → Analytics; `bench` command | `app/media/timing.py`, `order_items.timings`, `app/media/bench.py` |
| 2. Browser shrink, upload | Shrink, XHR upload with progress, Cancel, 2 retries, `Idempotency-Key`; Upload and Take photo buttons | `frontend/src/shared/shrink.ts`, `api.ts`, `checkout/Dropzone.tsx` |
| 3. Fast path, live updates | `instant` queue; SSE over LISTEN/NOTIFY with polling as the fallback; background check on a copy of 800 px or less; ruler numbers; early refusal of bodies over 16 MB | `app/core/events.py`, `app/api/body_limit.py`, `order_items.overlay` |
| 4. Scale | 2 API copies behind Caddy; limits and login lockout in Postgres; S3-type storage (MinIO profile); load test | `app/core/ratelimit.py`, `app/core/storage.py`, `infra/`, `risk-tests/load_upload.py` |
| 5. UI | Home hero with one main action and a "Choose a document" dialog (spec card, before/after with rulers from `/api/specs` `ratio`; 2026-12-25); spec page (promise line, 3 steps, FAQ, sticky phone button); checking screen with the real steps and a scan band; result with rulers, check pills and Retake; `?item=` after upload; 2-step pay page; FAQ on home | `frontend/src/order/CheckView.tsx`, `checkout/Explain.tsx`, `checkout/ChooseDocument.tsx`, `order/PayPage.tsx` |
| 6. Tests, docs | Tests below; README, design.md, PLAN.md §5, risk-tests README, this section | |

### Changed from the plan while building

- **No Web Worker.** The shrink is one decode and one encode; it runs on the main thread, with OffscreenCanvas where there is one.
- **Long side 3,200 px**, not `max(2400, 3 × output)`: well above every photo spec's output size, with room for the crop. The e2e test checks that a 12 MP JPEG goes up at under 70% of its size. Files under 1.5 MB are sent as they are.
- **HEIC stays in `accept`** (see the table in §2).
- **No JPEG draft decode.** Measured: decode is 0.15 s of a 0.36 s check on a 12 MP JPEG, and the face check needs the full image anyway. The big win was the background check on a small copy (below).
- **The upload body is still read into memory, but bounded:** at most `UPLOAD_CONCURRENCY` (8) uploads per API process at once, after the early 16 MB refusal. That met the memory target without streaming straight to storage.
- **Two bugs the load test found, both fixed:**
  - The upload and bulk routes were `async def` with synchronous storage and checks inside, which blocked the event loop.
  - A thread-pool deadlock with more requests than threads: FastAPI checked `-> dict` responses in its thread pool before the request's session gave back its connection. 31 of 50 orders at once failed after 30 s; fixed by `app/api/routing.py`. Now 50, 200 and 400 orders at once all succeed (400 in 5 s).

### Measured

Server pipeline (`bench`, `in_passport_photo`), before → after the small background copy:

| Photo | Before | After |
|---|---|---|
| 12 MP JPEG | 697 ms | 358 ms |
| 12 MP HEIC | 1,508 ms | 1,486 ms (HEIC decode is 1,339 ms of it) |
| 48 MP JPEG | 1,762 ms | 762 ms |

Worker memory: a 48 MP JPEG adds 459 MB, with a 630 MB peak, so `worker-instant` has a 1 GB limit.

Load test (`risk-tests/load_upload.py`): 50 customers at once, each with an 11.4 MB HEIC, one API process:

| Run | Errors | API memory peak | Upload p95 | Upload → result p95 | Throughput |
|---|---|---|---|---|---|
| Before the fixes, 2 workers | 40 of 50 | 220 MB | — | — | — |
| Fixed, no upload cap, 2 workers | 0 | 621 MB (over 500) | 2.4 s | 49 s | 57 a minute |
| Fixed, cap of 8, 8 workers | 0 | 287 MB | 2.7 s | 17.6 s | 151 a minute |

The upload → result time includes the queue wait; with 50 photos at the same moment it depends on the number of workers. One photo alone takes the `bench` time plus the queue wait.

Tests: backend 164 passed (`pytest`), frontend unit 15 passed (`vitest`, Node 24), Playwright 18 passed (phone and desktop: shrink sizes measured in the page, HEIC sent as is, UK original bytes, checking screen → rulers → Retake, 2-step pay). The MinIO store was checked against a real MinIO container: put, get, delete, and an anonymous read refused (403). Screenshots of each screen: `docs/ui-screens/`.

### Not done yet

- A presigned upload straight to the store for files over 5 MB. With the browser shrink, few photos are still that big, and it needs CORS on the bucket.
- A "Fixed" pill (we fixed it) next to Passed and Fix this: it needs a `fixed` flag on each check from the pipeline.
- Checkout option cards and the sticky summary panel on desktop: there is one product (the digital file) until prints in V3.
- Not measured yet: the §1.3 times in a throttled browser ("Fast 4G", "Slow 4G"), and the Lighthouse score on the spec page.
