import { useEffect, useRef, useState } from "react";

/**
 * Live updates for one order over Server-Sent Events (docs/plan-ui-speed.md, phase 3).
 *
 * The server sends ids and step names only: `ready` and `order` mean "fetch the order again", `step`
 * says which part of the check a file is on. EventSource reconnects by itself; while it is down,
 * `connected` is false and the page falls back to polling.
 */
export function useOrderEvents(id: string, token: string, onChange: () => void) {
  const [connected, setConnected] = useState(false);
  const [steps, setSteps] = useState<Record<string, string>>({});
  const change = useRef(onChange);
  change.current = onChange;

  useEffect(() => {
    if (!id || !token || typeof EventSource === "undefined") return;
    const es = new EventSource(`/api/orders/${id}/events?t=${encodeURIComponent(token)}`);
    let timer: ReturnType<typeof setTimeout> | undefined;
    const refetch = () => { // several changes in one transaction arrive together: fetch once
      clearTimeout(timer);
      timer = setTimeout(() => change.current(), 120);
    };
    es.addEventListener("ready", () => { setConnected(true); refetch(); });
    es.addEventListener("order", refetch);
    es.addEventListener("step", (e) => {
      const d = JSON.parse((e as MessageEvent).data) as { i: string; s: string };
      setSteps((x) => ({ ...x, [d.i]: d.s }));
    });
    es.onerror = () => setConnected(false);
    return () => { clearTimeout(timer); es.close(); setConnected(false); };
  }, [id, token]);

  return { connected, steps };
}

/** What the customer sees for each pipeline step (backend app/media/timing.py step names). */
export const CHECK_STEPS: Record<string, { label: string; steps: string[] }[]> = {
  photo: [
    { label: "Reading your photo", steps: ["read", "decode"] },
    { label: "Finding your face", steps: ["face"] },
    { label: "Checking the background", steps: ["background"] },
    { label: "Cropping to size", steps: ["resize", "encode", "preview", "measure"] },
  ],
  signature: [
    { label: "Reading your file", steps: ["read", "decode"] },
    { label: "Cleaning and sizing the signature", steps: ["signature"] },
  ],
  document: [
    { label: "Reading your file", steps: ["read"] },
    { label: "Checking and sizing the document", steps: ["document"] },
  ],
  image: [
    { label: "Reading your image", steps: ["read", "decode"] },
    { label: "Cutting it to the card's shape", steps: ["artwork"] },
  ],
};

export function stepIndex(kind: string, step: string | undefined): number {
  const groups = CHECK_STEPS[kind] ?? CHECK_STEPS.document;
  if (!step) return 0;
  const i = groups.findIndex((g) => g.steps.includes(step));
  return i < 0 ? 0 : i;
}

/**
 * The step shown on screen: follows the real one but stays on each step at least `minMs`, so a fast
 * check doesn't flash past (the reference site holds each step for seconds; we hold only this long).
 */
export function useHeldStep(target: number, minMs = 600): number {
  const [shown, setShown] = useState(0);
  useEffect(() => {
    if (shown >= target) return;
    const t = setTimeout(() => setShown((s) => s + 1), minMs);
    return () => clearTimeout(t);
  }, [shown, target, minMs]);
  return shown;
}
