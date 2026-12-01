"""Independent check of the eval's expected answers against official sources.

  python eval/spotcheck.py sample   # writes eval/spotcheck-questions.jsonl: 30 random questions, text only
  python eval/spotcheck.py score    # compares eval/spotcheck-answers.jsonl with the graph and with the models

The checker gets only the question text (no expected answer, no graph, no repo) and answers each one from
official government pages, recording the page it used. `score` then reports how often the graph agrees with
the checker, and scores every model run against the checker's answers instead of the graph's.
"""
import json
import random
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SEED, N = 20261201, 30
MODELS = ["gpt-oss-120b", "gemma-4-26b", "qwen3.6-35b-a3b"]


def load(p):
    return [json.loads(line) for line in open(ROOT / p)]


def sample():
    qs = load("eval/large.jsonl")
    pick = random.Random(SEED).sample(qs, N)
    with open(ROOT / "eval/spotcheck-questions.jsonl", "w") as f:
        for q in pick:
            f.write(json.dumps({"id": q["id"], "question": q["question"]}) + "\n")
    print(f"wrote {N} questions (seed {SEED})")


def score():
    graph = {q["id"]: q["answer"] for q in load("eval/large.jsonl")}
    picked = [q["id"] for q in load("eval/spotcheck-questions.jsonl")]
    ind = {a["id"]: a["independent_answer"] for a in load("eval/spotcheck-answers.jsonl")}
    assert sorted(ind) == sorted(picked), "answers must cover exactly the sampled questions"
    sure = [i for i in picked if ind[i] in ("yes", "no")]
    agree = [i for i in sure if ind[i] == graph[i]]
    out = {"n": len(picked), "seed": SEED, "agree": len(agree), "disagree": len(sure) - len(agree),
           "unsure": len(picked) - len(sure), "disagreements": [i for i in sure if ind[i] != graph[i]],
           "models": []}
    print(f"graph vs independent: {out['agree']} agree, {out['disagree']} disagree, {out['unsure']} unsure "
          f"(of {len(picked)})")
    print("\nScored against the independent answers only (graph not used):")
    print(f"| Model | From memory | With Borderless (MCP) |\n|---|---|---|")
    for m in MODELS:
        row = {"model": m}
        for mode, f in (("memory", f"eval/results-{m}-large.jsonl"), ("mcp", f"eval/results-{m}-mcp-large.jsonl")):
            got = {r["id"]: r["got"] for r in load(f)}
            row[mode] = sum(got[i] == ind[i] for i in sure)
        out["models"].append(row)
        print(f"| {m} | {row['memory']}/{len(sure)} | {row['mcp']}/{len(sure)} |")
    ev = json.loads((ROOT / "web/eval.json").read_text())
    ev["spotcheck"] = out
    (ROOT / "web/eval.json").write_text(json.dumps(ev, indent=1))


if __name__ == "__main__":
    {"sample": sample, "score": score}[sys.argv[1]]()
