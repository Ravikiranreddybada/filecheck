"""Load test: many customers upload a camera-sized HEIC at the same moment (docs/plan-ui-speed.md, phase 4).

Each simulated customer makes an order, uploads one HEIC photo of about 10 MB, then waits for the
check result through the order page's API, as the browser does. It reports upload time, upload → result
time and errors, and samples the API process's memory, then checks them against the §1.3 targets:
no errors, and the API under 500 MB.

Run it against an API process of its own, so its memory is the API's alone:

    cd backend
    uv run uvicorn app.main:app --port 8101 &              # the API only
    uv run python -m app.cli worker instant &              # one or more workers
    uv run python ../risk-tests/load_upload.py --users 50 --base http://127.0.0.1:8101 --api-pid <pid>

Each customer sends its own X-Forwarded-For address, so the per-IP limits treat them as different
people (uvicorn trusts that header from 127.0.0.1 only).
"""
import argparse
import asyncio
import statistics
import sys
import time
import uuid
from pathlib import Path

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))


def make_heic(target_mb: float) -> bytes:
    from app.media.bench import make_photo

    side = 3400
    while True:
        data = make_photo(side, "HEIF")
        if len(data) >= target_mb * 1024 * 1024 or side > 6000:
            return data
        side = int(side * 1.12)


def rss_mb(pid: int) -> float:
    for line in Path(f"/proc/{pid}/status").read_text().splitlines():
        if line.startswith("VmRSS:"):
            return int(line.split()[1]) / 1024
    return 0.0


def p(values: list[float], q: float) -> float:
    if not values:
        return float("nan")
    s = sorted(values)
    return s[min(len(s) - 1, round(q * (len(s) - 1)))]


async def customer(c: httpx.AsyncClient, n: int, photo: bytes, spec: str, out: dict) -> None:
    ip = {"X-Forwarded-For": f"10.9.{n // 250}.{n % 250 + 1}"}
    try:
        r = await c.post("/api/orders", json={"spec_code": spec, "consent": True}, headers=ip)
        r.raise_for_status()
        made = r.json()
        h = {**ip, "X-Order-Token": made["token"]}
        order = (await c.get(f"/api/orders/{made['id']}", headers=h)).json()
        item = order["items"][0]["id"]
        t0 = time.perf_counter()
        r = await c.post(f"/api/orders/{made['id']}/items/{item}/file",
                         headers={**h, "Idempotency-Key": uuid.uuid4().hex},
                         files={"file": ("IMG_0001.HEIC", photo, "image/heic")})
        r.raise_for_status()
        out["upload_s"].append(time.perf_counter() - t0)
        while True:
            state = (await c.get(f"/api/orders/{made['id']}", headers=h)).json()["items"][0]["state"]
            if state != "checking":
                break
            await asyncio.sleep(0.25)
        out["result_s"].append(time.perf_counter() - t0)
        out["states"][state] = out["states"].get(state, 0) + 1
    except Exception as e:  # noqa: BLE001 - every failure is counted and shown
        out["errors"].append(f"{type(e).__name__}: {e}"[:200])


async def watch_memory(pid: int | None, out: dict, stop: asyncio.Event) -> None:
    while pid and not stop.is_set():
        out["rss_mb"].append(rss_mb(pid))
        await asyncio.sleep(0.2)


async def main() -> int:
    a = argparse.ArgumentParser()
    a.add_argument("--users", type=int, default=50)
    a.add_argument("--base", default="http://127.0.0.1:8101")
    a.add_argument("--spec", default="in_passport_photo")
    a.add_argument("--mb", type=float, default=10.0, help="size of the HEIC photo to send")
    a.add_argument("--api-pid", type=int, help="the API process, to sample its memory")
    args = a.parse_args()

    photo = make_heic(args.mb)
    print(f"{args.users} customers, one HEIC each of {len(photo) / 1024 / 1024:.1f} MB, to {args.base}")
    out: dict = {"upload_s": [], "result_s": [], "errors": [], "states": {}, "rss_mb": []}
    stop = asyncio.Event()
    limits = httpx.Limits(max_connections=args.users, max_keepalive_connections=args.users)
    async with httpx.AsyncClient(base_url=args.base, timeout=300, limits=limits) as c:
        mem = asyncio.create_task(watch_memory(args.api_pid, out, stop))
        t0 = time.perf_counter()
        await asyncio.gather(*(customer(c, n, photo, args.spec, out) for n in range(args.users)))
        wall = time.perf_counter() - t0
        stop.set()
        await mem

    up, res = out["upload_s"], out["result_s"]
    print(f"done in {wall:.1f} s; results: {out['states']}")
    print(f"upload        p50 {p(up, .5):.2f} s   p95 {p(up, .95):.2f} s")
    print(f"upload→result p50 {p(res, .5):.2f} s   p95 {p(res, .95):.2f} s   (includes the queue wait)")
    if res:
        print(f"throughput    {len(res) / wall * 60:.0f} photos a minute")
    peak = max(out["rss_mb"], default=0.0)
    if out["rss_mb"]:
        print(f"API memory    start {out['rss_mb'][0]:.0f} MB, peak {peak:.0f} MB, "
              f"median {statistics.median(out['rss_mb']):.0f} MB")
    for e in out["errors"][:10]:
        print("error:", e)
    ok = not out["errors"] and (not out["rss_mb"] or peak < 500)
    print("PASS" if ok else "FAIL", f"(errors: {len(out['errors'])}, API peak {peak:.0f} MB, target < 500 MB)")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
