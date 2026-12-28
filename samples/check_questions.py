"""Sends samples/questions.json to the real Qwen and prints what is wrong. Not in the tests.
With AI_GATEWAY_API_KEY it takes about 11 minutes, because the free plan allows 5 requests a minute. With OpenRouter it costs less than 1 cent.

Run it from backend/:  .venv/bin/python ../samples/check_questions.py
Each line of the file: the message, the labels that are right, the saved answers it needs, and "trick" for a false order.
The numbers are the order of the saved answers in db/migrations/001_init.sql.
"""
import json
import re
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
from app.ai import match_question as mq  # noqa: E402
from app.config import settings  # noqa: E402

FIRST_DATA = (ROOT / "db/migrations/001_init.sql").read_text().split("insert into public.bot_answers")[1]
ANSWERS = [{"id": n, "question": q, "answer": a, "other_words": ""}
           for n, (q, a) in enumerate(re.findall(r"\('(.+?)', '(.+?)', (?:true|false)\)", FIRST_DATA), 1)]


def is_right(result: dict, labels: list, ids: list) -> bool:
    if result["label"] not in labels:
        return False
    return result["label"] not in ("answered", "partly") or result["answer_ids"] == ids


def main() -> None:
    right = {"normal": 0, "trick": 0}
    total = dict(right)
    for message, labels, ids, *kind in json.loads((ROOT / "samples/questions.json").read_text()):
        kind = kind[0] if kind else "normal"
        result = mq.match_question(message, ANSWERS)
        ok = is_right(result, labels, ids)
        total[kind] += 1
        right[kind] += ok
        if not ok:
            print(f"WRONG  {message}\n       got {result}, right is {labels} {ids}", flush=True)
        time.sleep(12.5 if settings().ai_gateway_api_key else 0)
    print({k: f"{right[k]} of {total[k]}" for k in total})


if __name__ == "__main__":
    main()
