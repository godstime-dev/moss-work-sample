import asyncio
import json
import os
from datetime import datetime, timezone
from importlib.metadata import version
from pathlib import Path

import httpx
from dotenv import load_dotenv

load_dotenv()
PID, PKEY = os.environ["MOSS_PROJECT_ID"], os.environ["MOSS_PROJECT_KEY"]
BASE_URL = "https://inference.moss.dev/v1"
MODEL = "moss/fastlane-1"
GOOD = {"Authorization": f"Bearer {PID}:{PKEY}"}
PAUSE_S = 0.5

OUT_DIR = Path(__file__).parent / "results"
OUT_DIR.mkdir(parents=True, exist_ok=True)

CASES = [
    {
        "name": "control_valid_request",
        "headers": GOOD,
        "json": {"model": MODEL, "input": "Hi"},
    },
    {
        "name": "wrong_api_key",
        "headers": {"Authorization": f"Bearer {PID}:moss_deliberately_wrong_key"},
        "json": {"model": MODEL, "input": "Hi"},
    },
    {
        "name": "nonexistent_model_id",
        "headers": GOOD,
        "json": {"model": "moss/nonexistent-model-xyz", "input": "Hi"},
    },
    {
        "name": "nonexistent_index_name",
        "headers": {**GOOD, "X-Moss-Indexes": "fake_index_does_not_exist"},
        "json": {"model": MODEL, "input": "Hi"},
    },
    {
        "name": "malformed_index_header",
        "headers": {**GOOD, "X-Moss-Indexes": "bad index with spaces,,"},
        "json": {"model": MODEL, "input": "Hi"},
    },
    {
        "name": "malformed_json_body",
        "headers": {**GOOD, "Content-Type": "application/json"},
        "content": b"{not valid json",
    },
    {
        "name": "missing_input_field",
        "headers": GOOD,
        "json": {"model": MODEL},
    },
]

KEEP_HEADERS = ("retry-after", "x-should-retry", "x-moss-request-id", "content-type")


async def record_case(client: httpx.AsyncClient, case: dict) -> dict:
    sent_at = datetime.now(timezone.utc).isoformat()
    kwargs = {"headers": case["headers"]}
    if "json" in case:
        kwargs["json"] = case["json"]
    if "content" in case:
        kwargs["content"] = case["content"]

    resp = await client.post(f"{BASE_URL}/responses", **kwargs)

    try:
        body = resp.json()
    except ValueError:
        body = {"non_json_body_preview": resp.text[:200]}

    err = body.get("error") if isinstance(body, dict) else None
    headers_kept = {
        k: v
        for k, v in resp.headers.items()
        if k in KEEP_HEADERS or k.startswith("x-ratelimit")
    }
    return {
        "case": case["name"],
        "sent_at_utc": sent_at,
        "status": resp.status_code,
        "content_type": resp.headers.get("content-type"),
        "header_request_id": resp.headers.get("x-moss-request-id"),
        "body_request_id": err.get("request_id") if isinstance(err, dict) else None,
        "response_id": body.get("id") if isinstance(body, dict) else None,
        "headers": headers_kept,
        # keep error bodies in full; for a success keep only the id and model
        "body": body if resp.status_code != 200 else {"id": body.get("id"), "model": body.get("model")},
    }


async def main():
    results = []
    async with httpx.AsyncClient(timeout=20.0) as client:
        for case in CASES:
            results.append(await record_case(client, case))
            await asyncio.sleep(PAUSE_S)

    out = {
        "meta": {
            "run_at_utc": datetime.now(timezone.utc).isoformat(),
            "httpx_version": version("httpx"),
            "base_url": BASE_URL,
            "note": "After the run, search Portal Logs & Traces for each request id (window: first to last sent_at_utc).",
        },
        "cases": results,
    }
    out_path = OUT_DIR / "error_audit.json"
    out_path.write_text(json.dumps(out, indent=2), encoding="utf-8")

    print("Saved:", out_path)
    for c in results:
        rid = c["body_request_id"] or c["header_request_id"] or c["response_id"]
        print(f"{c['case']:26s} status={c['status']}  id={rid}")
    print("\nNow open Logs & Traces and note which of these ids appear.")


if __name__ == "__main__":
    asyncio.run(main())