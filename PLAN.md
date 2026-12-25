# Photo and Document File Service: V1 to V3 Plan

Date: 2026-12-23. Status (2026-12-24): V1 and V2 are built and tested; V3 is still a plan. How to run it: [README.md](README.md). Auto-approve results: [docs/auto-approve.md](docs/auto-approve.md). Upload flow, big-photo speed and scale (built 2026-12-24, with results): [docs/plan-ui-speed.md](docs/plan-ui-speed.md).

**The product in one line:** a customer in India uploads a photo or document on the web or WhatsApp, pays, and gets back a file that meets a strict spec.

---

## 1. Decisions, assumptions, risks

### 1.1 Your decisions

| Topic | Decision |
|---|---|
| Purpose | Portfolio or job task. No real customers. |
| Cost | ₹0. Free tiers, test modes, and open source only. |
| Time | About 1 month |
| Build | V1 and V2 work for real. V3 is a written plan. |
| V2 | Auto-approve with AI score, analytics and SLA reports, bulk and family orders |
| Specs | Passport and visa photos, exam photo and signature, ID and certificate PDFs |
| Stack | FastAPI (Python) and React |
| Frontend design (2026-12-24) | Before building any screen, research the leading products in this space that have real customers. Map each one's screens, flows, form fields and the API calls its public web app makes, and model our UI on what works best. Reproduce the flows and patterns, never their brand, logo, copy or image assets. |
| AI | Open-source OCR first. Gemini free tier for weak results, on sample files only. |
| Bot | Full AI agent with MCP tools, on the real WhatsApp test number |
| Hosting | Oracle free server with Docker. Laptop is the backup. |

### 1.2 Assumptions I made

| Topic | Assumption |
|---|---|
| Mobile | A website that works well on phones. No app store app. |
| Payments | Razorpay test mode. No real money moves. |
| Customer login | None. The customer uses a private order link. |
| Ops login | Email and password, with three roles: `operator`, `admin`, and `demo` |
| Demo role | A reviewer can log in to the ops dashboard, but sees only sample orders. Its login is in the README. |
| Visitor uploads | Visitors can upload their own files. These files never go to Gemini, are hidden from the demo role, and are deleted automatically. |
| Database and queue | Postgres does both jobs |
| File life | Paid files are deleted 7 days after delivery. Unpaid files go when the order expires. |
| Alerts | Sent to a Telegram channel |
| Prices | Photo ₹49, exam set ₹29, document PDF ₹39. Placeholders for the demo. |

### 1.3 Rules that came out of the vendor checks

These rules change the design. Do not skip them.

| # | Fact | Rule in our design |
|---|---|---|
| R1 | Gemini free tier says: do not submit personal information. Google can use the data, and people can review it. ([terms](https://ai.google.dev/gemini-api/terms)) | Only files from our built-in sample gallery can go to Gemini. We never send it phone numbers, customer images, or OCR values. |
| R2 | GOV.UK says "Do not crop your photo" and it must be "unaltered by computer software". ([rules](https://www.gov.uk/photos-for-passports/rules-for-digital-photos)) | UK is check-only. We convert HEIC to JPEG, and change nothing else. |
| R3 | Indian missions disagree. The [Yerevan guide](https://eoiyerevan.gov.in/pdf/Guidelines%20for%20ICAO%20Compliant%20Photographs%20for%20Passport%20Applications.pdf) says "unaltered by computer software". The [Paris guide](https://www.eoiparis.gov.in/content/Practical_Guidelines_Uploading_Photo_Signature_29_April_26.pdf) tells people to replace the background. | We follow the strict rule: crop, resize, and compress only. We never change a face or background on a passport or visa photo. A bad background means "take a new photo". |
| R4 | WhatsApp lists JPEG, PNG, and WebP images up to 5 MB. HEIC is not on the list, and ZIP is not a listed document type. ([media](https://developers.facebook.com/documentation/business-messaging/whatsapp/business-phone-numbers/media)) | HEIC is a web feature. For an unsupported file, the bot gives a clear reply and a web upload link. |
| R5 | WhatsApp may compress an image. That can break an exact KB spec. | The final file always goes out as a private download link. A file in the chat is an extra. |
| R6 | A WhatsApp media URL ends after 5 minutes. ([media](https://developers.facebook.com/documentation/business-messaging/whatsapp/business-phone-numbers/media)) | A job downloads the file at once. |
| R7 | The setup guide shows a WhatsApp token that lasts 60 days. ([guide](https://developers.facebook.com/documentation/business-messaging/whatsapp/get-started.md)) | An alert fires 7 days before the token ends. |
| R8 | WhatsApp bans general-purpose AI chatbots. Bots that serve the business's own customers are reported as allowed. ([report](https://techcrunch.com/2025/10/18/whatssapp-changes-its-terms-to-bar-general-purpose-chatbots-from-its-platform)) | The agent talks only about file orders. |
| R9 | Razorpay can send an event twice or in the wrong order. ([best practices](https://razorpay.com/docs/webhooks/best-practices)) | Save each event ID once. Always check the current order state first. |
| R10 | UIDAI guidance says a stored Aadhaar copy must be masked. ([UIDAI](https://www.uidai.gov.in/images/DosandDon_ts_for_Offline_Verification_Seeking_entities.pdf)) | V1 and V2 detect Aadhaar on our server, reject it, and delete the file. Masking is in V3. |
| R11 | SSC reportedly takes the photo live in its own form. | SSC is signature only. |
| R12 | Oracle can take back a server if CPU, network, and memory all stay under 20% for 7 days. ([Oracle](https://docs.oracle.com/en-us/iaas/Content/FreeTier/freetier_topic-Always_Free_Resources.htm)) | Measure memory with the OCR model loaded. If all containers together stay above 2.4 GB of 12 GB, we are safe. OCR alone uses only about 250 MB, so this is **not** sure. Keep the laptop backup ready. |
| R13 | PCI DSS lets a business show or keep at most the first 6 and last 4 digits of a card number. ([PCI SSC](https://blog.pcisecuritystandards.org/8-digit-bins-and-pci-dss-what-you-need-to-know)) | A photo of a payment card: we refuse the back (CVV), mask the middle digits (or check the customer covered them), read the result again, and delete the original at once, pass or fail. Only the masked copy is kept, so staff cannot redo it. The card and KYC research notes are kept off the public repo. |

### 1.4 Open risks: test these on days 1 and 2

| Risk | Test | If it fails |
|---|---|---|
| Oracle has no free server at sign-up | Create the server | Use the laptop, and try again each day |
| OCR is slow on the ARM server | Run `risk-tests/local` on the server | Use smaller images. Tesseract only for clean scans. |
| WhatsApp messages do not reach our webhook while the Meta app is in test mode | Send a text and a photo from a listed phone | Fix the app settings first. All bot work depends on this. |
| WhatsApp changes the file we send | Send a JPEG as a document, download it, compare the hash | Send the link only (already the main path) |
| Razorpay test checkout does not work without KYC in India | Make one test payment | Use a fake payment provider behind the same interface |
| Gemini free limit is too low for the agent | Read the live limit in AI Studio, run 20 chats | Shorter prompts, or a different free model |

### 1.5 Test results (2026-12-23)

Run in ARM Linux on an Apple M2 laptop, limited to 2 cores. An Oracle core can be slower, so repeat there. All documents were computer-made, so real photos can score lower.

| Test | Result | State |
|---|---|---|
| RapidOCR, 15 pages, 45 fields | 45 of 45 correct, also on poor images. Median 1.0 to 1.7 seconds a page. 250 MB memory. | **Pass on laptop** |
| Tesseract, same pages | 30 of 45. It got 0 fields on the 5 poor pages. | Not a good backup for poor images |
| OCR thread count | With the default setting on 2 of 8 cores, 15 pages did not finish in 100 seconds. | **Build rule:** set threads to the number of cores |
| HEIC, 9 megapixels | Read in 0.5 seconds | **Pass on laptop** |
| Face check | Found the 1 face, and none in a blank image. Only 1 photo tested. | **Works**, accuracy not measured |
| KB limits | India photo 94.6 KB (limit 50 to 100). Signature 12.0 KB (limit 10 to 20). | **Pass** |
| WhatsApp and Razorpay webhook code | 10 of 10 checks pass with fake keys | Real accounts not tested |
| Gemini call format | The library sends the call and the service answers. It stopped at the fake key, so the rest is not proven. | Real key not tested |
| Oracle server, WhatsApp delivery, Razorpay payment, Gemini limits | | **Not tested.** Needs your accounts. Steps: `risk-tests/README.md` |

---

## 2. Your V1 scope, line by line

Every phrase in your scope maps to a feature and a test.

| Your scope | What we build | How we prove it |
|---|---|---|
| Checkout on mobile and web | React site, phone screen first | Browser test at 375 px and 1280 px |
| WhatsApp bot powered by MCP | AI agent that calls our MCP server | Recorded chats plus a live test |
| Secure user uploads | Private storage, type check, size limit, safe re-encode | Upload a fake JPEG and a huge image. Both are rejected. |
| Dynamic forms | Form built from the spec record in the database | Add a spec. The form changes with no code change. |
| Integrated payments | Razorpay test checkout and webhook | Success, fail, duplicate, and late event tests |
| Vision LLM / OCR extraction | RapidOCR first, Gemini for weak sample files | Field accuracy on a labelled sample set |
| Resize and compress to strict specs | Image and PDF engine | Every output is opened again and measured |
| JPG, PNG, PDF, HEIC | All four on web | One test file for each type |
| Ops queue with fast actions | Queue with approve, reject, redo, refund, and keyboard keys | Approve an order with one key |
| Time-based triggers | Scheduled jobs (section 8.3) | Tests with a fake clock |
| WhatsApp webhooks and status updates | Webhook receiver and message sender | Status arrives after each step |
| Deliver finalized files automatically | Private link on web and WhatsApp | File hash matches the approved file |
| Automated quality checks | Hard checks on every output | No failed file can be delivered |
| SLA tracking | Deadline on each item | A late item raises an alert |
| Retry and exception handling | Retries, then a failed-jobs list | Stop a service in the middle of an order. The order still finishes. |
| Monitoring alerts | Telegram alerts and an outside uptime check | Stop the server. An alert arrives. |

---

## 3. Features and "done" rules

### 3.1 V1: one full order path (build)

| Feature | Done when |
|---|---|
| Spec list | Customer finds a spec by country, exam, or document type |
| Upload and instant check | Customer sees pass or a clear fix ("Face is too small") |
| Preview | Low-size preview with a watermark before payment |
| Field confirm | For documents, the customer checks and corrects name, date of birth, and number |
| Payment | A test payment moves the order forward. A failed payment can be tried again. |
| WhatsApp order | A full order from "hi" to the download link |
| Ops queue | Staff see original, output, and check results on one screen. In V1, staff approve every order. |
| Delivery | Link works for 7 days after delivery, then the files are deleted |
| Alerts and SLA | Late, failed, and stuck orders reach Telegram |

### 3.2 V2: less human work, more volume (build)

| Feature | Done when |
|---|---|
| Auto-approve | Files that pass all hard checks and the score limit go out with no staff action. All others go to the queue with the reason. |
| Shadow mode | At first, the system records what it would do. Staff still decide. We compare the two. |
| Random audit | 10% of auto-approved orders also go to staff for a later check |
| Analytics | Orders per day, time per step, share with no human work, failure reasons, late orders, channel split |
| SLA report | Daily summary to Telegram and a CSV download |
| Family order | One order holds many people and files, with one payment |
| Bulk order | Upload many files and a CSV on the web. Bad rows are listed, good rows continue. |
| Part failure | One bad file does not stop the others. The customer replaces only that file. |
| ZIP result | One private link to a ZIP with clear file names |

### 3.3 V3: product scale (plan only)

Build each item only when its trigger is true. The trigger numbers are my starting values.

| Feature | Trigger | Main design change |
|---|---|---|
| Live payments and GST invoices | First real customer | Business KYC, live keys, invoice numbers, refund policy |
| Paid AI with no training on data | First real customer file | Change the provider setting (section 5.2) |
| Live WhatsApp number and message templates | First real customer | Meta business check, approved templates, message fees |
| Hindi, Telugu, and voice notes | 20% of chats are not in English | Speech-to-text step, translated messages, new agent tests |
| Partner API and agent accounts | 3 partners ask for it | Tenants, API keys, limits, prepaid balance, signed webhooks |
| White-label pages | 1 partner pays for it | Theme and domain for each tenant |
| Aadhaar masking | Clear demand, and legal advice | Mask the first 8 digits (RBI, IRDAI and UIDAI ask for it) and the QR code, check it, delete the original at once. The card-number masking in `numbers.py` is the pattern |
| Dispute evidence bundle | A merchant or fintech asks for it | Many files into one PDF within the network limit (Stripe: 4.5 MB in all, under 50 pages, 19 for Mastercard). Needs one output from many files |
| Issuer logo and proof of address | A card issuer asks for it | Logo: 1372 × 283 px PNG that keeps transparency. Proof of address: a date check (3 months at most) |
| More countries | A market has 100 requests | Second payment provider, local privacy rules |
| Spec change watcher | More than 30 specs | A job checks each source page and asks staff to review changes |
| Self-tuning score | 5,000 staff decisions saved | A model trained on those decisions, tested before use |
| Scale-out | Queue wait is over 2 minutes at peak | Section 5.4 |
| Mobile app | 30% of customers come back | React Native app on the same API |

---

## 4. File specs

A spec is a database record, not code. Each has a source link, a check date, and a status. **Only `verified` specs can be sold.** An official page can change, so we check each spec again every 90 days.

| Spec | Rules found | Allowed changes | Status |
|---|---|---|---|
| India passport photo | 630×810 px, colour, white background, face 80 to 85% of the photo ([Yerevan](https://eoiyerevan.gov.in/pdf/Guidelines%20for%20ICAO%20Compliant%20Photographs%20for%20Passport%20Applications.pdf)). Paris: JPG, up to [200 KB](https://www.eoiparis.gov.in/content/Practical_Guidelines_Uploading_Photo_Signature_29_April_26.pdf). Milan: up to [250 KB](https://www.cgimilan.gov.in/section/home-page-ticker/notice-reg-mandatory-uploading-of-icao-photograph-signature-and-documents-to-be-made-at-applicants-and-039-level1/). We aim for 50 to 100 KB, which fits every limit we found. | Crop, resize, compress | **Verified 2026-12-23** from these mission documents. We could not read the main passport website. |
| India passport signature | JPG, up to 100 KB, black or dark blue ink on white, signature fills 80 to 85% of the box ([Paris](https://www.eoiparis.gov.in/content/Practical_Guidelines_Uploading_Photo_Signature_29_April_26.pdf)) | Crop, clean, compress | **Verified 2026-12-23** from one mission |
| US visa photo | Square, 600×600 to 1200×1200 px, JPEG, up to 240 KB, sRGB ([State Dept](https://travel.state.gov/content/travel/en/us-visas/visa-information-resources/photos/digital-image-requirements.html)) | Crop, resize, compress | **Needs one check.** Official page, but it blocked direct reading, so we saw only a search summary. |
| UK passport photo | At least 600×750 px, 50 KB to 10 MB, plain light background ([GOV.UK](https://www.gov.uk/photos-for-passports/rules-for-digital-photos)) | None, except HEIC to JPEG | **Verified 2026-12-23.** This is the passport rule. A UK visa photo needs its own check. |
| UPSC photo | JPG, 20 to 200 KB, face at least 75% of the photo, plain white background, both ears visible. No pixel rule given. ([copy of UPSC document](https://www.sanskritiias.com/uploaded_files/pdf/instruction-photo-signature-upload-upsc.pdf)) | Crop, resize, compress | **Needs one check.** The document carries the UPSC name, but it is an undated copy on a coaching site. |
| UPSC signature | JPG, 20 to 100 KB, 350 to 500 px, **three** signatures one below the other, black ink, plain white paper (same document) | Crop, resize, compress | **Needs one check**, same reason |
| SSC signature | JPEG, 10 to 20 KB. Sources disagree on 6×2 cm or 4×2 cm. | Crop, resize, compress | **Unverified.** Off until we read the official notice. |
| ID and certificate PDF | Our own rule: A4, one PDF, customer picks the limit (100, 200, or 500 KB, or 1 MB) | Straighten, clean, compress | **Our rule**, so no official source. For PAN and marksheets. No Aadhaar. |

**Banking and KYC** (category `kyc`, for lender and card apps). Every rule and source is in `backend/app/specs/catalog.py`.

| Spec | Rules | Allowed changes | Status |
|---|---|---|---|
| KYC selfie | 900×1200 px (3:4), 60 to 500 KB, any plain-enough wall | Crop, resize, compress | Our rule |
| CKYC photo | 200×230 px, 20 to 50 KB ([CERSAI](https://www.sebi.gov.in/sebi_data/commondocs/21072016_Annex3_p.pdf)) | Crop, resize, compress | **Verified 2026-12-25** |
| PAN photo and signature (Protean) | 197×276 and 354×157 px, up to 50 KB | Crop, resize, compress | **Needs one check** (only third-party pages). Not for sale |
| Signature for a card or bank form | Up to 600 px wide, 5 to 50 KB | Crop, clean, compress | Our rule |
| PAN or ID card image | Colour JPEG of the card alone, flattened, 800 to 1600 px wide, quality 80+ ([HyperVerge](https://github.com/hyperverge/kyc-india-rest-api#input-image-constraints)). The PAN's own letters are checked; a mismatch goes to a person. No Aadhaar (R10) | Crop, straighten, compress | Our rule |
| Bank statement PDF | Check only: no password, real text on every page, under the lender's limit. The same bytes come back | None | Our rule |

**Card issuers and fintechs** (category `cards`). Each file has its own shape. The research notes are kept off the public repo.

| Spec | Rules | Allowed changes | Status |
|---|---|---|---|
| Wallet card art (Apple Pay, Google Pay) | 1536×969 px PNG (ID-1, 1.586:1), RGB, no transparency, under 3 MB, no card number, name or expiry ([Lithic](https://docs.lithic.com/docs/about-digital-wallets), Visa, Mastercard) | Smart crop, resize | **Verified 2026-12-25** |
| App icon for card art | 100×100 px PNG, no transparency | Smart crop, resize | **Verified 2026-12-25** |
| Custom card photo | Card shape, at least 840 px on the short side, 50 KB to 10 MB, no phone numbers, web or email addresses ([Wells Fargo](https://www.wellsfargo.com/help/credit-cards/card-design-studio-faqs/)) | Smart crop (faces kept whole), shrink, compress | Our rule |
| Photo of your card (card check) | Front only, first 6 and last 4 digits at most, 800 to 1600 px wide JPEG. We mask, or check the customer covered the digits (R13) | Crop, straighten, mask, compress | Our rule |

If a photo is too small, we ask for a new one. We never enlarge it.

---

## 5. Architecture

### 5.1 The whole system

```mermaid
flowchart LR
  W[Web and phone browser] --> C[Caddy: HTTPS]
  WA[WhatsApp test number] --> C
  RZ[Razorpay test mode] --> C
  C --> R[React site]
  C --> API[FastAPI, 2 copies: orders, webhooks, ops, live updates]
  API --> PG[(Postgres: data, job queue, shared limits)]
  PG -. LISTEN/NOTIFY: live updates .-> API
  API --> FS[(Private file storage: disk, or MinIO by setting)]
  PG --> WI[Instant worker: one customer's upload]
  PG --> WK[Media worker: bulk rows, re-runs, delivery]
  PG --> AG[Agent worker]
  WI --> FS
  WK --> FS
  AG --> MCP[MCP server]
  MCP --> API
  AG --> GM[Gemini free tier]
  WK -. sample files only .-> GM
  API --> TG[Telegram alerts]
  UP[Outside uptime check] --> C
```

All parts except the outside services run on one server with Docker Compose.

**Main ideas**

1. **One order service.** Web, WhatsApp, and ops all use the same rules. No channel has its own logic.
2. **Webhooks answer fast.** Check the signature, save the event, return 200, then do the work in a job.
3. **The AI suggests. Code decides.** AI cannot take money, approve a file, or change an order state directly.
4. **Every outside service sits behind an interface.** We can change Gemini, Razorpay, or storage by setting.

### 5.2 Tech stack

| Part | Choice | Why | Not chosen | Paid upgrade later |
|---|---|---|---|---|
| Web | React, Vite, TypeScript, Tailwind | Simple static site, no Node server | Next.js: a second server we do not need | Same, on a CDN |
| API | FastAPI, Pydantic | Your choice. Strong checks and automatic API docs. | Django: more than we need | More copies |
| Database | Postgres, SQLAlchemy, Alembic | One reliable store | MongoDB: weaker fit for linked order data | Managed Postgres |
| Job queue | Procrastinate (on Postgres) | The order and its job can save together. No Redis to run. | Celery and Redis: one more service | Temporal or SQS at high volume |
| Images | Pillow, pillow-heif, OpenCV | Reads HEIC. ARM packages exist for pillow-heif and OpenCV (checked). | ImageMagick: harder to control safely | Same |
| PDF | img2pdf, pikepdf, pypdfium2 | Free, with open licences | PyMuPDF: AGPL licence | Same |
| OCR | RapidOCR on ONNX Runtime | ARM package exists (checked) | PaddlePaddle: no ARM package on PyPI | Cloud OCR |
| Face check | MediaPipe | ARM package exists (checked) | Cloud face API: paid, less private | Same |
| Vision AI | Gemini free tier, by setting | Free | Claude: no free tier ([pricing](https://platform.claude.com/docs/en/about-claude/pricing)) | Claude Opus 5.6 first, then test cheaper models |
| Agent tools | Official MCP Python SDK | Matches your scope. The tools stay separate from the AI model. | Direct function calls: no MCP to show | Same |
| Payments | Razorpay test mode | UPI, common in India | Stripe: weaker fit for UPI | Live mode |
| Files | Local disk behind a storage interface; MinIO by setting (`STORAGE_BACKEND=s3`) | Free, on the server | MinIO by default: one more service | S3 or Oracle Object Storage |
| HTTPS and name | Caddy and a free DuckDNS name | Free certificate and a fixed webhook address | Bare IP: a poor fit for HTTPS webhooks | Own domain |
| Alerts | Telegram bot | Free and simple | PagerDuty: too much | Slack or PagerDuty |
| Tests | pytest, Playwright, Vitest | Standard tools | None | Same |
| CI | GitHub Actions | Free for a public project | None | Same |

**Future AI cost, for scale:** if one document uses about 3,000 input and 300 output tokens (my guess), Claude Opus 5.6 costs about $0.018 and Claude Haiku 5.5 about $0.0005 for each document.

### 5.3 Laptop backup

**Backup copy:** each day, the server makes an encrypted database backup and copies it to Oracle Object Storage. The laptop downloads it. The key is kept in your password manager, not on the server. Customer files are **not** in the backup, so open orders need a new upload after a switch.

The same Docker Compose file runs on the Mac. A free tunnel gives a public address. That address is different, so the switch has three steps:

1. Start the stack and restore the last database backup.
2. Change `PUBLIC_URL`.
3. Change the webhook address in Meta and Razorpay.

Write this as a one-page guide, and practise it once before the demo.

### 5.3a Free web demo (Vercel + Render)

For a public demo link with no server to run: the React site on Vercel, and the backend on Render's free plan from `render.yaml`. Vercel proxies `/api/*` to Render (`frontend/vercel.json`), so the browser sees one site and the cookies and CSRF check work unchanged. Render's free plan has no background workers or disks, so `python -m app.cli serve-all` runs the API, the 3 workers and the scheduler in one process, and `seed` makes the ops users from environment values. Limits: it sleeps after 15 idle minutes, files are lost on restart, there's 512 MB of memory, and the free Postgres expires after 30 days. It's for showing the product, not for real orders: those stay on the Compose server (5.1).

### 5.4 V3 scale plan

| Pressure | Change |
|---|---|
| Slow image jobs | Move media workers to their own servers. Add copies by queue length. |
| Many files | Move from local disk to S3-type storage |
| Many reads in analytics | Read copy of the database |
| Many partners | Tenant ID on every table, with database row rules |
| Need for no downtime | Two API copies, managed Postgres, tested restore |

---

## 6. Order states and data

### 6.1 States

Files and money move at different speeds. So each **item** (one person's file) has its own state, and the **order** holds the payment.

**Item states**

```mermaid
stateDiagram-v2
  [*] --> waiting_file
  waiting_file --> checking: file uploaded
  checking --> needs_customer: bad file, or fields to confirm
  needs_customer --> checking: new file or fields confirmed
  checking --> ready: all checks pass
  needs_customer --> removed: customer removes it before payment
  ready --> in_review: order is paid
  in_review --> approved: staff or auto-approve
  in_review --> needs_customer: staff ask for new file
  in_review --> refunded: cannot be fixed
  approved --> delivered: link sent
```

**Order states**

```mermaid
stateDiagram-v2
  [*] --> open
  open --> awaiting_payment: every item is ready
  awaiting_payment --> paid: payment webhook
  awaiting_payment --> expired: 24 hours
  expired --> paid: late payment
  paid --> complete: every item delivered or refunded
  complete --> closed: files deleted at 7 days
```

- **Before payment:** the pay button opens only when every item is ready. The customer can remove a bad item, and the price goes down.
- **After payment:** one bad item does not stop the others. A replaced file goes back to review with no second payment. A refund is for one item.
- One function changes a state. It locks the row, checks that the move is legal, and writes an event.
- A weak OCR result does not block payment. The customer confirms the fields, and staff check them in review.
- Files of a paid order are deleted 7 days after delivery. Unpaid files are deleted when the order expires.

### 6.2 Main tables

| Table | Holds |
|---|---|
| `specs` | Name, rules (JSON), form fields, price, source link, check date, status, version |
| `customers` | Phone (encrypted), phone hash for search, consent time |
| `orders` | Channel, payment state, total, access-token hash |
| `order_items` | Order, person label, spec and its version, price, item state, SLA deadline |
| `files` | Item, kind (original, preview, final), hash, size, `is_sample`, delete date |
| `extractions` | Field values (encrypted), confidence, provider |
| `checks` | Item, rule name, pass or fail, measured value |
| `decisions` | Score, auto or staff, reason, who, time |
| `payments` | Razorpay IDs, amount, state |
| `webhook_events` | Provider, event ID (unique), raw body (encrypted, deleted after 7 days), processed time |
| `messages` | WhatsApp ID (unique), direction, masked text, state |
| `order_events` | Full history. Add only, never change. |
| `alerts` | Type, order, first seen, solved time |
| `ops_users` | Email, password hash, role |

Money is stored in paise as a whole number. An order keeps the spec version it was sold with.

---

## 7. API, agent, and flows

### 7.1 Main API

| Who | Endpoint | Use |
|---|---|---|
| Customer | `GET /specs` | List verified specs and form fields |
| Customer | `POST /orders` | Create an order, get a private token |
| Customer | `POST /orders/{id}/items/{item}/file` | Upload a file |
| Customer | `GET /orders/{id}` | Status, checks, preview |
| Customer | `PUT /orders/{id}/items/{item}/fields` | Confirm fields |
| Customer | `POST /orders/{id}/pay` | Start test payment |
| Customer | `GET /d/{token}` | Download the final file or ZIP |
| Customer | `DELETE /orders/{id}/files` | Delete my files now |
| Customer (V2) | `POST /bulk` | CSV and files |
| Customer (V2) | `GET /orders/{id}/zip` | One ZIP of every delivered file |
| Ops | `GET /ops/queue` | Orders by deadline |
| Ops | `POST /ops/items/{id}/approve`, `/reject`, `/redo` | Fast actions |
| Admin | `POST /ops/items/{id}/refund` | Test refund for one item |
| Ops (V2) | `GET /ops/analytics`, `GET /ops/analytics.csv` | Charts and the SLA CSV |
| Admin (V2) | `GET` and `POST /ops/auto` | Auto-approve mode (off, shadow, on) and limit |
| Ops (V2) | `GET /ops/audits`, `POST /ops/items/{id}/audit` | The random 10% audit |
| Vendors | `POST /webhooks/razorpay`, `GET` and `POST /webhooks/whatsapp` | Events |
| System | `GET /healthz`, `GET /readyz` | Uptime checks |

### 7.2 Agent tools (MCP)

| Tool | Does | Returns to the AI |
|---|---|---|
| `find_specs` | Search specs | Names, prices, rules |
| `create_order` | Create a draft | Order code |
| `attach_upload` | Link the file just sent to an item | "Received" |
| `get_order_status` | Read progress | State and safe check messages |
| `request_fields_link` | Send the field-confirm page | "Link sent" |
| `request_payment_link` | Send the pay page | "Link sent" |
| `resend_delivery` | Send the download link again | "Link sent" |
| `request_human` | Put the chat in the ops queue | "Staff told" |

**Safety rules for the agent**

- There is no tool for "mark paid", "approve", or "refund".
- The agent worker gives the MCP server a short-lived signed token that names the customer. It is not a tool input, so the AI cannot see it, change it, or read another customer's order.
- The MCP server has no public address. Only the agent worker can reach it.
- Private links go straight from our server to WhatsApp. The AI never sees them.
- Before text goes to Gemini, we mask long numbers, emails, and ID patterns. Names can still pass, so the first bot message says: "This is a demo. Do not send real personal data."
- Text in a file or message is data. It cannot change the agent's rules.
- Limit: 6 tool calls for each message, and a message limit for each phone each hour.
- If Gemini is down or the free limit is used up, the bot sends one fixed message with the web link. The chat is saved and tried again later.

### 7.3 Web order

1. Choose a spec.
2. Upload.
3. See the check result and preview.
4. Confirm fields, if it is a document.
5. Pay.
6. Wait for the final check and approval.
7. Download.

### 7.4 WhatsApp order

1. Customer writes "I need an Indian passport photo".
2. The agent finds the spec, gives the price, and asks for the photo.
3. The webhook saves the photo. A job checks it.
4. If it fails, the agent explains the fix. If it passes, our server sends the pay link.
5. After payment, the customer gets "In review", then the download link.

Inside 24 hours of the last customer message, we can send normal messages. After that, WhatsApp needs an approved template. The demo stays inside 24 hours.

### 7.5 Payment

1. Our server creates the Razorpay order with the price from the database, never from the browser.
2. The customer pays on our `/pay` page. Web and WhatsApp use the same page.
3. The webhook arrives. Check the signature on the **raw** body. Save the event ID.
4. Check amount and currency, then move the order forward.
5. A job checks unpaid orders with Razorpay every 5 minutes, in case a webhook is lost.

The browser "success" message never marks an order as paid.

### 7.6 Media pipeline

1. Check the real file type, size, and pixel count. Reject files that are too big or have a password.
2. Read HEIC, fix rotation, and convert to sRGB. For UK, convert the format only.
3. Look for Aadhaar in documents. If found, reject and delete.
4. **Photo:** find one face, check size, position, eyes, blur, light, and background. Crop and resize if the spec allows it.
5. **Document:** straighten, clean, run OCR, read fields. **Card image** (ID card, payment card): find the card, flatten it, check glare and blur. A payment card also gets its number read (Luhn) and masked, and its original deleted (R13).
5a. **Card art** (spec kind `image`): refuse transparency, smart-crop to the exact shape (faces first, then detail), refuse card numbers, expiry dates or personal text, then PNG or JPEG.
6. Weak result and `is_sample` is true: ask Gemini. Weak result on any other file: mark it for staff review after payment.
7. Compress: search for the highest JPEG quality that fits the KB range.
8. Remove hidden data, such as location.
9. Open the output again and measure it against the spec.

If an output is under a minimum KB rule, we raise the quality. If that is not enough, it goes to staff. We do not add fake bytes.

### 7.7 Ops review

One screen: original, output, check list, extracted fields, and SLA time left. Keys: `A` approve, `R` reject with a reason, `D` redo, `J` and `K` next and previous. Two staff cannot work on the same item at once.

**So the public demo never gets stuck:** a reviewer uses the `demo` role to approve sample orders. If a visitor's own file needs staff and nobody acts in 30 minutes, the page says "Staff are offline. Try a sample file to see the full flow."

The `demo` role sees and acts only on orders where every file is a sample. The server checks this on each request, not only the screen.

---

## 8. Reliability

### 8.1 Failures and what happens

| Failure | What the system does |
|---|---|
| Job fails | Tries again 5 times with longer waits, then goes to the failed-jobs list and sends an alert |
| Same webhook twice | The unique event ID stops the second one |
| Events in the wrong order | We check the current state, and ask Razorpay if unsure |
| Payment arrives after expiry | Order opens again and goes on |
| Worker stops in the middle | The job is found as stuck and starts again. Each step is safe to repeat. |
| WhatsApp send fails | Try again. The web link still works. |
| Disk over 80% full | Alert, and stop new uploads at 90% |

### 8.2 SLA

| Step | Target (demo value) |
|---|---|
| File check after upload | 30 seconds |
| Auto-approve after payment (V2) | 2 minutes |
| Staff review | 30 minutes |
| Warning alert | At 70% of the time |
| Late alert | At 100% |

The SLA clock stops while we wait for the customer.

### 8.3 Time-based triggers

| When | Action |
|---|---|
| Every minute | Check SLA times and stuck orders |
| Every 5 minutes | Check unpaid orders with Razorpay |
| 30 minutes unpaid | One reminder |
| 24 hours unpaid | Order expires |
| Daily | Report, delete old files, make the encrypted backup and copy it off the server, check token end date |
| Every 90 days | Ask staff to check each spec source |

### 8.4 Monitoring

- Alerts: late order, failed job, webhook signature failure, AI limit reached, disk, token end date, backup failure.
- An uptime check **outside** the server calls `/healthz`. A server that is down cannot report itself.
- Logs are JSON, with the order code on each line. No names, phone numbers, or ID numbers in logs.

---

## 9. Auto-approve (V2)

**Order of work:** hard checks first, score second.

1. **Hard checks.** Pixels, KB, format, one face, face size, required fields, customer confirmed. One failure stops auto-approve. No score can change this.
2. **Score, 0 to 100.** For a photo: the lower of image quality and face check. For a document: the lower of OCR confidence and the match between OCR and the customer's confirmed fields.
3. **Decision.** At or above the limit: approve. Below: staff.

**How to set the limit**

- Build a labelled set of 100 sample files: about 60 good and 40 bad. Use made-up samples. Your own photos can be used on your computer only, never in the gallery, Gemini, or public code.
- Use one half to choose the limit: the lowest one with **zero** bad files approved.
- Use the other half only to report the result. Never tune on it.
- Report the numbers honestly. With 0 errors in 20 unseen bad files, the true error rate can still be up to about 14%. This is why shadow mode and the 10% audit exist.
- An admin switch turns auto-approve off at once.

---

## 10. Security and privacy

| Area | Rule |
|---|---|
| Uploads | Check real type, limit 15 MB and 50 megapixels, new random name, re-encode where the spec allows it |
| Media worker | No outside network, except one controlled path to Gemini for sample files |
| Files | Never public. Links are random, signed, and end 7 days after delivery. |
| Personal fields | Encrypted in the database. Key is outside the database. |
| Ops | Argon2 password hash, secure cookie, CSRF check, login limit, roles, full action history. The `demo` role can never open a visitor's file. |
| Webhooks | Signature check for both Meta and Razorpay |
| Limits | Limits by IP, phone, and order |
| Secrets | In environment variables, never in Git. A scan runs in CI. |
| Server | Only ports 80, 443, and SSH with keys. Automatic security updates. |
| Consent | Clear notice before upload: what we take, why, and when we delete it |
| Delete | Automatic (section 6.1), or "Delete my files now". Each backup is deleted 7 days after it is made. |
| Card numbers | We never keep a full card number. The original card photo is deleted as soon as it is checked (R13), and a masked file that still shows a full number is never delivered. |
| Sample gallery | Made-up people and documents only, each document marked SPECIMEN. No real person's file goes in the gallery or the public code. |
| Children | The upload notice says adults only. Real use needs parent consent, because school and passport photos include children. |

**India DPDP law:** the rules were notified in November 2025. The main duties are reported to start around [May 2027](https://www.mondaq.com/india/data-protection/1713500/regulatory-update-notification-of-the-digital-personal-data-protection-rules-2025), with a detailed breach report in 72 hours. The design already covers notice, consent, and delete. Get legal advice before real customers.

---

## 11. Tests

| Type | What it covers |
|---|---|
| Unit | Spec rules, crop maths, compression, state moves, SLA clock, masking |
| Integration | API with real Postgres, queue, signed webhooks, duplicate and late events |
| Golden files | Each spec with known input. Output is measured, not only viewed. |
| OCR set | Accuracy for each field on the labelled set |
| Agent set | 30 saved chats: normal orders, wrong files, off-topic, "mark my order paid", "show me another order" |
| End to end | Web order on phone and desktop size, ops approval, bulk order |
| Failure | Stop the worker, block Gemini, send a webhook twice |

Target: 80% code coverage, and all state and payment paths covered.

---

## 12. Four-week schedule

| Week | Work | Finished when |
|---|---|---|
| 1 | Days 1-2: risk tests (section 1.4) and official spec checks. Then project base, database, upload, photo pipeline, web checkout, payment, simple approve page. Start the sample gallery and labelled set. | One web photo order works from start to download |
| 2 | Documents and OCR, full ops dashboard, WhatsApp webhook, MCP server, agent, delivery | One WhatsApp order works from "hi" to download |
| 3 | SLA, retries, alerts, file delete, security checks. **V1 done.** Start shadow mode. Then family and bulk orders. | Failure tests pass. A 10-file bulk order works. |
| 4 | Turn on auto-approve, analytics, full tests, README, video, laptop backup practice. **V2 done.** | A new person can follow the README, and the demo works twice in a row |

**If time is short, cut in this order:** CSV bulk upload (keep family orders), SLA CSV, extra charts, SSC signature, UK check. Keep UPSC, so the exam group stays in the demo. **Never cut:** payment safety, output checks, file delete, alerts.

### Project layout

```text
backend/app/   api, orders, specs, media, payments, whatsapp, agent, ops, core
backend/tests/
mcp_server/
frontend/src/  checkout, order, ops, shared
infra/         docker-compose.yml, Caddyfile, backup script
docs/          decisions, runbook, demo script
```

---

## 13. Demo and handover

**Five-minute demo**

1. Upload an iPhone HEIC photo on a phone. See the check and preview.
2. Pay with a test UPI ID. The order is auto-approved, and the file arrives.
3. Show the exact pixels and KB.
4. On WhatsApp, order in free text. Then ask the bot to "mark it paid". It cannot.
5. Upload a poor document. It goes to the ops queue with a reason. Approve it with one key.
6. Stop the worker during an order. Show the alert, start it, and the order finishes.
7. Show analytics, then the V3 plan.

**Reviewer access:** the web demo is open to all, with a sample gallery. The README has the `demo` login for the ops dashboard. The bot needs the reviewer's phone on the test list (reported as 5 phones, not confirmed by Meta's page). The video shows the bot to all others.

**Handover:** live link, code, README with diagram, this plan, a list of design decisions, runbook, and video.

### What you must do yourself

- [ ] Create accounts: Oracle Cloud, Meta developer, Razorpay, Google AI Studio, DuckDNS, Telegram bot
- [ ] Put the keys in the `.env` file yourself. Do not paste them in chat.
- [ ] Open the official US, UPSC, and SSC pages once, to confirm those specs. Check the India KB limit on the live upload form.

---

## 14. Cost

| Item | Pilot | Real launch |
|---|---|---|
| Server | ₹0, Oracle Always Free | Paid server or managed hosting |
| AI | ₹0, Gemini free tier | Paid for each file |
| WhatsApp | ₹0, test number | Fee for some message types |
| Payments | ₹0, test mode | Fee for each payment |
| Name and HTTPS | ₹0, DuckDNS and Caddy | Own domain |

Oracle can ask for a card at sign-up. Do not upgrade the account to paid, and stay inside 2 CPU, 12 GB memory, and 200 GB disk.
