# Evaluation, in full

The summary is in the [main README](../README.md#evaluation). Commands below run from the repo root.

## 200 questions, three open models

`eval/make_large.py` samples 200 yes/no questions (fixed seed) from the officially sourced rule rows: 80 transit
("can this passport connect airside at this hub, holding this document?"), 80 entry where the passport alone is
not enough and the one held document decides, and 40 whole-team questions. Each category is half yes, half no.
The expected answer is computed through the graph and lists the rules it rests on. Each model answers twice:
from memory, and as an agent with a real `borderless-mcp` server (stdio, its own copy of the store) as its tools
(`eval/agent.py`). Every answer is in `eval/results-*.jsonl`, every tool call in `eval/mcp-calls-*.jsonl`.

| Model | From memory | With Borderless (MCP) | Wrong yes, memory → MCP | Wrong no, memory → MCP | Tool calls per answer |
|---|---|---|---|---|---|
| gpt-oss-120b | 134/200 | 184/200 | 13 → 14 | 52 → 1 | 3.3 |
| gemma-4-26b | 131/200 | 195/200 | 27 → 0 | 42 → 3 | 2.9 |
| qwen3.6-35b-a3b | 160/200 | 198/200 | 7 → 0 | 33 → 1 | 3.2 |

- From memory the models mostly err on the side of "no": they would tell a traveller a trip is impossible when
  the rules allow it (a missed option), and some say yes to connections that refuse them at boarding.
- With the tools, every answer that came back used at least one tool call. One Qwen run crashed inside the
  MCP client (`TaskGroup` error); it is scored as wrong.
- What is left: gpt-oss-120b sometimes starts with "YES" and then says the connection is refused (counted as
  wrong, as scored), which is most of its wrong yeses.
- **Independent check, scored against official pages instead of the graph.** The expected answers above come
  from this graph's rules, so measuring tool use against them is partly circular. `eval/spotcheck.py sample`
  draws 30 of the 200 questions with the question set's own seed (20261201, drawn once; a plain random sample, not
  stratified, that happens to hold 10 transit, 10 entry and 10 team questions); a separate agent got only
  the question text (no graph, no repo, no expected answer) and answered each from official government pages,
  recording the page and a quote (`eval/spotcheck-answers.jsonl`). `eval/spotcheck.py score` then compares:

  | | Agrees with graph | Disagrees | Unsure |
  |---|---|---|---|
  | Independent answers (30) | 23 | 1 | 6 |

  | Model, scored on the 24 the checker could settle | From memory | With Borderless (MCP) |
  |---|---|---|
  | gpt-oss-120b | 12/24 | 20/24 |
  | gemma-4-26b | 13/24 | 23/24 |
  | qwen3.6-35b-a3b | 18/24 | 22/24 |

  The disagreement: a Serbian with a US green card entering the Bahamas. Our rule comes from the Bahamas
  tourism ministry's entry page ("a Bahamas visa [is] required for U.S. resident non-citizens wishing to stay
  longer than 30 days"); the checker used the Department of Immigration's page, which lists Serbia as
  visa-required and does not mention green cards. The two official pages conflict; we kept the rule and say
  so here. The 6 unsure all turn on a detail the question doesn't give (a multiple-entry visa for Curaçao,
  Belize and Georgia; Jamaica's port-of-entry visa for Moldovans; Dubai vs federal UAE pages for Indians
  with a UK visa).
- **An earlier check, and what it caught.** A first independent check (30 questions from an earlier version
  of the question set) came right after we had switched the UAE's document-based entry to "e-visa" on the
  strength of the ICP page. It answered "yes, visa on arrival" on the three UAE questions, which disagreed
  with the graph at that point. MOFA's announcement backed the checker, so we switched the rule back to visa
  on arrival with condition text that names both pages, rebuilt and reran everything. We first reported that
  check as "28 agree, 0 disagree" after the fix, which hid the three disagreements; the new check above
  replaces it, on the final question set.
- **The eval found a bug in our data.** In the first run, Qwen kept answering "no" for the UAE's document-based
  entry, because our rule's condition text said "apply online before travel". The official sources say both:
  MOFA announces a visa on arrival, and ICP also offers it online in advance. We rewrote the condition to say
  that, rebuilt the store, regenerated the questions and reran every model.
- The question mix is uneven (Türkiye, Peru and the UAE are 58% of the entry questions' destinations; India
  and China about half the passports), and the MCP prompt names the tools to use. 103 of the 200 have no
  source URL attached: answers that rest on a rule being absent (no transit visa listed) or on the Passport
  Index data for team members.
- The model runs were made before curated rules became nodes (`EntryRule`, `TransitRule`, `Source`). The
  tools give the same answers on the new model (503 query outputs compared before and after, all equal, and
  `eval/run.py graph` still scores 200/200); they now also return the refusal path and its sources.
- Caveat: the ground truth is the rules in this graph, sampled from official sources and checked on 2026-11-30
  (UAE on 2026-12-01). The eval measures whether an agent gets those rules right, not whether they are current
  on the day you read this. Models ran at temperature 0 through an OpenAI-compatible API; set `EVAL_BASE_URL`
  and `EVAL_API_KEY` (see `.env.example`) for any provider that serves them, or a local vLLM/Ollama.

```bash
export EVAL_BASE_URL=https://your-openai-compatible-endpoint/v1 EVAL_API_KEY=...
python eval/run.py api --model gpt-oss-120b --questions eval/large.jsonl --name gpt-oss-120b-large --jobs 8
python eval/run.py api --model gpt-oss-120b --mcp --questions eval/large.jsonl --name gpt-oss-120b-mcp-large --jobs 8
python eval/summary.py
```

## Earlier sets: hand-picked rule changes (Gemini)

Two yes/no question sets, each answer tied to an official rule (`eval/make_questions.py`, `eval/make_hard.py`):

- **Easy (26):** well-known rules. "A Nigerian citizen holds a valid US visa and no other visas. Can they
  enter Georgia without applying for a visa?" "Can a Mexican citizen with no US visa or ESTA connect at ATL?"
- **Hard (20):** rules that changed in 2025–2026 (Germany and Spain dropped India from their airport
  transit lists; the UK added Botswana, Nepal, Nicaragua, Saint Lucia and Trinidad and Tobago; Belgium added
  Burundi from 2026-08-01; Spain added Nepal and Russia; Armenia opened to US/EU/GCC residence-permit
  holders from 2026-07-01), plus whole-team questions where every member must qualify.

| Answerer | Easy | Hard |
|---|---|---|
| Gemini 4 Argon, no tools | 25/26 | **14/20** |
| Gemini 4 Argon + Borderless MCP | not run | **20/20** |
| Borderless graph alone (sanity check: same rules as the ground truth) | 26/26 | 20/20 |

What this shows, honestly: a strong model already knows the stable rules (25/26). It fails on what changed
recently, in both directions. It told an Indian traveller they need a German transit visa they no longer
need, and told Nepali, Nicaraguan and Burundian travellers they can connect where they would now be refused
at boarding. With the Borderless tools the same model answered every hard question correctly, and each
answer carries the rule's source. Every answer, with the model's reasoning, is in `eval/results-*.jsonl`.
Caveats: 20 questions and one model; the hard set was chosen from rules we know changed; this MCP run's
tool calls were not logged (the 200-question runs above log them), and its prompt did not forbid web search. The
"graph alone" row is a consistency check, not evidence: its ground truth is the same cited rules.

Reproduce:

```bash
python eval/run.py graph --questions eval/hard.jsonl --name graph-hard
python eval/run.py llm --name gemini-hard --questions eval/hard.jsonl -- agy -p {prompt} --model gemini-4-argon-high
# with tools: register `borderless-mcp` in your agent, then add --mcp (the prompt tells it to use the tools)
python eval/run.py llm --mcp --name gemini-borderless-hard --questions eval/hard.jsonl -- agy -p {prompt} --model gemini-4-argon-high
```

Any CLI that prints an answer works in place of `agy` (`{prompt}` is replaced by the question, otherwise
the prompt goes to stdin). Bring your own model access; nothing in the core project needs a key.

