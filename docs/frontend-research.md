# Frontend research: how the leading services do it

Date: 2026-12-24. Rule from PLAN.md §1.1: study the products that have real customers, copy flows and
patterns, never their brand, logo, copy or images.

## Who we looked at

| Service | Why it counts | What it sells |
|---|---|---|
| PhotoAiD (photoaid.com, en-in) | "Over a million users", Trustpilot reviews on the page | Passport and visa photos, AI plus a human expert check |
| Visafoto (visafoto.com) | Large catalogue, one page per document, prices page | Passport and visa photos from one upload |
| Pi7 Image Tool (image.pi7.org) | Common Indian exam resize tool, paid "Pi7+" plan | Exam photo and signature resize to exact KB |
| Exammint, SignatureResize.in, Adda247 resizer | Exam presets tables for 100+ Indian exams | Exam photo and signature resize |

Read on 2026-12-24 from the public pages only. No login, no paid area.

## What each one shows

### PhotoAiD, India passport page

The full upload flow, every API response shape and measured timings are in
[research/photoaid/README.md](research/photoaid/README.md).


- One headline, one line of promise ("within 3 minutes"), then a **drag and drop box straight away**. No form first.
- "How it works" in **3 steps**: take or upload → AI crops and resizes → expert verification.
- Requirements below the fold, as short sections with headings (size, background, glasses, children).
- FAQ at the end.
- The page loads the spec from a JSON API: `GET api.photoaid.com/api/document-data?documentTranslationId=…`.
  Fields: `documentDimensions` ("630x810 px"), `documentBackground`, `currency` ("INR"), `price` (199),
  `categories` (["passport", …]), `enableDelivery`, `numberOfPhotosOnPrintout`. So the price and the pixel
  size are known **before** the upload and shown with the spec.

### Visafoto, India passport page

- Headline names the document and its size: "… (2x2 inch, 51x51mm) in 2 seconds".
- **Source and Result** examples side by side, so the customer sees what to send and what comes back.
- A **requirements table**: size, resolution, size in KB ("From 0 to 200"), head height, background,
  printable, online use, and a **link to the official document**.
- One button: "Upload photo & Continue". The upload is a plain form post with a local preview first.

### Pi7 and the exam resizers

- The tool sits at the top: choose file, then **target KB and pixel size** fields, then "Resize".
- Presets tables per exam: photo size and signature size, for example "200x240 px (20-50 KB)".
- Privacy line close to the tool: files are deleted after a short time, or by a click.

## Patterns we take

| # | Pattern | Seen at | Our screen |
|---|---|---|---|
| P1 | Spec chosen first, with its price and pixel and KB rule visible on the card | PhotoAiD API, exam tables | Home: spec cards grouped by passport and visa, exam, document |
| P2 | Upload box at the top of the spec page, no form before it except what the spec needs | PhotoAiD, Pi7 | Spec page: dropzone first, then the spec's own form fields |
| P3 | Requirements table with the official source link | Visafoto | Spec page: rules table, source link, "checked on" date, status |
| P4 | Example of what to send and what comes back | Visafoto | Sample gallery: "Try a sample file" with pass and fail examples |
| P5 | Few clear steps, shown as progress | PhotoAiD | Order page: Upload → Check → Pay → Review → Download |
| P6 | Check result before payment, with a watermarked preview | PhotoAiD, Visafoto | Order page: check list with the fix in plain words, preview |
| P7 | A person checks the result | PhotoAiD | "In review" step, with the staff-offline note (plan 7.7) |
| P8 | Privacy note next to the upload, and delete by a click | Pi7 | Notice and consent box, "Delete my files now" |
| P9 | Phone first: big touch targets, camera upload | All | 375 px layout first, `accept` plus camera on phones |

## What we do differently, on purpose

- **No background change** on passport and visa photos (rules R2 and R3). The others replace the background;
  we say "take a new photo" instead.
- **Exact KB range** is part of every spec card, not only the exam ones.
- **Family order**: several people and files, one payment. None of the pages above shows this on the web.
- **WhatsApp** as a second channel, with the same order page behind its links.

## What we did not copy

No brand names, logos, illustrations, colours, wording or review widgets. Our copy is our own. Visafoto's
and PhotoAiD's photos and icons are not used anywhere.
