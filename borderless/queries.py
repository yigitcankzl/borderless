"""Borderless queries. Every check is one Cypher statement over the Relate store.

The Cypher text lives in QUERIES so the CLI, the browser demo (web/queries.json) and the MCP server
run exactly the same statements.
"""

import os
from datetime import date

OK = ["free", "voa", "eta"]  # no visa application needed before travel


def today():
    """Travel date the rules are judged on: $BORDERLESS_DATE (YYYY-MM-DD) or today."""
    return os.environ.get("BORDERLESS_DATE") or date.today().isoformat()


# A curated rule is in force on the travel date $on (ISO strings compare as dates; both ends inclusive).
_ON = "({r}.valid_from IS NULL OR {r}.valid_from <= $on) AND ({r}.valid_until IS NULL OR $on <= {r}.valid_until)"


def _on(r):
    return _ON.format(r=r)


# Person `p` may enter country `d`: own passport, a passport rule, or an EntryRule granted by a document
# they hold (for any passport, or FOR theirs). Inlined as a fragment because Cypher has no user-defined
# functions. Inner variables are named after the person ({p}_e, {p}_r) so they never capture outer ones.
_CAN_ENTER = """(
  EXISTS {{ ({p})-[:CITIZEN_OF]->({d}) }}
  OR EXISTS {{ ({p})-[:CITIZEN_OF]->(:Country)-[{p}_e:ENTRY]->({d}) WHERE {p}_e.access IN $ok }}
  OR EXISTS {{ ({p})-[:HOLDS]->(:Document)-[:GRANTS]->({p}_r:EntryRule)-[:INTO]->({d})
              WHERE {p}_r.access IN $ok AND {on_r}
                AND ({p}_r.any_passport OR EXISTS {{ ({p}_r)-[:FOR]->(:Country)<-[:CITIZEN_OF]-({p}) }}) }}
)"""

# Layover country `hub` refuses person `p` (passport `pc`): a TransitRule their passport is SUBJECT_TO that no
# held document EXEMPTS them from, or a no-airside-transit rule AT a country they cannot enter.
_REFUSED_AT = """(
  EXISTS {{ ({pc})-[:SUBJECT_TO]->({p}_t:TransitRule)-[:AT]->({hub})
            WHERE {on_t} AND NOT EXISTS {{ ({p})-[:HOLDS]->(:Document)-[:EXEMPTS]->({p}_t) }} }}
  OR (EXISTS {{ ({p}_n:TransitRule {{kind: 'no_airside'}})-[:AT]->({hub}) WHERE {on_n} }} AND NOT {can})
)"""


def _can(p, d):
    return _CAN_ENTER.format(p=p, d=d, on_r=_on(f"{p}_r"))


def _refused(p, pc, hub):
    return _REFUSED_AT.format(p=p, pc=pc, hub=hub, can=_can(p, hub), on_t=_on(f"{p}_t"), on_n=_on(f"{p}_n"))


QUERIES = {
    "clear_team": "MATCH (t:Team {name: $team}) OPTIONAL MATCH (t)<-[:MEMBER_OF]-(p) DETACH DELETE t, p",

    "load_team": """CREATE (t:Team {name: $team}) WITH t UNWIND $members AS m
MATCH (c:Country {code: m.passport}), (h:Airport {iata: m.home})
CREATE (t)<-[:MEMBER_OF]-(p:Person {name: m.name})-[:CITIZEN_OF]->(c), (p)-[:LIVES_NEAR]->(h)
WITH p, m UNWIND m.holds AS kind
MERGE (d:Document {kind: kind}) CREATE (p)-[:HOLDS]->(d)""",

    # Countries every member can enter without applying for a visa.
    "meet": f"""MATCH (:Team {{name: $team}})<-[:MEMBER_OF]-(p:Person)
WITH collect(p) AS members
MATCH (d:Country) WHERE all(p IN members WHERE {_can('p', 'd')})
RETURN d.code AS code, d.name AS name ORDER BY name""",

    # Same set, ranked by total great-circle km from every home airport to the country's busiest airport.
    # ponytail: distance, not flight time; legal routes are computed per person for the shortlist only.
    "meet_ranked": f"""MATCH (:Team {{name: $team}})<-[:MEMBER_OF]-(p:Person)
WITH collect(p) AS members
MATCH (d:Country) WHERE all(p IN members WHERE {_can('p', 'd')})
MATCH (ap:Airport)-[:IN]->(d)
WITH members, d, ap ORDER BY ap.degree DESC
WITH members, d, head(collect(ap)) AS hub WHERE hub IS NOT NULL
UNWIND members AS m MATCH (m)-[:LIVES_NEAR]->(h:Airport)
WITH d, hub, sum(point.distance(point({{latitude: h.lat, longitude: h.lon}}),
                                point({{latitude: hub.lat, longitude: hub.lon}}))) / 1000 AS km
RETURN d.code AS code, d.name AS country, hub.iata AS airport, hub.city AS city,
       hub.lat AS lat, hub.lon AS lon, toInteger(km) AS total_km
ORDER BY total_km LIMIT $top""",

    # Per member: countries everyone else could enter but this member cannot.
    "blockers": f"""MATCH (:Team {{name: $team}})<-[:MEMBER_OF]-(p:Person)
WITH collect(p) AS members
UNWIND members AS m
MATCH (d:Country)
WHERE NOT {_can('m', 'd')} AND all(o IN members WHERE o = m OR {_can('o', 'd')})
RETURN m.name AS member, collect(d.code) AS blocked ORDER BY size(blocked) DESC""",

    # Which single document, for which member, adds the most meeting countries.
    "unlock": f"""MATCH (:Team {{name: $team}})<-[:MEMBER_OF]-(p:Person)
WITH collect(p) AS members
UNWIND members AS m
MATCH (m)-[:CITIZEN_OF]->(pc:Country)
MATCH (doc:Document)-[:GRANTS]->(r:EntryRule)-[:INTO]->(d:Country)
WHERE NOT (m)-[:HOLDS]->(doc) AND r.access IN $ok AND {_on('r')} AND (r.any_passport OR EXISTS {{ (r)-[:FOR]->(pc) }})
  AND NOT {_can('m', 'd')} AND all(o IN members WHERE o = m OR {_can('o', 'd')})
RETURN m.name AS member, doc.kind AS document, collect(DISTINCT d.name) AS adds
ORDER BY size(adds) DESC LIMIT $limit""",

    # Fastest flight paths: direct, one stop, or two stops via hubs (>= 60 routes). The two-stop branch
    # collects hub neighbours of both ends first, then joins them (2.5-4x faster than one long pattern). With $legal, a
    # layover country is refused if the passport is SUBJECT_TO a TransitRule there (unless
    # a held document EXEMPTS them) or if it has no airside transit and the person can't enter.
    "route": f"""MATCH (:Team {{name: $team}})<-[:MEMBER_OF]-(p:Person {{name: $person}})-[:LIVES_NEAR]->(a:Airport), (b:Airport {{iata: $dest}})
MATCH (p)-[:CITIZEN_OF]->(pc:Country)
CALL (a, b) {{
  MATCH path = (a)-[:FLIGHT]->(b) RETURN path
  UNION
  MATCH path = (a)-[:FLIGHT]->(:Airport)-[:FLIGHT]->(b) RETURN path
  UNION
  MATCH (a)-[:FLIGHT]->(x:Airport) WHERE x.degree >= 60
  WITH a, b, collect(x) AS xs
  MATCH (y:Airport)-[:FLIGHT]->(b) WHERE y.degree >= 60
  WITH a, b, xs, collect(y) AS ys
  UNWIND xs AS x
  MATCH path = (a)-[:FLIGHT]->(x)-[:FLIGHT]->(y)-[:FLIGHT]->(b)
  WHERE y IN ys AND x <> b AND y <> a AND x <> y RETURN path
}}
WITH p, pc, path WHERE NOT $legal OR all(x IN nodes(path)[1..-1] WHERE NOT EXISTS {{
    MATCH (x)-[:IN]->(hub:Country) WHERE {_refused('p', 'pc', 'hub')}
}})
WITH path, reduce(m = 0, f IN relationships(path) | m + f.minutes) + 90 * (length(path) - 1) AS minutes
RETURN [n IN nodes(path) | n.iata] AS airports, [n IN nodes(path) | [n.lat, n.lon]] AS coords, minutes
ORDER BY minutes LIMIT $k""",

    # Both answers in one enumeration: the fastest path overall and the fastest legal one.
    # If they differ, the fastest one has a layover this person would be refused at.
    "route_pair": f"""MATCH (:Team {{name: $team}})<-[:MEMBER_OF]-(p:Person {{name: $person}})-[:LIVES_NEAR]->(a:Airport), (b:Airport {{iata: $dest}})
MATCH (p)-[:CITIZEN_OF]->(pc:Country)
CALL (a, b) {{
  MATCH path = (a)-[:FLIGHT]->(b) RETURN path
  UNION
  MATCH path = (a)-[:FLIGHT]->(:Airport)-[:FLIGHT]->(b) RETURN path
  UNION
  MATCH (a)-[:FLIGHT]->(x:Airport) WHERE x.degree >= 60
  WITH a, b, collect(x) AS xs
  MATCH (y:Airport)-[:FLIGHT]->(b) WHERE y.degree >= 60
  WITH a, b, xs, collect(y) AS ys
  UNWIND xs AS x
  MATCH path = (a)-[:FLIGHT]->(x)-[:FLIGHT]->(y)-[:FLIGHT]->(b)
  WHERE y IN ys AND x <> b AND y <> a AND x <> y RETURN path
}}
WITH p, pc, collect(path) AS paths
// judge each layover airport once (a few hundred), not once per path (thousands)
CALL (paths) {{
  UNWIND paths AS q
  UNWIND (CASE WHEN length(q) < 2 THEN [null] ELSE nodes(q)[1..-1] END) AS x
  RETURN collect(DISTINCT x) AS stops
}}
WITH paths, [x IN stops WHERE EXISTS {{
       MATCH (x)-[:IN]->(hub:Country) WHERE {_refused('p', 'pc', 'hub')}
     }} | x.iata] AS refused
UNWIND paths AS path
WITH path, refused, reduce(m = 0, f IN relationships(path) | m + f.minutes) + 90 * (length(path) - 1) AS minutes
ORDER BY minutes
WITH collect({{airports: [n IN nodes(path) | n.iata], coords: [n IN nodes(path) | [n.lat, n.lon]],
               minutes: minutes, legal: none(n IN nodes(path)[1..-1] WHERE n.iata IN refused)}}) AS paths
RETURN head(paths) AS fastest, head([x IN paths WHERE x.legal]) AS legal""",

    # Why a layover is refused for this person: the rule that refuses them, as a path through the graph
    # (passport -> rule -> country, or passport -[ENTRY]-> country <- no-airside rule), with its sources.
    "blocked_layovers": f"""MATCH (:Team {{name: $team}})<-[:MEMBER_OF]-(p:Person {{name: $person}})-[:CITIZEN_OF]->(pc:Country)
UNWIND $airports AS iata MATCH (:Airport {{iata: iata}})-[:IN]->(hub:Country)
CALL (p, pc, hub) {{
  MATCH path = (p)-[:CITIZEN_OF]->(pc)-[:SUBJECT_TO]->(t:TransitRule)-[:AT]->(hub)
  WHERE {_on('t')} AND NOT EXISTS {{ (p)-[:HOLDS]->(:Document)-[:EXEMPTS]->(t) }}
  RETURN t, path
  UNION
  MATCH (t:TransitRule {{kind: 'no_airside'}})-[:AT]->(hub) WHERE {_on('t')} AND NOT {_can('p', 'hub')}
  MATCH path = (p)-[:CITIZEN_OF]->(pc)-[:ENTRY]->(hub)<-[:AT]-(t)
  RETURN t, path
}}
CALL (t) {{
  OPTIONAL MATCH (t)-[c:CITES]->(s:Source) WITH c, s ORDER BY c.ord
  RETURN collect(CASE WHEN s IS NULL THEN NULL ELSE {{url: s.url, quote: c.quote}} END) AS sources
}}
CALL (t) {{ OPTIONAL MATCH (d:Document)-[:EXEMPTS]->(t) RETURN collect(d.kind) AS exempt }}
// documents that would lift this refusal: one the rule EXEMPTS, or (no airside transit) one that GRANTS entry
CALL (t, hub, pc) {{
  OPTIONAL MATCH (d:Document)
  WHERE EXISTS {{ (d)-[:EXEMPTS]->(t) }}
     OR (t.kind = 'no_airside' AND EXISTS {{ (d)-[:GRANTS]->(r:EntryRule)-[:INTO]->(hub)
          WHERE r.access IN $ok AND {_on('r')} AND (r.any_passport OR EXISTS {{ (r)-[:FOR]->(pc) }}) }})
  RETURN collect(d.kind) AS fixes
}}
RETURN DISTINCT iata, hub.name AS country, t.kind AS kind,
       CASE t.kind WHEN 'atv' THEN 'airport transit visa required' ELSE t.rule END AS reason,
       head(sources).url AS source, head(sources).quote AS quote, sources, exempt, fixes,
       [n IN nodes(path) | {{label: labels(n)[0], name: coalesce(n.name, CASE t.kind WHEN 'atv'
           THEN 'airport transit visa' ELSE 'no airside transit' END)}}] AS path_nodes,
       [i IN range(0, length(path) - 1) | {{type: type(relationships(path)[i]), access: relationships(path)[i].access,
           forward: startNode(relationships(path)[i]) = nodes(path)[i]}}] AS path_rels""",

    # Layovers that pass only because no curated rule covers them: no TransitRule AT that country and the
    # person can't enter it, so the planner assumes airside transit is allowed there.
    "unchecked_layovers": f"""MATCH (:Team {{name: $team}})<-[:MEMBER_OF]-(p:Person {{name: $person}})
UNWIND $airports AS iata
MATCH (:Airport {{iata: iata}})-[:IN]->(c:Country)
WHERE NOT EXISTS {{ (:TransitRule)-[:AT]->(c) }} AND NOT {_can('p', 'c')}
RETURN iata, c.name AS country""",

    # Airports and countries by (misspelt) name, through the `places` full-text index. Among the close matches,
    # countries first, then the busiest airports (so "london~" finds Heathrow before London, Ontario).
    "find_place": """MATCH (n) SEARCH n IN (FULLTEXT INDEX places FOR $q LIMIT 20) SCORE AS s
WITH collect({n: n, s: s}) AS hits
WITH hits, reduce(m = 0.0, h IN hits | CASE WHEN h.s > m THEN h.s ELSE m END) AS best
UNWIND hits AS h
WITH h.n AS n, h.s AS s WHERE s >= best * 0.4
OPTIONAL MATCH (n)-[:IN]->(c:Country)
RETURN labels(n)[0] AS kind, coalesce(n.iata, n.code) AS code, n.name AS name, n.city AS city, c.name AS country,
       n.degree AS routes
ORDER BY kind = 'Country' DESC, coalesce(routes, 0) DESC LIMIT $limit""",

    # Which curated rules rest on a source that says this: full-text search over the CITES quotes.
    "search_sources": """MATCH (r)-[c:CITES]->(s:Source) SEARCH c IN (FULLTEXT INDEX quotes FOR $q LIMIT 40)
OPTIONAL MATCH (doc:Document)-[:GRANTS]->(r)-[:INTO]->(d:Country)
OPTIONAL MATCH (r)-[:AT]->(hub:Country)
RETURN labels(r)[0] AS rule, coalesce(d.name, hub.name) AS country, collect(DISTINCT doc.kind) AS documents,
       count(DISTINCT r) AS rules, c.quote AS quote, s.url AS source
LIMIT $limit""",

    # One more HOLDS edge, for what_if(): run inside a transaction that is rolled back.
    "give_document": """MATCH (:Team {name: $team})<-[:MEMBER_OF]-(p:Person {name: $person}), (d:Document {kind: $document})
MERGE (p)-[:HOLDS]->(d) RETURN d.kind AS document""",

    # How (or whether) a person may enter a country, with the rule edges that decide it.
    "why": """MATCH (:Team {name: $team})<-[:MEMBER_OF]-(p:Person {name: $person})-[:CITIZEN_OF]->(pc:Country), (d:Country {code: $dest})
OPTIONAL MATCH (pc)-[e:ENTRY]->(d)
OPTIONAL MATCH (p)-[:HOLDS]->(doc:Document)-[:GRANTS]->(r:EntryRule)-[:INTO]->(d)
  WHERE (r.any_passport OR EXISTS { (r)-[:FOR]->(pc) }) AND """ + _on("r") + """
OPTIONAL MATCH (r)-[c:CITES]->(s:Source)
WITH pc, d, e, collect(CASE WHEN doc IS NULL THEN NULL ELSE {document: doc.kind, access: r.access, days: r.days,
               conditions: r.conditions, valid_from: r.valid_from, valid_until: r.valid_until,
               source: s.url, quote: c.quote} END) AS unlocks
// `can_enter` uses the same rule as every other query: no visa application needed ($ok access only);
// unlocks that still need an e-visa are listed but do not count
RETURN pc.name AS passport, d.name AS destination, pc = d AS citizen, e.access AS passport_rule,
       e.days AS passport_days, unlocks,
       pc = d OR coalesce(e.access IN $ok, false) OR any(x IN unlocks WHERE x.access IN $ok) AS can_enter""",
}


def run(db, name, on=None, **params):
    """Run a named query; `on` is the travel date (YYYY-MM-DD) curated rules are judged on, default today()."""
    return list(db.execute(QUERIES[name], {"ok": OK, "on": on or today(), **params}))


def load_team(db, team):
    """team: {"name": ..., "members": [{"name", "passport", "home", "holds": [...]}]}.
    Returns the members that could not be loaded (unknown passport code or home airport)."""
    run(db, "clear_team", team=team["name"])
    run(db, "load_team", team=team["name"],
        members=[{**m, "holds": m.get("holds", [])} for m in team["members"]])
    loaded = set(members(db, team["name"]))
    return [m["name"] for m in team["members"] if m["name"] not in loaded]


def meet(db, team, on=None):
    return run(db, "meet", on=on, team=team)


def meet_ranked(db, team, top=10, on=None):
    return run(db, "meet_ranked", on=on, team=team, top=top)


def blockers(db, team, on=None):
    return run(db, "blockers", on=on, team=team)


def unlock(db, team, limit=5, on=None):
    return run(db, "unlock", on=on, team=team, limit=limit)


def route(db, team, person, dest_iata, k=5, legal=True, on=None):
    return run(db, "route", on=on, team=team, person=person, dest=dest_iata, k=k, legal=legal)


def blocked_layovers(db, team, person, airports, on=None):
    return run(db, "blocked_layovers", on=on, team=team, person=person, airports=airports)


def unchecked_layovers(db, team, person, airports, on=None):
    return run(db, "unchecked_layovers", on=on, team=team, person=person, airports=airports)


def why(db, team, person, country_code, on=None):
    rows = run(db, "why", on=on, team=team, person=person, dest=country_code)
    if not rows:
        raise LookupError(f"no member {person!r} in team {team!r}, or unknown country code {country_code!r}")
    return rows[0]


def route_pair(db, team, person, dest_iata, on=None):
    rows = run(db, "route_pair", on=on, team=team, person=person, dest=dest_iata)
    return rows[0] if rows else {"fastest": None, "legal": None}  # no flight path at all


def fuzzy(text):
    """Free text -> a full-text query that tolerates typos: every word gets Lucene's `~`."""
    import re
    return " ".join(w + "~" for w in re.findall(r"\w+", text))


def find_place(db, text, limit=5):
    return run(db, "find_place", q=fuzzy(text), limit=limit)


def search_sources(db, text, limit=10):
    return run(db, "search_sources", q=text, limit=limit)


def what_if(db, team, person, document, dest_iata=None, on=None):
    """The plan with one more document for one member, computed inside a transaction that is rolled back, so the
    store (and the team) is unchanged afterwards. Returns the meeting countries it adds and, with dest_iata,
    that member's route before and after."""
    before = {r["name"] for r in meet(db, team, on=on)}
    route_before = dest_iata and route_pair(db, team, person, dest_iata, on=on)
    db.autocommit = False
    try:
        if not run(db, "give_document", team=team, person=person, document=document):
            raise LookupError(f"unknown document {document!r} or member {person!r} in team {team!r}")
        after = {r["name"] for r in meet(db, team, on=on)}
        route_after = dest_iata and route_pair(db, team, person, dest_iata, on=on)
    finally:
        db.rollback()
        db.autocommit = True
    out = {"member": person, "document": document, "meet_before": len(before), "meet_after": len(after),
           "opens": sorted(after - before), "closes": sorted(before - after), "store_changed": False}
    if dest_iata:
        out["route_before"], out["route_after"] = route_before, route_after
    return out


def members(db, team):
    return [r["name"] for r in db.execute(
        "MATCH (:Team {name: $t})<-[:MEMBER_OF]-(p) RETURN p.name AS name ORDER BY name", {"t": team})]


def meet_by_flight_time(db, team, shortlist=6, on=None):
    """Re-rank the closest meeting places by everyone's total *legal* flight time.
    ponytail: only the `shortlist` closest by distance are routed (each needs one route_pair per member);
    places where someone has no legal route within two stops drop to the end."""
    out = []
    for c in meet_ranked(db, team, shortlist, on=on):
        routes = {m: route_pair(db, team, m, c["airport"], on=on) for m in members(db, team)}
        stuck = [m for m, r in routes.items() if not r["legal"]]
        minutes = sum(r["legal"]["minutes"] for r in routes.values() if r["legal"])
        out.append({**c, "total_minutes": minutes, "no_legal_route": stuck, "routes": routes})
    return sorted(out, key=lambda c: (len(c["no_legal_route"]), c["total_minutes"]))


def unlock_merged(db, team, limit=3, on=None):
    """unlock(), with documents that open exactly the same countries for the same member merged
    ("Schengen visa or US visa")."""
    groups = {}
    for u in unlock(db, team, 50, on=on):
        key = (u["member"], tuple(sorted(u["adds"])))
        groups.setdefault(key, []).append(u["document"])
    merged = [{"member": m, "documents": docs, "adds": list(adds)} for (m, adds), docs in groups.items()]
    return sorted(merged, key=lambda u: -len(u["adds"]))[:limit]
