"""An OpenAI-compatible chat model as the eval subject, with or without the Borderless MCP server as its tools.

Used by `eval/run.py api --model <id> [--mcp]`. Reads EVAL_BASE_URL and EVAL_API_KEY from the environment
(never from the repo). With --mcp the model talks to a real `borderless-mcp` stdio server (its own throwaway
copy of the store) and every tool call is logged.
"""
import asyncio
import json
import os
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

SERVER = str(Path(sys.executable).with_name("borderless-mcp"))


def chat(model, messages, tools=None):
    body = {"model": model, "messages": messages, "temperature": 0}
    if tools:
        body["tools"] = tools
    req = urllib.request.Request(
        os.environ["EVAL_BASE_URL"].rstrip("/") + "/chat/completions", data=json.dumps(body).encode(),
        headers={"Authorization": "Bearer " + os.environ["EVAL_API_KEY"], "Content-Type": "application/json"})
    for attempt in range(4):  # ponytail: plain retry on rate limits / 5xx, no backoff library
        try:
            with urllib.request.urlopen(req, timeout=300) as r:
                return json.load(r)["choices"][0]["message"]
        except urllib.error.HTTPError as e:
            if e.code not in (429, 500, 502, 503, 504) or attempt == 3:
                raise
            time.sleep(5 * (attempt + 1))


def plain(model, prompt):
    return chat(model, [{"role": "user", "content": prompt}]).get("content") or ""


async def _with_mcp(model, prompt, log, max_turns=12):
    env = {k: v for k, v in os.environ.items() if k != "EVAL_API_KEY"}
    env.update(BORDERLESS_STORE="private", BORDERLESS_LOG=log)
    async with stdio_client(StdioServerParameters(command=SERVER, env=env)) as (r, w), ClientSession(r, w) as s:
        init = await s.initialize()
        tools = [{"type": "function", "function": {"name": t.name, "description": t.description or "",
                                                   "parameters": t.input_schema}}
                 for t in (await s.list_tools()).tools]
        msgs = [{"role": "system", "content": init.instructions or ""}, {"role": "user", "content": prompt}]
        calls = []
        for _ in range(max_turns):
            m = await asyncio.to_thread(chat, model, msgs, tools)
            msgs.append({k: v for k, v in m.items() if v is not None})
            if not m.get("tool_calls"):
                return m.get("content") or "", calls
            for tc in m["tool_calls"]:
                name = tc["function"]["name"]
                try:
                    args = json.loads(tc["function"]["arguments"] or "{}")
                    res = await s.call_tool(name, args)
                    text = "\n".join(getattr(c, "text", "") for c in res.content)
                except Exception as e:  # a bad call goes back to the model, like any MCP client would
                    args, text = tc["function"]["arguments"], f"error: {e}"
                calls.append({"tool": name, "args": args})
                msgs.append({"role": "tool", "tool_call_id": tc["id"], "content": text})
        return "", calls


def with_mcp(model, prompt, log):
    return asyncio.run(_with_mcp(model, prompt, log))
