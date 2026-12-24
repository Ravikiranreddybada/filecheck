// Dev only: a fake WhatsApp phone. It posts the same webhook payload Meta would, and shows the bot's outbox.
import { useCallback, useEffect, useRef, useState, type FormEvent } from "react";
import { api, ApiError, getSamples, type Sample } from "../shared/api";
import { Button, ErrorText } from "../shared/ui";

type Msg = { at: string; from: "you" | "bot"; text: string; kind?: string; file?: string | null; file_url?: string | null };

function Linkify({ text }: { text: string }) {
  return (
    <>
      {text.split(/(https?:\/\/\S+)/g).map((part, i) =>
        /^https?:\/\//.test(part)
          ? <a key={i} href={part} className="break-all text-brand underline" target="_blank" rel="noreferrer">{part}</a>
          : <span key={i}>{part}</span>)}
    </>
  );
}

export function DevChat() {
  const [phone, setPhone] = useState(() => localStorage.getItem("fc_dev_phone") ?? "919800000001");
  const [text, setText] = useState("");
  const [sample, setSample] = useState("");
  const [samples, setSamples] = useState<Sample[]>([]);
  const [msgs, setMsgs] = useState<Msg[]>([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const end = useRef<HTMLDivElement>(null);

  const load = useCallback(() => {
    if (!/^\d{8,15}$/.test(phone)) return;
    api<Msg[]>(`/api/dev/wa/chat?phone=${phone}`).then(setMsgs)
      .catch((e) => setError(e instanceof ApiError && e.status === 404
        ? "The dev chat is off. It needs WHATSAPP_PROVIDER=fake and ENV other than prod." : "Could not load the chat."));
  }, [phone]);

  useEffect(() => { getSamples().then(setSamples).catch(() => undefined); }, []);
  useEffect(() => {
    localStorage.setItem("fc_dev_phone", phone);
    load();
    const t = setInterval(load, 1500);
    return () => clearInterval(t);
  }, [phone, load]);
  useEffect(() => { end.current?.scrollIntoView?.({ block: "end" }); }, [msgs.length]);

  const send = async (e: FormEvent) => {
    e.preventDefault();
    if (!text.trim() && !sample) return;
    setBusy(true);
    setError(null);
    try {
      await api("/api/dev/wa/send", { method: "POST", json: { phone, text, sample } });
      setText("");
      setSample("");
      load();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not send.");
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="mx-auto flex h-dvh max-w-md flex-col bg-[#efeae2]">
      <header className="flex items-center gap-3 bg-brand px-4 py-3 text-white">
        <div className="font-semibold">FileCheck bot <span className="text-xs font-normal opacity-80">(dev, fake WhatsApp)</span></div>
        <label className="ml-auto text-xs">Phone
          <input value={phone} onChange={(e) => setPhone(e.target.value.replace(/\D/g, ""))} aria-label="Phone number"
            className="ml-1 w-32 rounded bg-white/15 px-2 py-1 text-white" />
        </label>
      </header>
      <div className="flex-1 space-y-2 overflow-y-auto p-3" data-testid="chat">
        {msgs.length === 0 && <p className="mt-10 text-center text-sm text-muted">Say "hi" to start.</p>}
        {msgs.map((m, i) => (
          <div key={i} className={`flex ${m.from === "you" ? "justify-end" : "justify-start"}`}>
            <div className={`max-w-[85%] whitespace-pre-wrap rounded-lg px-3 py-2 text-sm shadow-sm
              ${m.from === "you" ? "bg-[#d9fdd3]" : "bg-white"}`} data-from={m.from}>
              {m.kind && m.kind !== "text" && <span className="block text-xs text-muted">📎 {m.kind}</span>}
              <Linkify text={m.text} />
              {m.file_url && (
                <a href={m.file_url} target="_blank" rel="noreferrer" className="mt-1 block text-xs text-brand underline">📎 {m.file}</a>
              )}
              <div className="mt-1 text-right text-[10px] text-muted">{new Date(m.at).toLocaleTimeString()}</div>
            </div>
          </div>
        ))}
        <div ref={end} />
      </div>
      <form onSubmit={send} className="space-y-2 border-t border-line bg-white p-3">
        <ErrorText error={error} />
        <select value={sample} onChange={(e) => setSample(e.target.value)} aria-label="Attach a sample file"
          className="w-full rounded-lg border border-line px-2 py-2 text-sm">
          <option value="">No attachment</option>
          {samples.map((s) => <option key={s.code} value={s.code}>📎 {s.title} ({s.for}, {s.expect})</option>)}
        </select>
        <div className="flex gap-2">
          <input value={text} onChange={(e) => setText(e.target.value)} placeholder="Message" aria-label="Message"
            className="flex-1 rounded-full border border-line px-4 py-2 text-sm" data-testid="chat-input" />
          <Button type="submit" busy={busy}>Send</Button>
        </div>
      </form>
    </div>
  );
}
