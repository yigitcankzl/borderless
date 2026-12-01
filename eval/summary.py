"""Summarise the 200-question runs: accuracy per model, with and without the Borderless MCP tools.

  python eval/summary.py      # prints a Markdown table, writes web/eval.json for the web page

"Wrong yes" = the rules say no but the model said yes (the traveller would be refused at the border or at
boarding). "Wrong no" = the rules say yes but the model said no (a legal option is missed).
"""
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MODELS = ["gpt-oss-120b", "gemma-4-26b", "qwen3.6-35b-a3b"]


def load(name):
    p = ROOT / f"eval/results-{name}.jsonl"
    return [json.loads(line) for line in open(p)] if p.exists() else []


def stats(rows, kinds):
    def acc(k):
        sub = [r for r in rows if kinds[r["id"]] == k]
        return sum(r["correct"] for r in sub), len(sub)
    tools = [r["detail"]["tool_calls"] for r in rows if isinstance(r["detail"], dict) and "tool_calls" in r["detail"]]
    return {"correct": sum(r["correct"] for r in rows), "n": len(rows),
            "transit": acc("transit"), "enter": acc("enter"), "team": acc("team"),
            "wrong_yes": sum(r["expected"] == "no" and r["got"] == "yes" for r in rows),
            "wrong_no": sum(r["expected"] == "yes" and r["got"] == "no" for r in rows),
            "unclear": sum(r["got"] == "unclear" for r in rows),
            "avg_tool_calls": round(sum(map(len, tools)) / len(tools), 1) if tools else None,
            "answers_without_tools": sum(not t for t in tools) if tools else None}


def main():
    kinds = {q["id"]: q["kind"] for q in map(json.loads, open(ROOT / "eval/large.jsonl"))}
    out = {"questions": len(kinds), "graph": stats(load("graph-large"), kinds), "models": []}
    print("| Model | From memory | With Borderless (MCP) | Wrong yes, memory → MCP | Wrong no, memory → MCP | "
          "Tool calls per answer |")
    print("|---|---|---|---|---|---|")
    for m in MODELS:
        a, b = stats(load(f"{m}-large"), kinds), stats(load(f"{m}-mcp-large"), kinds)
        if not a["n"] or not b["n"]:
            continue
        out["models"].append({"model": m, "memory": a, "mcp": b})
        print(f"| {m} | {a['correct']}/{a['n']} | {b['correct']}/{b['n']} | {a['wrong_yes']} → {b['wrong_yes']} | "
              f"{a['wrong_no']} → {b['wrong_no']} | {b['avg_tool_calls']} |")
    g = out["graph"]
    print(f"\nGraph alone (sanity check, same queries as the ground truth): {g['correct']}/{g['n']}")
    old = ROOT / "web/eval.json"
    if old.exists() and "spotcheck" in json.loads(old.read_text()):  # written by eval/spotcheck.py score
        out["spotcheck"] = json.loads(old.read_text())["spotcheck"]
    old.write_text(json.dumps(out, indent=1))


if __name__ == "__main__":
    main()
