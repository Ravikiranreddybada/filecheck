import { afterEach, expect, test, vi } from "vitest";
import { api, WAKE_WAITS_MS } from "./api";

afterEach(() => { vi.useRealTimers(); vi.unstubAllGlobals(); });

const reply = (status: number) => new Response(status === 200 ? '{"ok":true}' : "", { status });

test("a read is repeated while the server wakes", async () => {
  vi.useFakeTimers();
  const fetch = vi.fn().mockResolvedValueOnce(reply(502)).mockResolvedValueOnce(reply(503)).mockResolvedValue(reply(200));
  vi.stubGlobal("fetch", fetch);
  vi.stubGlobal("document", { cookie: "" });
  const got = api("/api/specs");
  await vi.runAllTimersAsync();
  await expect(got).resolves.toEqual({ ok: true });
  expect(fetch).toHaveBeenCalledTimes(3);
});

test("a write is sent once, and a read gives up after the last wait", async () => {
  vi.useFakeTimers();
  const fetch = vi.fn().mockImplementation(async () => reply(502));
  vi.stubGlobal("fetch", fetch);
  vi.stubGlobal("document", { cookie: "" });
  await expect(api("/api/orders", { method: "POST" })).rejects.toMatchObject({ status: 502 });
  expect(fetch).toHaveBeenCalledTimes(1);

  const got = expect(api("/api/specs")).rejects.toMatchObject({ status: 502 });
  await vi.runAllTimersAsync();
  await got;
  expect(fetch).toHaveBeenCalledTimes(1 + 1 + WAKE_WAITS_MS.length);
});
