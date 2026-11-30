# Borderless — Plan
Deadline: Dec 12, 2026 05:00 Istanbul (= Dec 11 18:00 PST). Brief: `../BRIEF.md`. Ideas log: `../IDEAS.md`.

## Pitch
A team with mixed passports wants to meet. Borderless finds the cities everyone can legally enter
(counting the visas and residence permits people already hold), plans each person's flight route
around transit-visa traps, and tells you which single new visa would unlock the most meeting places.
Every answer is a graph path with an official source on each rule edge.

## Graph model (one Relate store, `data/borderless.rl`)
- `(:Person {name})-[:HAS_PASSPORT]->(:Country)`; `(:Person)-[:HOLDS]->(:Document {kind})` (US visa, Schengen C multi, UK visa, residence permits…)
- `(:Country)-[:ENTRY {req, days}]->(:Country)` — passport rules (imorte/passport-index-data, MIT, 2026-03)
- `(:Document)-[:UNLOCKS {days, conditions, source_url, quote, checked}]->(:Country)` — third-country visa rules (curated, cited)
- `(:Country)-[:TRANSIT_VISA {scope, source_url}]->(:Country)` — nationality needs a transit visa at that country's airports (Schengen ATV Annex IV + national lists, UK DATV, no-sterile-transit countries: US, CA…)
- `(:Airport {iata, lat, lon})-[:IN]->(:Country)`, `(:Airport)-[:FLIGHT {minutes, km}]->(:Airport)` — Jonty/airline-route-data (weekly, 2026-09)

## Core queries (Cypher 25, verified on relate-db 1.4.0: SHORTEST, quantified path patterns)
1. **meet** — cities every member can enter (passport rule OR held-document unlock), ranked by total travel time.
2. **route** — per person, `SHORTEST` flight path whose intermediate airports never require a transit visa for that person.
3. **unlock** — which one document, given to which member, adds the most meeting countries.
4. **why** — explain any verdict as the path + source quotes.

## Surfaces
- CLI (`borderless meet|route|unlock|why`), Python, works with no API key.
- Browser demo (Relate WASM + map), no install — GitHub Pages.
- MCP for agents ("plan our offsite") + optional LLM chat (judge's own key, `.env.example`).

## Proof
Eval set of ~30 real questions with ground truth from official sources: plain LLM vs Borderless. LLM on a free tier only.

## Schedule
| Day | Date | Work |
|---|---|---|
| 1 | Nov 30–Dec 1 | repo, data ingest, graph build, meet/route/unlock in CLI |
| 2–3 | Dec 2–3 | curate UNLOCKS + TRANSIT_VISA rules with sources; tests |
| 4–5 | Dec 4–5 | browser demo (WASM + map), scenario editor |
| 6 | Dec 6 | MCP + agent skill; eval |
| 7–8 | Dec 7–8 | README per template, judge-panel review, fixes |
| 9–10 | Dec 9–10 | video ≤2 min, Devpost submission, GitHub topics |
| 11 | Dec 11 | buffer — submit before 05:00 Dec 12 TR |

## Constraints
- Zero cost: open data, free LLM tier only.
- Disclose data dates; "informational, check official sources" banner.
- Repo public at submission with topics `relate`, `relate-neo4j-hackathon`, `relatedb`; commit the store.
- Route data license unclear (Jonty/airline-route-data has no LICENSE) — attribute; OpenFlights (ODbL) as fallback.
