import { useEffect, useState, type RefObject } from "react";

/** How it works in 3 steps, shared by the home and spec pages (plan-ui-speed phase 5). */
export function HowItWorks() {
  const steps = [
    ["Upload", "A JPG, PNG, iPhone HEIC photo or a PDF. We check it in seconds and tell you exactly what to fix."],
    ["Pay", "The pay button opens only when every file passes. Test mode: no real money moves."],
    ["Download", "Staff check the result, then you get a private link for 7 days."],
  ];
  return (
    <ol className="grid gap-4 text-sm sm:grid-cols-3" data-testid="how-it-works">
      {steps.map(([t, d], i) => (
        <li key={t} className="flex gap-3">
          <span className="grid h-7 w-7 shrink-0 place-items-center rounded-full bg-brand text-xs font-bold text-white">{i + 1}</span>
          <span><b className="block">{t}</b><span className="text-muted">{d}</span></span>
        </li>
      ))}
    </ol>
  );
}

// Every answer here must match what the code does (limits in backend/app/core/config.py).
const FAQ: [string, string][] = [
  ["How long does it take?", "The check takes a few seconds after the upload. After payment, a staff member checks the result, usually within 30 minutes, and you get the download link."],
  ["Do you change my face or background?", "Never on a passport or visa photo. We only crop, resize and compress to the official size. If the background is wrong, we ask for a new photo. For the UK we change the format only."],
  ["Is this enough for my bank's KYC?", "We make the file meet the size and shape the bank or lender asks for, so their upload does not refuse it. The lender still does its own checks: the live selfie and face match in its app, and the PAN check. We do not take Aadhaar files; lenders take Aadhaar through OTP or offline XML."],
  ["Why do you not shrink my bank statement?", "Lenders read statements with tools that need the original PDF from net banking. Squeezing it turns it into a picture and it gets refused. So we check it (no password, real text, under the lender's limit) and give back the same file."],
  ["What if my file fails?", "You see what to fix and can upload a new file for free before you pay. After payment, if staff find a problem, they ask for a new file or refund the item."],
  ["Can I upload an iPhone photo?", "Yes. HEIC photos are converted to JPG. Files can be up to 15 MB. Big photos are made smaller in your browser before they are sent, so the upload is quick."],
  ["How long do you keep my files?", "24 hours if the order is not paid, and 7 days after delivery. You can delete them at any time with “Delete my files now” on the order page."],
];

export function Faq({ className = "" }: { className?: string }) {
  return (
    <section className={className} data-testid="faq">
      <h2 className="mb-3 font-semibold">Questions</h2>
      <div className="divide-y divide-line rounded-[var(--radius-card)] bg-white ring-1 ring-line">
        {FAQ.map(([q, a]) => (
          <details key={q} className="group px-4 py-3">
            <summary className="flex cursor-pointer list-none items-center justify-between gap-3 font-medium">
              {q}<span aria-hidden className="text-muted transition-transform group-open:rotate-45">+</span>
            </summary>
            <p className="mt-2 text-sm text-muted">{a}</p>
          </details>
        ))}
      </div>
    </section>
  );
}

/** On a phone, a sticky button that brings the drop box back once it has scrolled out of view. */
export function StickyUpload({ target, label }: { target: RefObject<HTMLElement | null>; label: string }) {
  const [away, setAway] = useState(false);
  useEffect(() => {
    const el = target.current;
    if (!el || typeof IntersectionObserver === "undefined") return;
    const io = new IntersectionObserver(([e]) => setAway(!e.isIntersecting && e.boundingClientRect.top < 0));
    io.observe(el);
    return () => io.disconnect();
  }, [target]);
  if (!away) return null;
  return (
    <div className="fixed inset-x-0 bottom-0 z-10 border-t border-line bg-white/95 p-3 backdrop-blur sm:hidden">
      <button type="button" data-testid="sticky-upload"
        onClick={() => target.current?.scrollIntoView({ behavior: "smooth", block: "center" })}
        className="min-h-14 w-full rounded-full bg-brand px-5 text-base font-semibold text-white">{label}</button>
    </div>
  );
}
