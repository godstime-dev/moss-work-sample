import asyncio
import json
import os
import time
from datetime import datetime, timezone
from importlib.metadata import version
from pathlib import Path

import httpx
from dotenv import load_dotenv

load_dotenv()
PID, PKEY = os.environ["MOSS_PROJECT_ID"], os.environ["MOSS_PROJECT_KEY"]
BASE_URL = "https://inference.moss.dev/v1"  # documented base URL (not moss.dev)
AUTH = f"Bearer {PID}:{PKEY}"
MODEL = "moss/fastlane-1"
INDEX = "faq"
N_RTT, N_TTFT = 10, 20
PAUSE_S = 0.25  # keeps well under the 120 requests/minute limit seen in the headers

OUT_DIR = Path(__file__).parent / "results"
OUT_DIR.mkdir(parents=True, exist_ok=True)


def percentile(data: list[float], p: float) -> float:
    s = sorted(data)
    k = (len(s) - 1) * (p / 100.0)
    f = int(k)
    c = min(f + 1, len(s) - 1)
    return round(s[f] + (s[c] - s[f]) * (k - f), 2)


def stats(values: list[float]) -> dict:
    if not values:
        return {"n": 0}
    return {
        "n": len(values),
        "min": round(min(values), 2),
        "p50": percentile(values, 50),
        "p95": percentile(values, 95),
        "max": round(max(values), 2),
    }


def to_float(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def pick_headers(headers) -> dict:
    return {
        k: v
        for k, v in headers.items()
        if k.startswith(("x-moss", "x-envoy", "x-ratelimit")) or "cache" in k
    }


async def timed_stream(client: httpx.AsyncClient, payload: dict) -> dict:
    """POST a streaming request; time to response headers and to the first text delta."""
    t0 = time.perf_counter()
    ttft = None
    async with client.stream(
        "POST",
        f"{BASE_URL}/responses",
        headers={
            "Authorization": AUTH,
            "Content-Type": "application/json",
            "X-Moss-Indexes": INDEX,
        },
        json=payload,
    ) as resp:
        ttfb = round((time.perf_counter() - t0) * 1000, 2)
        hdrs = pick_headers(resp.headers)
        if resp.status_code == 200:
            async for line in resp.aiter_lines():
                if (
                    ttft is None
                    and line.startswith("data: ")
                    and '"response.output_text.delta"' in line
                ):
                    ttft = round((time.perf_counter() - t0) * 1000, 2)
        else:
            await resp.aread()
    return {
        "status": resp.status_code,
        "ttfb_ms": ttfb,
        "ttft_ms": ttft,
        "retrieve_ms": to_float(hdrs.get("x-moss-retrieve-ms")),
        "upstream_ms": to_float(hdrs.get("x-envoy-upstream-service-time")),
        "headers": hdrs,
    }


def good(rows: list[dict]) -> list[dict]:
    return [r for r in rows if r["status"] == 200 and r["ttft_ms"] is not None]


def summarize(rows: list[dict]) -> dict:
    ok = good(rows)
    return {
        "requests": len(rows),
        "non_200": [r["status"] for r in rows if r["status"] != 200],
        "ttft_ms": stats([r["ttft_ms"] for r in ok]),
        "ttfb_ms": stats([r["ttfb_ms"] for r in ok]),
        "x_moss_retrieve_ms": stats([r["retrieve_ms"] for r in ok if r["retrieve_ms"] is not None]),
        "x_envoy_upstream_ms": stats([r["upstream_ms"] for r in ok if r["upstream_ms"] is not None]),
    }


async def main():
    run_id = int(time.time())  # makes every input unique per run, so re-runs never hit old cache entries

    async with httpx.AsyncClient(timeout=30.0) as client:
        # 0. Untimed warm-up so timed requests all reuse the same connection
        warm = await client.get(f"{BASE_URL}/models", headers={"Authorization": AUTH})

        # 1. Network baseline: GET /models (n=10), same host, same connection
        baseline = []
        for _ in range(N_RTT):
            t0 = time.perf_counter()
            r = await client.get(f"{BASE_URL}/models", headers={"Authorization": AUTH})
            baseline.append({"status": r.status_code, "ms": round((time.perf_counter() - t0) * 1000, 2)})
            await asyncio.sleep(PAUSE_S)

        # 2. Uncached grounded TTFT (n=20): a unique input each time
        uncached = []
        for i in range(N_TTFT):
            payload = {
                "model": MODEL,
                "stream": True,
                "instructions": "Reply in 3 words.",
                "input": f"Do you ship to Canada? bench {run_id}-{i}",
            }
            uncached.append(await timed_stream(client, payload))
            await asyncio.sleep(PAUSE_S)

        # 3. Cached grounded TTFT: prime once, then repeat the identical request (n=20)
        cache_payload = {
            "model": MODEL,
            "stream": True,
            "instructions": "Reply in 3 words.",
            "input": f"Do you ship to Canada? cache_bench {run_id}",
        }
        prime = await timed_stream(client, cache_payload)
        await asyncio.sleep(PAUSE_S)
        cached = []
        for _ in range(N_TTFT):
            cached.append(await timed_stream(client, cache_payload))
            await asyncio.sleep(PAUSE_S)

    base_ok = [b["ms"] for b in baseline if b["status"] == 200]
    summary = {
        "meta": {
            "run_at_utc": datetime.now(timezone.utc).isoformat(),
            "httpx_version": version("httpx"),
            "base_url": BASE_URL,
            "model": MODEL,
            "index": INDEX,
            "run_id": run_id,
            "pause_between_requests_s": PAUSE_S,
            "notes": [
                "One untimed warm-up request first, so timed requests reuse the connection.",
                "Inputs include run_id, so uncached requests cannot hit earlier cache entries.",
                "x_moss_retrieve_ms and x_envoy_upstream_ms are read from response headers.",
            ],
        },
        "warmup_status": warm.status_code,
        "network_baseline_ms": {**stats(base_ok), "non_200": [b["status"] for b in baseline if b["status"] != 200], "samples": baseline},
        "uncached_grounded": {**summarize(uncached), "rows": uncached},
        "cached_grounded": {**summarize(cached), "prime": prime, "rows": cached},
        "first_cached_response_headers": cached[0]["headers"] if cached else None,
    }

    out_path = OUT_DIR / "latency_results.json"
    out_path.write_text(json.dumps(summary, indent=2), encoding="utf-8")
    print("Saved:", out_path)
    print(
        f"Baseline p50={summary['network_baseline_ms'].get('p50')}ms | "
        f"Uncached TTFT p50={summary['uncached_grounded']['ttft_ms'].get('p50')}ms "
        f"p95={summary['uncached_grounded']['ttft_ms'].get('p95')}ms | "
        f"Cached TTFT p50={summary['cached_grounded']['ttft_ms'].get('p50')}ms"
    )
    print("Server-side retrieve ms (uncached):", summary["uncached_grounded"]["x_moss_retrieve_ms"])
    print("Server-side upstream ms (uncached):", summary["uncached_grounded"]["x_envoy_upstream_ms"])


if __name__ == "__main__":
    asyncio.run(main())