import asyncio
import importlib.metadata
import json
import os
import time
from pathlib import Path

from dotenv import load_dotenv
from moss import MossInference
from moss.inference import InferenceError

START_URL = "https://quotes.toscrape.com"
OUT_DIR = Path(__file__).parent / "task_evidence"

OUTPUT_SCHEMA = {
    "type": "object",
    "properties": {
        "quotes": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "text": {"type": "string"},
                    "author": {"type": "string"},
                },
                "required": ["text", "author"],
            },
        }
    },
    "required": ["quotes"],
}

SENSITIVE = {"live_url", "token", "access_token", "secret", "password", "authorization", "api_key", "key", "project_key"}


def redact(obj):
    """Recursively mask values whose key is a known secret name (repo is public)."""
    if isinstance(obj, dict):
        return {
            k: ("[REDACTED]" if k.lower() in SENSITIVE else redact(v))
            for k, v in obj.items()
        }
    if isinstance(obj, list):
        return [redact(v) for v in obj]
    return obj


async def save_evidence(client: MossInference, task, elapsed: float):
    """Save raw task, trace and files before the 7-day expiry. Never raises."""
    folder = OUT_DIR / task.id
    folder.mkdir(parents=True, exist_ok=True)

    # 1. Raw task first: this is the most important evidence.
    try:
        (folder / "task.json").write_text(
            json.dumps(redact(task.raw), indent=2, default=str), encoding="utf-8"
        )
    except Exception as e:
        print("WARN: could not save task.json:", repr(e))

    # 2. Small summary for the write-up.
    try:
        summary = {
            "task_id": task.id,
            "status": str(task.status),
            "elapsed_seconds": round(elapsed, 1),
            "start_url": START_URL,
            "limits": {"max_runtime_seconds": 120, "max_cost_usd": 0.05},
            "usage_raw": redact((task.raw or {}).get("usage")),
            "structured_output": task.result.output if task.result else None,
            "sdk_version": importlib.metadata.version("moss"),
        }
        (folder / "run_summary.json").write_text(
            json.dumps(summary, indent=2, default=str), encoding="utf-8"
        )
    except Exception as e:
        print("WARN: could not save run_summary.json:", repr(e))

    # 3. Trace.
    try:
        if task.trace_available:
            trace = await client.tasks.trace(task.id)
            (folder / "trace.txt").write_text(
                json.dumps(redact(json.loads(json.dumps(trace, default=lambda o: getattr(o, "__dict__", str(o))))), indent=2),
                encoding="utf-8",
            )
    except Exception as e:
        print("WARN: could not save trace:", repr(e))

    # 4. Output files.
    try:
        listing = await client.tasks.files.list(task.id)
        for item in listing.data:
            content = await client.tasks.files.content(task.id, item.path)
            (folder / Path(item.path).name).write_bytes(content.data)
    except Exception as e:
        print("WARN: could not save files:", repr(e))

    print("Evidence saved to:", folder)


async def main():
    load_dotenv()
    print("Installed moss SDK version:", importlib.metadata.version("moss"))

    async with MossInference(
        os.environ["MOSS_PROJECT_ID"], os.environ["MOSS_PROJECT_KEY"]
    ) as client:
        t0 = time.perf_counter()
        try:
            # model and effort omitted so the gateway uses defaults (moss-balanced, medium)
            task = await client.tasks.run(
                goal=(
                    f"Go to {START_URL}, click the 'inspirational' tag in the right "
                    "sidebar, and extract the first two quotes and their authors."
                ),
                environment={"type": "browser", "start_url": START_URL},
                limits={"max_runtime_seconds": 120, "max_cost_usd": 0.05},
                output_schema=OUTPUT_SCHEMA,
                timeout=300,
            )
        except InferenceError as e:
            print(f"API error: type={e.type} code={e.code} message={e.message}")
            return

        elapsed = time.perf_counter() - t0
        print(f"Elapsed: {elapsed:.1f}s | ID: {task.id} | Status: {task.status}")
        print("Verification:", task.verification)
        print("Usage (SDK object):", task.usage)
        print("Usage (raw):", (task.raw or {}).get("usage"))
        print("Structured output:", task.result.output if task.result else None)
        await save_evidence(client, task, elapsed)


if __name__ == "__main__":
    asyncio.run(main())