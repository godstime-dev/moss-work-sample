import asyncio
import json
import os
from datetime import datetime, timezone
from importlib.metadata import version
from pathlib import Path

import openai
from dotenv import load_dotenv
from openai import APIStatusError, OpenAI
from moss import MossInference

load_dotenv()
PID, PKEY = os.environ["MOSS_PROJECT_ID"], os.environ["MOSS_PROJECT_KEY"]

BASE_URL = "https://inference.moss.dev/v1"  # documented base URL (not moss.dev)
INSTRUCTIONS = "You are the support agent for Acme."
QUESTION = "Do you ship to Canada?"

OUT_DIR = Path(__file__).parent / "results"
OUT_DIR.mkdir(parents=True, exist_ok=True)


def check(text: str) -> dict:
    """Record the reply and whether it carries the fact stored in the 'faq' index."""
    t = text.lower()
    grounded = "business days" in t and "5" in t and "7" in t
    return {"output_text": text, "mentions_5_to_7_business_days": grounded}


def run_openai_sdk_case() -> dict:
    """Official OpenAI SDK pointed at Moss, with the X-Moss-Indexes header."""
    client = OpenAI(base_url=BASE_URL, api_key=f"{PID}:{PKEY}")
    try:
        raw = client.responses.with_raw_response.create(
            model="moss/fastlane-1",
            instructions=INSTRUCTIONS,
            input=QUESTION,
            extra_headers={"X-Moss-Indexes": "faq"},
        )
    except APIStatusError as e:
        return {
            "status": e.status_code,
            "content_type": e.response.headers.get("content-type"),
            "body_preview": e.response.text[:300],
        }
    parsed = raw.parse()
    return {"status": raw.status_code, "url": str(raw.url), **check(parsed.output_text)}


async def main():
    results = {
        "meta": {
            "run_at_utc": datetime.now(timezone.utc).isoformat(),
            "moss_version": version("moss"),
            "openai_version": openai.__version__,
            "base_url": BASE_URL,
            "question": QUESTION,
            "note": "Requires the 'faq' index to exist (Quickstart step 5).",
        }
    }

    async with MossInference(PID, PKEY) as inf:
        # 1. Ungrounded moss/fastlane-1 (expect a generic reply)
        r1 = await inf.responses.create(instructions=INSTRUCTIONS, input=QUESTION)
        results["ungrounded_fastlane"] = check(r1.output_text)

        # 2. Grounded moss/fastlane-1
        r2 = await inf.responses.create(
            instructions=INSTRUCTIONS, input=QUESTION, indexes=["faq"]
        )
        results["grounded_fastlane"] = check(r2.output_text)

        # 3. Grounded vendor model, same retrieval parameters
        r3 = await inf.responses.create(
            model="anthropic/claude-haiku-5.5",
            instructions=INSTRUCTIONS,
            input=QUESTION,
            indexes=["faq"],
        )
        results["grounded_claude_haiku"] = check(r3.output_text)

    # 4. Official OpenAI SDK + X-Moss-Indexes header (runs off the event loop)
    results["openai_sdk_grounded"] = await asyncio.to_thread(run_openai_sdk_case)

    out_path = OUT_DIR / "grounding_results.json"
    out_path.write_text(json.dumps(results, indent=2), encoding="utf-8")
    print("Saved:", out_path)
    print(json.dumps(results, indent=2))


if __name__ == "__main__":
    asyncio.run(main())