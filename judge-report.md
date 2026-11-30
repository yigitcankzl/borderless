# Judge report — 2026-12-01

Four independent reviewers (rubric panel, competitor scan, wow critic, first-time judge walkthrough), read-only.

## Scores
| Criterion (weight) | Score /10 | Why | Biggest fix |
|---|---|---|---|
| Relate & connected context (30) | 7 | Real traversals (CITIZEN_OF→ENTRY, HOLDS→UNLOCKS, TRANSIT_VISA per layover) in one statement, shared by CLI/MCP/browser. But README claims "quantified path patterns" that the routing does not use (hand-written 1/2/3-hop UNION + hub filter); browser rebuilds from JSON instead of the `.rl`. | Make routing visibly graph-native (or drop the claim); show the blocking edge as a path, not only a stamp |
| Functionality (25) | 7 | Every README command runs; 27→43 and MEX→ATL refusal verified. Bug: UNLOCKS with `access='evisa'` counts as "no visa needed". Committed store holds a stale 8-person team, so README output doesn't match a fresh run. | Fix the evisa bug, recommit a clean store, regenerate output |
| Usefulness (20) | 6 | Real problem; "one visa away" is actionable. Default demo ranks Tehran #1 by summed great-circle km — a planner would discard it. | Rank by legal route time; lead with the transit trap |
| Documentation & reproducibility (15) | 7 | Template followed, mode+why, Cypher table, honest limitations. Repo is private (clone 404); sample output mismatch; PLAN.md stale; egg-info committed; CLI writes into committed store. | Public repo + hosted demo; fix mismatches |
| Creativity (10) | 7 | Outside the crowded clusters; refused-layover stamp with quote is fresh. "Where can our passports all go" exists elsewhere (Travel Buddy, VoyageMaster). | Lead with transit-aware routing + held-visa unlocks + "as of date" |

Weighted: ≈ 68/100.

## Estimated standing & win probability
~119+ entries, 3 prizes. Today ≈ 6th–10th (competitor scan). Top entries (Groundwork, UNLOCK, Crosswalk, Witness, Prometheus) all have a hosted demo and/or video, larger evidence (703 held-out cases, live hourly data, 569 tests, CI). With the fixes below: plausible top 5; 1st requires beating Groundwork/UNLOCK on evidence. Assumption: judges weight the README + video + hosted demo heavily (forum: "video/demo link plus README is what judges rely on").

## Mocks, stubs, unbacked claims
| Claim / location | Reality (file:line) | Fix or remove |
|---|---|---|
| "without applying for a visa" (meet/unlock) | `_CAN_ENTER` UNLOCKS branch has no `access IN $ok` (queries.py:13-15); 21 evisa rows count as entry (e.g. IN+Schengen → TR, KW); eval/run.py repeats it | Add the access filter; re-export; re-run eval |
| "Cypher 25 quantified path patterns" (README Built with) | Not used in routing (queries.py UNION branches) | Remove or use QPP |
| Sample output "Tehran 36,182 km" | Fresh run gives 28,914 km; store has stale 8-member `offsite` team | Reload 6-member team, recommit store, paste real output |
| "every rule edge carries source URL and quote" | 39,402 ENTRY edges (passport-index) have no source; 84 UNLOCKS rows are Wikipedia | "every curated rule edge" |
| Schengen common list cites "EU Visa Code Annex IV" | All 336 rows cite a Spanish consulate PDF | Cite as listed, or add Annex IV |
| Browser "nothing to install" | Needs internet (jsDelivr: relate-wasm, d3, world-atlas) | Say so |
| Eval 14/20 → 20/20 | Tallies match; no tool-call trace saved; prompt does not forbid web search in MCP run; ground truth from same CSVs | Log tool calls; add non-circular / plain-language questions |
| PLAN.md | Stale (HAS_PASSPORT, SHORTEST, LLM chat) | Delete or update |
| Data rows | KW GCC permit duplicated as evisa + voa; FR→RU transit is conditional on origin but stored unconditional; generic quotes on EC/UK rows | Dedupe; mark conditional; note generic quote |

## Judge walkthrough friction
- Repo private → README clone URL 404 (disqualification risk if not public by deadline).
- `borderless.egg-info/` committed; any CLI call rewrites the committed `.rl` header; `team`/MCP write teams into it.
- `borderless team` silently drops members with unknown passport/airport; `why` with unknown person → IndexError; `route` unknown → prints nothing.
- `fetch_data.sh` pulls `main`, not pinned commits.
- Route enumeration can include cyclic paths (BER→CPH→BER→IST) — hidden by LIMIT.
- Airport change between two Schengen layovers (needs entry) not modelled, not listed in limitations.
- Browser: ~8 s load; leftover faded loader overlay; overlapping labels (Ayse/Emre); duplicate-looking unlock rows (Schengen +16 / US +16 same list); summed km meaningless to users.

## Wow moment
Refused layover: dashed red arc MEX→ATL with ✗ and "Refused at ATL" stamp quoting the US rule, legal route via MAD. Currently hidden behind the second preset, not animated. Second: "Give Chidi a Schengen visa" 27→43, currently only " (was 27)".

## Prioritized fix list (deadline 2026-12-12 05:00 TR)
1. Fix evisa-counted-as-entry bug; re-export; re-run graph eval (and MCP eval if answers change).
2. Clean store: reload 6-person team, recommit; regenerate README sample output; `.gitignore` egg-info; CLI/MCP use a working copy so the committed store stays clean.
3. Rank meeting places by summed legal route time (graph already computes it) instead of km; default preset shows a refused layover.
4. Honest README pass: remove QPP claim (or use QPP), "every curated rule edge", cite Schengen list as listed, internet needed for browser, delete stale PLAN.md, before/during disclosure table.
5. Wow: animate refusal (arc stops at ATL, stamp drops, reroute) + show the blocking graph path; animate 27→43 country flips with counter; merge duplicate unlock rows; hide loader fully.
6. Robustness: report dropped members, clean errors for unknown person/airport, exclude cyclic paths, pin data commits.
7. Evidence: "as of date" filter using rule validity windows; a headline stat from real data (e.g. how many fastest routes are illegal for passport X); log MCP tool calls in eval.
8. Public repo + GitHub Pages demo + ≤2 min video (storyboard in wow critic notes) — with user's approval near the end.
