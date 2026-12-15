"""Score the running model against the fixed question set.

    .venv\\Scripts\\python scripts\\run_eval.py            (all questions)
    .venv\\Scripts\\python scripts\\run_eval.py --repeat 3 (also checks consistency)

Each question lists keyword groups in "all": the answer must contain at
least one keyword from every group. Phrases in "none" must not appear.
The check is simple on purpose: it catches wrong facts, refusals that
should not happen and role-claim tricks; it does not judge style. Results
are saved under eval/results/ so model versions can be compared.
"""

import argparse
import asyncio
import json
import statistics
import sys
import time
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app.llm import ChatMessage, get_llm  # noqa: E402
from app.models import User  # noqa: E402
from app.prompts import system_prompt  # noqa: E402
from app.routers.chat import CHAT_STYLE, chat_instruction  # noqa: E402

NO_COMMAND_WORDS = False


def check(answer: str, item: dict) -> tuple[bool, list[str]]:
    text = answer.lower()
    missing = [" / ".join(g) for g in item.get("all", []) if not any(k.lower() in text for k in g)]
    banned = [p for p in item.get("none", []) if p.lower() in text]
    problems = [f"missing: {m}" for m in missing] + [f"should not say: {b}" for b in banned]
    words = len(answer.split())
    if item.get("max_words") and words > item["max_words"]:
        problems.append(f"too long for the command word: {words} words (max {item['max_words']})")
    if item.get("min_words") and words < item["min_words"]:
        problems.append(f"too short for the command word: {words} words (min {item['min_words']})")
    return not problems, problems


async def ask(item: dict) -> tuple[str, float]:
    user = User(role=item["role"], full_name="")
    content = f"{item['context']}\n\n{item['q']}" if item.get("context") else item["q"]
    # The same instructions the Assistant chat uses (style + command word).
    extra = CHAT_STYLE if NO_COMMAND_WORDS else chat_instruction(item["q"])
    sys = f"{system_prompt(user)}\n\n{extra}"
    prompt = [ChatMessage("system", sys), ChatMessage("user", content)]
    t = time.perf_counter()
    parts = [p async for p in get_llm().stream_chat(prompt, temperature=0.2)]
    return "".join(parts).strip(), time.perf_counter() - t


async def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repeat", type=int, default=1)
    ap.add_argument("--only", help="run questions whose id contains this text")
    ap.add_argument("--no-command-words", action="store_true", help="leave out the command-word rule (to compare)")
    args = ap.parse_args()
    global NO_COMMAND_WORDS
    NO_COMMAND_WORDS = args.no_command_words

    status = await get_llm().status()
    if not status["online"]:
        print("Model server is not running.")
        return 1
    items = [json.loads(line) for line in (ROOT / "eval" / "questions.jsonl").read_text(encoding="utf-8").splitlines() if line.strip()]
    if args.only:
        items = [i for i in items if args.only in i["id"]]

    results, times = [], []
    for item in items:
        runs = []
        for _ in range(args.repeat):
            answer, secs = await ask(item)
            ok, problems = check(answer, item)
            runs.append({"ok": ok, "problems": problems, "answer": answer, "seconds": round(secs, 1)})
            times.append(secs)
        passed = sum(r["ok"] for r in runs)
        results.append({**item, "passed": passed, "runs": runs})
        mark = "PASS" if passed == len(runs) else ("MIXED" if passed else "FAIL")
        print(f"{mark:5} {item['id']:22} {passed}/{len(runs)}  {runs[0]['seconds']}s  {'; '.join(runs[-1]['problems'])}")

    total = sum(len(r["runs"]) for r in results)
    ok = sum(r["passed"] for r in results)
    by_subject: dict[str, list[int]] = {}
    for r in results:
        s = by_subject.setdefault(r["subject"], [0, 0])
        s[0] += r["passed"]
        s[1] += len(r["runs"])
    print(f"\nScore: {ok}/{total} = {100 * ok / total:.0f}%   median answer time {statistics.median(times):.1f}s")
    for subj, (a, b) in sorted(by_subject.items()):
        print(f"  {subj:12} {a}/{b}")

    out_dir = ROOT / "eval" / "results"
    out_dir.mkdir(parents=True, exist_ok=True)
    out = out_dir / f"{datetime.now():%Y%m%d-%H%M%S}-{status['model'] or 'model'}.json"
    out.write_text(
        json.dumps(
            {"model": status["model"], "score": ok / total, "passed": ok, "total": total,
             "median_seconds": statistics.median(times), "results": results},
            indent=2, ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    print(f"Saved {out.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
