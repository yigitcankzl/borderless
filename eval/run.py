"""Score answers to eval/questions.jsonl.

  python eval/run.py graph                       # Borderless answers straight from the Relate graph
  python eval/run.py llm -- claude -p             # any CLI that reads a prompt on stdin and prints an answer
  python eval/run.py llm --name gemini -- agy -p {prompt} --model gemini-4-argon-high   # prompt as an argument
  python eval/run.py llm --mcp -- claude -p ...   # same, but the prompt tells the agent to use the Borderless tools
  python eval/run.py llm --jobs 4 ...             # ask 4 questions at a time (LLM modes only)
  python eval/run.py api --model gpt-oss-120b [--mcp]   # an OpenAI-compatible API (EVAL_BASE_URL, EVAL_API_KEY);
                                                  # with --mcp it gets a real borderless-mcp server (eval/agent.py)

Results go to eval/results-<name>.jsonl; a summary line is printed.
"""
import os

os.environ.setdefault("BORDERLESS_DATE", "2026-12-01")  # rules as checked when the questions were written
import argparse
import json
import sys
import shutil
import subprocess
import tempfile
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import relate

from borderless import queries as Q
from borderless.build import STORE

ROOT = Path(__file__).resolve().parent.parent
QUESTIONS = []  # loaded in main() from --questions
HOME = "IST"  # any home airport; entry/transit answers do not depend on it


def graph_answer(db, q):
    if q["kind"] == "team":
        Q.load_team(db, {"name": "eval", "members": [{"name": f"m{i}", "passport": m["passport"], "home": HOME,
                                                      "holds": m["holds"]} for i, m in enumerate(q["members"])]})
        ok = q["country"] in {r["code"] for r in Q.meet(db, "eval")}
        return ("yes" if ok else "no"), Q.blockers(db, "eval")
    Q.load_team(db, {"name": "eval", "members": [{"name": "x", "passport": q["passport"], "home": HOME,
                                                  "holds": q["holds"]}]})
    if q["kind"] == "enter":
        w = Q.why(db, "eval", "x", q["country"])
        ok = w["can_enter"]
        return ("yes" if ok else "no"), w
    refused = Q.blocked_layovers(db, "eval", "x", [q["airport"]])
    return ("no" if refused else "yes"), refused


PROMPT = """Answer the travel question with YES or NO as the first word, then one sentence of reasoning.
{tools}
Question: {question}"""
NO_TOOLS = "Answer from what you know; do not use tools or web search."
MCP_HINT = """
Use the borderless MCP tools instead of memory: describe the people with set_team, using the team name "{team}"
(home airport "IST" is fine), then use why_can_enter (entry), can_transit (a connection at an airport) or
where_can_we_meet (everyone at once)."""


def llm_answer(cmd, q, mcp):
    prompt = PROMPT.format(question=q["question"], tools="" if mcp else NO_TOOLS) + (MCP_HINT.format(team=q["id"]) if mcp else "")
    if "{prompt}" in cmd:  # CLIs that take the prompt as an argument (e.g. `agy -p {prompt}`)
        argv, stdin = [prompt if c == "{prompt}" else c for c in cmd], None
    else:
        argv, stdin = cmd, prompt
    out = subprocess.run(argv, input=stdin, capture_output=True, text=True, timeout=600).stdout.strip()
    first = out.split()[0].strip(".,:*").lower() if out else ""
    return (first if first in ("yes", "no") else "unclear"), out


def first_word(out):
    first = out.split()[0].strip(".,:*!").lower() if out.strip() else ""
    return first if first in ("yes", "no") else "unclear"


def api_answer(model, q, mcp, log):
    import agent  # eval/agent.py; only api mode needs it
    prompt = PROMPT.format(question=q["question"], tools="" if mcp else NO_TOOLS) + (MCP_HINT.format(team=q["id"]) if mcp else "")
    if not mcp:
        out = agent.plain(model, prompt)
        return first_word(out), out
    out, calls = agent.with_mcp(model, prompt, str(log))
    return first_word(out), {"answer": out, "tool_calls": calls}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("mode", choices=["graph", "llm", "api"])
    ap.add_argument("--model", default=None, help="model id for api mode")
    ap.add_argument("--name", default=None)
    ap.add_argument("--questions", default="eval/questions.jsonl")
    ap.add_argument("--mcp", action="store_true")
    ap.add_argument("--resume", action="store_true", help="skip questions already in the results file")
    ap.add_argument("--jobs", type=int, default=1, help="questions in flight at once (llm mode)")
    argv = sys.argv[1:]
    cut = argv.index("--") if "--" in argv else len(argv)
    a = ap.parse_args(argv[:cut])
    a.cmd = argv[cut + 1:]  # everything after `--` is the LLM command
    QUESTIONS.extend(json.loads(line) for line in open(ROOT / a.questions))
    name = a.name or a.mode
    out = ROOT / f"eval/results-{name}.jsonl"
    results = [json.loads(line) for line in open(out)] if a.resume and out.exists() else []
    done = {r["id"] for r in results}
    if not a.resume:
        out.write_text("")
    if a.mode == "graph":
        _tmpdir = tempfile.TemporaryDirectory()  # removed at exit
        tmp = Path(_tmpdir.name) / "eval.rl"  # never write eval teams into the committed store
        shutil.copy(STORE, tmp)
        db = relate.connect(str(tmp))
    lock = threading.Lock()

    def one(q):
        if a.mode == "graph":
            ans, detail = graph_answer(db, q)
        else:
            try:
                if a.mode == "api":
                    ans, detail = api_answer(a.model, q, a.mcp, ROOT / f"eval/mcp-calls-{name}.jsonl")
                else:
                    ans, detail = llm_answer(a.cmd, q, a.mcp)
            except Exception as e:  # timeouts, HTTP errors: recorded as unclear, rerun with --resume
                ans, detail = "unclear", f"error: {e}"
        r = {"id": q["id"], "expected": q["answer"], "got": ans, "correct": ans == q["answer"], "detail": detail}
        with lock:
            results.append(r)
            with open(out, "a") as f:  # one line per answer, so an interrupted run can --resume
                f.write(json.dumps(r, ensure_ascii=False, default=str) + "\n")
            print(f"{'✓' if ans == q['answer'] else '✗'} {q['id']}: {ans} (expected {q['answer']})", flush=True)

    todo = [q for q in QUESTIONS if q["id"] not in done]
    if a.mode == "graph" or a.jobs == 1:  # the graph connection is thread-affine: stay on this thread
        for q in todo:
            one(q)
    else:
        with ThreadPoolExecutor(a.jobs) as ex:
            list(ex.map(one, todo))
    right = sum(r["correct"] for r in results)
    print(f"{name}: {right}/{len(results)} correct")


if __name__ == "__main__":
    main()
