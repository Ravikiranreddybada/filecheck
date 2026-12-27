# Design notes: changes beyond PLAN.md

Each entry says what we built that the plan does not spell out, and why.

## State moves added to the plan's diagram (section 6.1)

The code is in [`backend/app/orders/states.py`](../backend/app/orders/states.py).

| Move | Why |
|---|---|
| order `awaiting_payment` → `open` | The customer replaced or removed a file before paying. The pay button closes again. |
| item `ready` → `needs_customer` | A late payment arrived after the unpaid files were deleted. The customer uploads again with no second payment. |
| item `checking` → `in_review` | A file replaced after payment goes back to review. There is no second payment. |
| item `in_review` → `checking` | Staff press "redo". The pipeline runs again and the item returns to review. |
| item `approved` → `refunded` | An admin refunds an item that was approved but not yet delivered. |

## V2

### Auto-approve

- The score reads only check rows the pipeline saved. The AI never decides.
- There are two measurement-only checks, `grain` and the background `level`. They feed the score and never reject a file. See [auto-approve.md](auto-approve.md), section 4.
- The mode and limit live in `settings_kv`, so the admin switch takes effect at once with no restart. The config value is only the starting default.
- Each mode change is saved as an alert of type `auto_mode`, already solved and marked sent. That gives a record of who changed it, without a Telegram message.
- The 10% audit is chosen by a hash of the item id. The same item always gets the same answer, so the sample can't be gamed by retrying.

### Analytics and the SLA report

- Read-only. Every number comes from rows already kept: the add-only `order_events` history, `checks`, `decisions` and `alerts`. There are no new tables.
- Time per step is the time between an item's events, summed over every visit to a step (redo counts again).
- Late items come from `sla_late` alerts, keyed `sla_late:{item_id}:{step}`.
- The CSV and the daily report never include labels, phone numbers or document values.
- The demo role's analytics count sample orders only. This uses the same rule as the queue.

### Bulk order

- The endpoint is `POST /api/bulk`, as multipart `csv` + `files[]` + `consent`.
- Each row runs in its own database savepoint. A bad row rolls back only itself, and its reason is listed with the spreadsheet row number (the header is row 1).
- If no row is good, the request fails with 422 and the whole transaction rolls back, so no empty order is left.
- Limits: 50 rows and 50 files, a 256 KB CSV, and 3 bulk requests a minute per IP, on top of the normal per-file limits.

### ZIP result

- It needs a new nullable column, `files.order_id` (migration `7b1e2c9d4a10`). A ZIP belongs to the order, not to one item.
- The ZIP is made once, when the order becomes `complete` and at least two files were delivered.
  - Its link ends when the earliest file inside it ends, so it never outlives its contents.
  - It is deleted with them, and by "Delete my files now".
- File names are `NN_Person_spec.ext`. The number follows the order page, so two files for the same person and spec still differ.
- Web customers download it from the order page with their order token. WhatsApp customers get the private `/api/d/{token}` link.
- Part failure needed no new code: each item has its own state. A file sent back after payment waits for a new upload while the others are delivered, and the ZIP waits until every file is done.

## Speed and scale ([plan-ui-speed.md](plan-ui-speed.md))

### Measuring

- `app/media/timing.py` times each step of a file check (`read`, `decode`, `face`, `background`, `resize`, `encode`, `preview`, `measure`, or `document` / `signature`). It costs nothing outside a `timing.run()` block.
- Each item keeps its last check's times in `order_items.timings` (JSON, migration `9d2f4a7c1e33`), with `queue_wait` (job `run_at` to lock). Analytics shows the median and p90 of each step.
- `python -m app.cli bench` times the pipeline on camera-sized photos.

### The browser makes big photos smaller first

- Long side at most 3,200 px, JPEG quality 0.92, and only if the result is smaller.
- Skipped for check-only specs (the UK rule bans changes), PDFs, and files under 1.5 MB.
- A photo the browser can't decode (HEIC on Chrome) goes up as it is; the server decodes it. HEIC stays in the file picker's `accept`, so iPhone and Android pickers still show those photos.
- It runs on the main thread, not a Web Worker: one decode and one encode, and OffscreenCanvas where there is one.

### Upload

- One `Idempotency-Key` per file, kept on retry (2 retries, after 1 s and 3 s). The same key with the same bytes returns the first upload (`order_items.upload_key`); new bytes are a new upload.
- A body over 16 MB (the 15 MB file limit plus the form wrapping, the same cap as Caddy) is refused before it is read, by `Content-Length` or while a chunked body streams (`app/api/body_limit.py`).
- At most `UPLOAD_CONCURRENCY` (8) uploads are stored and checked at once in one API process. The rest wait for a turn, so 50 phones at once never hold 50 big files in memory.
- One file is checked at a time in one process, also where one process runs several workers. A small server can set `DECODE_MAX_SIDE` (px; the demo uses 3200, the browser's own limit) to shrink bigger images while decoding them. Card art and check-only specs keep their size.
- The upload and bulk routes are plain `def` routes, run in the thread pool: storing and checking a 10 MB file inside an `async def` held up every other request.

### Queues

- A web customer's upload goes to the `instant` queue, with its own worker. Bulk rows go to `media`, with staff re-runs and delivery, so a 50-file bulk order never holds up one customer.

### Live updates

- `GET /api/orders/{id}/events?t=<token>` is a Server-Sent Events stream: `ready` on connect, `order` when anything in the order changed, and `step` with the check step while a file is checked. It carries ids and step names only; the page fetches the order itself.
- Every state move sends `pg_notify` inside the same transaction, so the event goes out only when that transaction commits. Each API process has one `LISTEN` connection and fans out to its streams, so it works with any number of API copies.
- A stream ends after `SSE_MAX_SECONDS` (300) and the browser reconnects. Caddy neither compresses nor buffers it.
- The page still polls as a fallback: every 2 s while work is moving and the stream is down, every 15 s while it is up.
- The checking screen shows the real steps, each held for at least 600 ms so it can be read. It never waits longer than the work.

### Rulers on the preview

- `order_items.overlay` (migration `b3e8a1d5c702`) keeps the output size and the head's top and bottom as % of the photo height, from the final crop. The browser draws the rulers; the preview image itself is unchanged.

### More than one API copy

- Request limits and the staff login lockout are counted in Postgres (`rate_hits`, migration `c71f0e2b9a44`), one row per key and fixed window, on a small pool of their own. A fixed window can let up to twice the limit through across a window edge; that is fine for abuse limits. The scheduler drops ended windows every 5 minutes.
- Files can live in an S3-type store (`STORAGE_BACKEND=s3`, MinIO in compose under `--profile s3`). The bucket is private; the API reads files and serves them itself. With S3 the disk alert does not apply.
- API routes use `app/api/routing.py`'s `Router`, which sets no response model from `-> dict`. With one, FastAPI checked each response in its thread pool before the request's session gave back its connection. In a burst of more requests than threads, that deadlocked until the 30 s pool timeout (50 orders at once: 31 failed). Now 400 at once all pass.
- Not done: a presigned upload straight to the store for files over 5 MB. With the browser shrink, few photos are still that big, and it needs CORS on the bucket.
