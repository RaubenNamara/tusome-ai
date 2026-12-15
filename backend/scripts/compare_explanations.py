"""Explain the same eNote pages with two model servers and write the answers side by side.

    .venv\\Scripts\\python scripts\\compare_explanations.py --a http://127.0.0.1:8091 --b http://127.0.0.1:8092 --pages 10

Reads Tusome read-only (TUSOME_DB_URL). Nothing is saved for learners: the report goes to
eval/results/compare-<time>.md (and .json) for a person to read and judge.
"""

import argparse
import asyncio
import json
import random
import statistics
import sys
import time
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app.ai import page_cache  # noqa: E402
from app.config import get_settings  # noqa: E402
from app.integrations.tusome import connect  # noqa: E402
from app.llm import OpenAICompatibleLLM  # noqa: E402
from scripts.prepare_explanations import explain  # noqa: E402


async def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--a", default="http://127.0.0.1:8091", help="first model server")
    ap.add_argument("--b", default="http://127.0.0.1:8092", help="second model server")
    ap.add_argument("--a-name", default="A")
    ap.add_argument("--b-name", default="B")
    ap.add_argument("--pages", type=int, default=10)
    ap.add_argument("--seed", type=int, default=7)
    args = ap.parse_args()

    s = get_settings()
    conn = connect(s.tusome_db_url)
    try:
        pages = [p for p in page_cache.all_pages(conn) if len(page_cache._words(p.text)) >= 25]
    finally:
        conn.close()
    # One page per eNote, chosen at random but the same every run (--seed)
    by_topic: dict[int, list] = {}
    for p in pages:
        by_topic.setdefault(p.topic_id, []).append(p)
    rnd = random.Random(args.seed)
    picked = [rnd.choice(v) for _, v in sorted(by_topic.items())]
    rnd.shuffle(picked)
    picked = picked[: args.pages]

    models = {
        args.a_name: OpenAICompatibleLLM(args.a, s.llm_model_name, 900.0, s.llm_max_tokens),
        args.b_name: OpenAICompatibleLLM(args.b, s.llm_model_name, 900.0, s.llm_max_tokens),
    }
    rows = []
    for page in picked:
        row = {"page_id": page.page_id, "title": page.title, "page": page.number, "text": page.text[:1500]}
        for name, llm in models.items():
            t0 = time.time()
            answer = await explain("student", page, llm)
            row[name] = {"answer": answer, "seconds": round(time.time() - t0, 1), "chars": len(answer)}
        rows.append(row)
        print(f"page {page.page_id}: " + ", ".join(f"{n} {row[n]['seconds']}s" for n in models))

    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    out = ROOT / "eval" / "results" / f"compare-{stamp}"
    out.with_suffix(".json").write_text(json.dumps(rows, indent=1, ensure_ascii=False), encoding="utf-8")
    lines = [f"# Page explanations: {args.a_name} vs {args.b_name}", ""]
    for n in models:
        secs = [r[n]["seconds"] for r in rows]
        chars = [r[n]["chars"] for r in rows]
        lines.append(f"- **{n}**: median {statistics.median(secs)} s per page, median {statistics.median(chars)} characters")
    for r in rows:
        lines += ["", f"## {r['title']} (page {r['page']}, id {r['page_id']})", "", "Page text (start):", "",
                  "> " + r["text"][:600].replace("\n", "\n> ")]
        for n in models:
            lines += ["", f"**{n}** ({r[n]['seconds']} s):", "", r[n]["answer"]]
    out.with_suffix(".md").write_text("\n".join(lines), encoding="utf-8")
    print(f"Saved {out.with_suffix('.md')}")
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
