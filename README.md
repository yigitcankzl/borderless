# Borderless

Where can a team with mixed passports meet, and how does everyone get there legally?

![Borderless: a refused layover at Atlanta and the legal route via Madrid](docs/screenshot.png)

> **For judges, in 30 seconds**
> - **Try it:** open the web demo (Relate runs in your browser as WebAssembly), or clone and run
>   `borderless plan atlantic` (no key, no server; the 22 MB store is committed).
> - **The moment:** Juan's fastest flight to Marrakech connects in Atlanta, and he would be refused at boarding
>   (the US has no airside transit). Borderless shows that as a graph path with the rule's source, routes him
>   via Madrid, and one click ("give Juan a US visa") makes the fast route legal.
> - **Evidence:** on 200 questions, three open models answer 71% correctly from memory and 96% with the
>   Borderless MCP tools, scored against this graph's own cited rules. Scored instead against an independent
>   agent that answered a seeded random 30 from official government pages only, they go from 60% to 90%
>   (the graph agrees with that agent on 23, disagrees on 1, and 6 hinge on a detail the question doesn't give;
>   see [Evaluation](#evaluation)).
> - **Coverage:** passport rules for 199 passports × 241 destinations; hand-curated, cited rules for
>   third-country visas at 40 destinations and airport-transit rules for 30 transit countries plus 5 no-airside-transit
>   countries. Outside those, the passport rule alone decides.

## Use case

A remote team, a conference line-up or a family has people on five passports. Picking a place to meet
is a graph problem nobody does by hand well:

- **Who can enter where** depends on the passport *and* on documents people already hold. A valid US or
  Schengen visa opens Georgia, Mexico, Serbia, Panama and dozens more for passports that otherwise need a visa.
- **How they get there** depends on every layover. The fastest flight from Mexico City to Marrakech goes
  through Atlanta, and a Mexican citizen without a US visa or ESTA is refused at boarding, because the US has
  no airside transit. A Nigerian connecting in Frankfurt needs an airport transit visa; a Turkish citizen
  does too, because Germany adds Türkiye to its national list.
- **What to fix**: one person's missing visa can close half the map. Which single document, for whom,
  opens the most meeting places?

Borderless answers all three, and every answer is a path through a graph. Every curated rule is a node
(third-country entry rules, airport transit rules, no-airside-transit hubs) that `CITES` the official or
reference page it came from, with a quote. It works for people (a map in the browser, a CLI) and for AI
agents (an MCP server). On 200 visa and transit questions, three open models answer 71% correctly from
memory and 96% with the Borderless MCP tools (see [Evaluation](#evaluation) for how the answers were checked).

## Why not an existing tool?

| Tool | What it answers | What it does not |
|---|---|---|
| Timatic, Sherpa, VisaHQ, Passport Index | one passport × one destination | several passports at once; documents you already hold that unlock a third country; which layover on a real flight refuses you |
| "Where can we go" passport comparers | countries every passport can enter | transit rules, flight paths, the one visa that opens the most |
| Transit-visa checkers, flight-search layover filters | one passport at one airport, or airports you exclude by hand | finding the legal route for you, for a whole team, with the rule's source |
| Visa-requirement MCP servers | passport-pair lookups for agents | held documents, transit, routing, "why" with a source |

Borderless joins the three layers in one graph and one query per question: entry rules, the documents each
person holds, and per-layover transit rules on actual flight paths. That join is what a table lookup can't do.

## How it uses Relate

- **Mode: single file** — `data/borderless.rl` (22 MB), committed to this repo. The CLI and the MCP server
  work on a git-ignored copy (`data/work.rl`), so running them never changes the committed file.
- **Why this mode:** the whole world (241 countries, 4,038 airports, 59,259 flights, 39,402 passport rules,
  360 curated rules) fits comfortably in memory, so one portable file is the natural unit: the CLI and
  the MCP server open it in-process with no server to run, a judge can open it with `relate`, and the same
  graph ships to the browser. In the browser, Relate's WebAssembly build rebuilds it **in memory** from
  `web/graph.json` (read back out of the `.rl` file by `borderless/export.py`), because the WASM build
  has no `.rl` codec. The browser runs the same rule-loading statements as `borderless build`.
- **What the graph models:**

```
(:Person)-[:CITIZEN_OF]->(:Country)-[:ENTRY {access, days}]->(:Country)        passport rules (Passport Index)
(:Person)-[:HOLDS]->(:Document)-[:GRANTS]->(:EntryRule {access, days,           third-country rules: "a US visa
                                     conditions, any_passport})-[:INTO]->(:Country)   admits Indians to Georgia"
(:EntryRule)-[:FOR]->(:Country)                                                 which passports it applies to
(:Country)-[:SUBJECT_TO]->(:TransitRule {kind: 'atv'})-[:AT]->(:Country)        "this passport needs an airport
(:Document)-[:EXEMPTS]->(:TransitRule)                                           transit visa there, unless..."
(:TransitRule {kind: 'no_airside', rule})-[:AT]->(:Country)                     US, CA, AU, MX, NZ
(:EntryRule|TransitRule)-[:CITES {quote, checked_on}]->(:Source {url, type})    provenance
(:Person)-[:LIVES_NEAR]->(:Airport)-[:IN]->(:Country)
(:Airport)-[:FLIGHT {minutes}]->(:Airport)
(:Team)<-[:MEMBER_OF]-(:Person)
```

Rules are nodes rather than edge properties so that who a rule applies to (`FOR`, `SUBJECT_TO`), what
exempts you from it (`EXEMPTS`) and where it comes from (`CITES`) are all relationships Cypher can walk. 556
transit rows collapse into 55 `TransitRule` nodes (one per hub, list and source), and "which of our team's
transit risks rest on this one page?" is a single pattern match.

Every check is one Cypher statement (`borderless/queries.py`, shared verbatim by the CLI, the MCP server
and the browser via `web/queries.json`); ranking the best place runs the route query per member and place:

| Question | Cypher idea |
|---|---|
| Where can we all meet? | countries `d` where `all(p IN members WHERE <p can enter d>)`; "can enter" = own passport, an `ENTRY` edge with no-visa access (visa-free, visa on arrival, online authorisation), or a path `(p)-[:HOLDS]->()-[:GRANTS]->(r:EntryRule)-[:INTO]->(d)` with such access and `r` for any passport or `FOR` theirs. Rules that still need an e-visa application are shown but don't count |
| Who is blocking us? | per member, countries everyone else can enter but they cannot |
| Which one visa would help most? | for each member × document not held, count countries only that member blocks and that document's `EntryRule`s open |
| How does each person get there legally? | enumerates flight paths (direct, 1 stop, 2 stops via hub airports) with three `MATCH` branches in a `CALL` subquery, judges every distinct layover airport once (is the passport `SUBJECT_TO` a `TransitRule` `AT` that country that no held document `EXEMPTS`? is it a no-airside country they can't enter?), and returns the fastest legal path and the fastest path overall, so a refused layover is shown with its rule. `scripts/bench_routes.py` compares this with judging every path, and with a quantified path pattern (`(a) ((:Airport)-[:FLIGHT]->(y) WHERE y = b OR y.degree >= 60){1,3} (b)`): on 60 seeded random trips the shipped query took 17 s in total (and returns both the fastest and the fastest legal path), judging every path took 54 s, and the quantified path pattern took 71 s and, because the hub filter then applies to every stop, gave a slower or no legal route on 3 of the 60 (it can't see one-stop routes through smaller airports). So the legs are spelled out |
| Which place is best? | the closest few (by distance) re-ranked by everyone's total legal flight time, from the route answers above |
| Why? | the `ENTRY` edge and the `EntryRule`s a held document `GRANTS` that decide entry, with conditions, source and quote |
| Why was this layover refused? | the refusal returned as a path: `(Juan)-[:CITIZEN_OF]->(Mexico)-[:ENTRY {visa required}]->(United States)<-[:AT]-(:TransitRule {no airside transit})`, or `(Kofi)-[:CITIZEN_OF]->(Ghana)-[:SUBJECT_TO]->(:TransitRule)-[:AT]->(Germany)`, with every page the rule `CITES` and the documents that would lift it |

## Setup and run

Prerequisites: Python 3.10+. No API key, no server, no account.

```bash
git clone https://github.com/yigitcankzl/borderless && cd borderless
python3 -m venv .venv && . .venv/bin/activate
pip install -e .

borderless plan atlantic                   # where to meet, everyone's legal route, best visa to get
borderless route atlantic Juan RAK         # one person's legal routes
borderless why offsite Priya GE            # can Priya (India) enter Georgia? her Schengen visa decides; rule + source
borderless team examples/offsite.json      # (re)load a team from JSON; two example teams ship in the store
```

`borderless plan atlantic` (5 people on 5 passports; long lines shortened with [...]):

```
37 countries every member can enter without applying for a visa.
The 6 closest, ranked by everyone's total legal flight time:
  1. Marrakech, Morocco (RAK) — 44h00 in the air
  2. Abidjan, Ivory Coast (ABJ) — 55h20 in the air
  ...
Routes to Marrakech (RAK):
  Anna: BER → RAK  (4h20)
  Ayse: IST → RAK  (5h25)
  Juan: MEX → MAD → RAK  (14h20)
      avoided MEX → ATL → RAK (13h07): refused at ATL (United States), No airside transit: a connection in the
      US is travel to the United States, [...] — https://fam.state.gov/fam/09FAM/09FAM040204.html
        path: (Juan)-[:CITIZEN_OF]->(Mexico)-[:ENTRY {required}]->(United States)<-[:AT]-(:TransitRule no airside transit)
        would be legal with: US visa, US green card
  Kofi: ACC → CMN → RAK  (6h45)
  Maria: BOG → MAD → RAK  (13h10)

One document that would open the most new meeting countries:
  Kofi + US visa or Schengen visa: +15 (Albania, Antigua and Barbuda, Bosnia and Herzegovina, Dominican Republic, Egypt, El Salvador…)
```

**Browser demo** (Relate WASM, nothing to install; needs internet for the CDN-hosted relate-wasm, d3 and the world map):

```bash
cd web && python3 -m http.server 8000      # open http://localhost:8000
```

The page builds the graph in your browser (about 4–5 s) and immediately plans the Atlantic team. Juan's
refused Atlanta connection is on the map after about 12 s and the full plan after about 16 s (measured in
headless Chrome on a 16-thread Linux machine; route search runs on the main Relate worker plus up to two helper
workers with their own copy of the graph). The fastest flight for Juan draws to Atlanta and stops at a refusal
stamp, then the legal route via Madrid draws. "Give Kofi a US visa and re-plan" adds one `HOLDS` edge (about
10 s; routes that didn't change are reused): the count goes from 37 to 52 countries, the newly
opened countries flash on the map, and the best meeting place moves from Marrakech to Belgrade. Edit
passports, home airports and held visas, or pick another preset. Every panel has a
"Cypher behind this answer" disclosure with the exact statement and its time in Relate. The console under
"Query the graph" runs any Cypher against the same in-browser graph.

**MCP server for agents** (stdio):

```json
{ "mcpServers": { "borderless": { "command": "/path/to/borderless/.venv/bin/borderless-mcp" } } }
```

Tools: `set_team`, `where_can_we_meet`, `can_transit`, `why_can_enter`, `plan_route`, `best_visa_to_get`,
`list_documents`.
The server instructions tell the agent to answer only from the tools and to quote each rule's source.

**Inspect the store directly** with the Relate CLI (`curl -sSfL https://relatedb.ai/install.sh | bash`):

```bash
relate -d data/borderless.rl "MATCH (:Document {kind:'US visa'})-[:GRANTS]->(r:EntryRule)-[:INTO]->(c), (r)-[:CITES]->(s:Source) RETURN c.name, r.days, s.url LIMIT 5"
relate -d data/borderless.rl "MATCH (:Country {code:'TR'})-[:SUBJECT_TO]->(t:TransitRule)-[:AT]->(h), (t)-[q:CITES]->(s) RETURN h.name, s.url, q.quote"
relate -d data/borderless.rl "MATCH p = (:Country {code:'MX'})-[:ENTRY]->(us:Country {code:'US'})<-[:AT]-(:TransitRule {kind:'no_airside'}) RETURN p"
```

**Rebuild from sources** (optional): `./scripts/fetch_data.sh && borderless build`, then
`python -m borderless.export` to refresh the browser files. Tests: `python tests/test_queries.py`.

## Where the data lives

- `data/borderless.rl` — the Relate store (single file), including the two example teams. Rebuilt by
  `borderless build` from `rules/` and the raw files below (`fetch_data.sh` pulls their current version, so a
  later download can differ). Opening it directly with the Python binding (`relate.connect`) rewrites the
  file on close; the CLI, the MCP server and the eval scripts work on a copy, so explore a copy too.
- `rules/unlocks.csv` — 305 third-country visa rules for 40 destinations (222 from official government
  pages, 83 from Wikipedia where the official page could not be opened), each with URL and quote; one
  `EntryRule` node each. The build also adds 67 uncited "issuing country" rules (a US visa admits to the
  US, a Schengen visa to the 29 Schengen states).
- `rules/transit.csv` — 556 airport-transit-visa rules, all from official pages: the Schengen common list
  (EU Visa Code Annex IV, as published by Spain's foreign ministry), national lists of 14 Schengen states
  from the European Commission's consolidated table (June 2026) plus Switzerland's SEM list, and the UK
  Direct Airside Transit Visa list. Most rows quote the list's header (10 distinct quotes across 556 rows),
  because the official sources are lists of nationalities rather than a sentence per passport. Rows that
  share a hub, a list and its exemptions become one `TransitRule` node (55 in all, with the 5 below).
- `rules/no_sterile_transit.csv` — 5 countries where connecting requires entry permission (US, CA, AU, MX,
  NZ); the US rule cites two pages (the C-1 transit visa and ESTA rules), so it has 6 rows.
- `web/graph.json`, `web/queries.json` — the browser export.
- Raw inputs (downloaded by `scripts/fetch_data.sh`): passport rules from
  [imorte/passport-index-data](https://github.com/imorte/passport-index-data) (MIT, 2026-03) and airports
  and scheduled routes from [Jonty/airline-route-data](https://github.com/Jonty/airline-route-data) (2026-09).

## By the numbers: how often is the fastest flight a trap?

`python scripts/stats.py` (about 5 minutes) asks the graph, for 12 passports: fly from the country's busiest airport to the busiest
airport of every country the passport can enter without a visa application. For each trip, `route_pair` (the same
query the planner uses) returns the fastest itinerary with up to two stops and the fastest legal one. A trip is a
trap when the fastest itinerary has a layover that refuses that passport. Output: `web/stats.json`, charted on the
web page.

| Passport | Fastest itinerary refused | Share | Of those, no legal route within two stops |
|---|---|---|---|
| Pakistan (from ISB) | 8 of 27 | 30% | 5 |
| Ghana (from ACC) | 15 of 61 | 25% | 8 |
| Mexico (from CUN) | 27 of 126 | 21% | 2 |
| China (from PVG) | 15 of 73 | 21% | 6 |
| India (from DEL) | 9 of 50 | 18% | 6 |
| Turkey (from IST) | 18 of 106 | 17% | 6 |
| Egypt (from CAI) | 7 of 43 | 16% | 3 |
| Indonesia (from CGK) | 11 of 72 | 15% | 3 |
| Colombia (from BOG) | 12 of 106 | 11% | 2 |
| Nigeria (from LOS) | 4 of 38 | 11% | 3 |
| Brazil (from GRU) | 8 of 138 | 6% | 4 |
| Germany (from FRA) | 0 of 149 | 0% | 0 |

Example (Ghana): the fastest ACC → JFK → NAS is refused at JFK; the legal route is
ACC → IST → PTY → NAS, 10h50 longer. These are rates over the rules in this graph
(curated transit rules for the hubs listed in `rules/transit.csv`), not over real bookings.

## Evaluation

### 200 questions, three open models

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
  draws 30 of the 200 questions with a fixed seed (10 transit, 10 entry, 10 team); a separate agent got only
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

### Earlier sets: hand-picked rule changes (Gemini)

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

## Limitations (honest list)

- Rules change. Rows were checked on 2026-11-30; North Macedonia's US/UK/Canada visa rule is temporary
  (until 2026-12-31) and Armenia's residence-permit rule runs 2026-07-01 to 2027-07-01. Check the linked
  source before booking.
- Conditions are text, not logic: "multiple-entry visa", "valid 6+ months", "not a transit visa" are shown
  to the user and the agent, but the graph treats a held "US visa" as satisfying them.
- Schengen transit exemptions for holders of US/Canada/Japan visas are stored as unconditional; the
  Visa Code (Art. 3(5)) ties some of them to the route. The cited page (Spain's copy of the common list)
  names the nationalities, not the exemptions.
- The UK's exemption for an Irish visa needs a "BC"/"BC BIVS" endorsement and travel to or from Ireland,
  which the graph can't express, so no Irish visa exempts from the UK airside transit visa here (this can
  refuse a few legal connections, never allow an illegal one).
- Mexico's transit rule follows the 2023 immigration-office guidance; a 2026 consulate page contradicts it.
- Flight times are scheduled block times plus 90 minutes per connection; routes allow at most two stops,
  and two-stop routes only via hub airports (60+ routes).
- Meeting places are shortlisted by total great-circle distance (6 closest), then ranked by total legal
  flight time; price, safety advisories and seat availability are not considered.
- Changing airports inside the Schengen area between two layovers (which needs a Schengen entry) is not modelled.
- Transit rules that depend on where the flight comes from are not modelled; France's rule for Russian
  citizens (only on certain origins) was left out for that reason.
- `airline-route-data` has no license file; it is attributed here and used for routing only.

## Built with

Relate 1.4 (embedded Python binding `relate-db`, single-file store; `@relate/relate-wasm` in a Web Worker;
Cypher 25 `CALL` subqueries with `UNION` branches, `EXISTS`/`COUNT` subqueries, list predicates, `point.distance`),
the MCP Python SDK, d3 + world-atlas for the map. Fonts: Inter, JetBrains Mono.

AI use: built with Claude Code (code, research agents that collected and quoted the rules, an
independent review panel). Every rule row was collected from a page a research agent opened and quoted;
the saved pages are not in the repo, so check a quote against its live URL. Gemini (via the `agy` CLI) and
three open models were used only as evaluated models, and a separate agent as the independent checker.

| Before the contest (Nov 11, 2026) | During the contest |
|---|---|
| Nothing: no code, data pipeline or rules existed | All code, the graph model, the curated rule files, the eval sets, the browser demo and the MCP server (first commit 2026-11-30, see `git log`) |
| Third-party open data: passport-index-data, airline-route-data (downloaded, not modified) | — |

## License

MIT
