import asyncio
import json
import os
import uuid
from pathlib import Path

import httpx
from dotenv import load_dotenv
from moss import MossInference
from moss.inference import InferenceError

load_dotenv()
PID, PKEY = os.environ["MOSS_PROJECT_ID"], os.environ["MOSS_PROJECT_KEY"]
BASE_URL = "https://inference.moss.dev/v1"
AUTH = f"Bearer {PID}:{PKEY}"  # match the header your working raw GET used

OUT_DIR = Path(__file__).parent / "results"
OUT_DIR.mkdir(parents=True, exist_ok=True)
OUT_PATH = OUT_DIR / "break_tests.json"

logs = {}


def save():
    OUT_PATH.write_text(json.dumps(logs, indent=2, default=str), encoding="utf-8")


def safe_json(resp):
    try:
        return resp.json()
    except Exception:
        return {"_non_json_body": resp.text[:300]}


def usage_of(task):
    return (getattr(task, "raw", None) or {}).get("usage")


def err_of(task):
    e = getattr(task, "error", None)
    return {"code": e.code, "message": e.message} if e else None


async def idempotency(http, client):
    key = f"moss-sample-{uuid.uuid4()}"
    body = {
        "goal": "Read example.com",
        "model": "moss-fast",
        "environment": {"type": "browser", "start_url": "https://example.com"},
        "limits": {"max_runtime_seconds": 60, "max_cost_usd": 0.02},
    }
    h = {"Authorization": AUTH, "Idempotency-Key": key}
    r1 = await http.post(f"{BASE_URL}/tasks", headers=h, json=body)
    r2 = await http.post(f"{BASE_URL}/tasks", headers=h, json=body)
    r3 = await http.post(f"{BASE_URL}/tasks", headers=h, json={**body, "goal": "Changed goal"})
    j1, j2, j3 = safe_json(r1), safe_json(r2), safe_json(r3)
    tid = j1.get("id")
    if tid:
        try:
            await client.tasks.cancel(tid)
        except InferenceError as e:
            print("cancel failed:", e.code)
    return {
        "create_status": r1.status_code,
        "replay_status": r2.status_code,
        "replay_same_task_id": bool(tid) and tid == j2.get("id"),
        "idempotent_replayed_header": r2.headers.get("idempotent-replayed"),
        "conflict_status": r3.status_code,
        "conflict_code": (j3.get("error") or {}).get("code"),
        "conflict_body": j3,
    }


async def mid_run_cancel(client):
    t = await client.tasks.create(
        goal="Explore wikipedia.org and summarize 5 articles.",
        model="moss-fast",
        environment={"type": "browser", "start_url": "https://wikipedia.org"},
        limits={"max_runtime_seconds": 120, "max_cost_usd": 0.05},
    )
    await asyncio.sleep(2)
    try:
        await client.tasks.files.list(t.id)
        files_mid_run = {"status": 200}
    except InferenceError as e:
        files_mid_run = {"status": e.status, "code": e.code}
    cancelled = await client.tasks.cancel(t.id)
    final = await client.tasks.wait(t.id)
    return {
        "task_id": t.id,
        "files_while_running": files_mid_run,
        "cancel_requested": getattr(cancelled, "cancel_requested", None),
        "final_status": final.status,
        "raw_usage": usage_of(final),
    }


async def budget_cap(client):
    t = await client.tasks.run(
        goal="Visit ycombinator.com, open 5 company pages, and write detailed analyses.",
        model="moss-balanced",
        environment={"type": "browser", "start_url": "https://ycombinator.com"},
        limits={"max_runtime_seconds": 180, "max_cost_usd": 0.01},
    )
    return {
        "task_id": t.id,
        "cap_usd": 0.01,
        "status": t.status,
        "error": err_of(t),
        "raw_usage": usage_of(t),
    }


async def url_edge_cases(client):
    out = {}
    for bad_url in ["http://127.0.0.1:8080", "https://nonexistent-moss-test.invalid"]:
        try:
            t = await client.tasks.run(
                goal="Read the page content.",
                model="moss-fast",
                effort="low",
                environment={"type": "browser", "start_url": bad_url},
                limits={"max_runtime_seconds": 60, "max_cost_usd": 0.02},
            )
            out[bad_url] = {
                "task_id": t.id,
                "status": t.status,
                "error": err_of(t),
                "output_text": t.result.output_text if t.result else None,
                "raw_usage": usage_of(t),
            }
        except InferenceError as e:
            out[bad_url] = {"rejected_at_create": {"status": e.status, "code": e.code, "message": e.message}}
    return out


async def main():
    async with httpx.AsyncClient(timeout=30.0) as http, MossInference(PID, PKEY) as client:
        sections = [
            ("idempotency", lambda: idempotency(http, client)),
            ("mid_run_files_and_cancel", lambda: mid_run_cancel(client)),
            ("budget_cap_001", lambda: budget_cap(client)),
            ("url_edge_cases", lambda: url_edge_cases(client)),
        ]
        for name, fn in sections:
            try:
                logs[name] = await fn()
                print(f"[ok] {name}")
            except Exception as e:
                logs[name] = {"script_error": repr(e)}
                print(f"[FAILED] {name}: {e!r}")
            save()  # write after every section so nothing is lost

    print("Saved:", OUT_PATH)


if __name__ == "__main__":
    asyncio.run(main())