"""Borderless queries. Every check is one Cypher statement over the Relate store.

The Cypher text lives in QUERIES so the CLI, the browser demo (web/queries.json) and the MCP server
run exactly the same statements.
"""

OK = ["free", "voa", "eta"]  # no visa application needed before travel

# Person `p` may enter country `d`: own passport, a passport rule, or an EntryRule granted by a document
# they hold (for any passport, or FOR theirs). Inlined as a fragment because Cypher has no user-defined
# functions. Inner variables are named after the person ({p}_e, {p}_r) so they never capture outer ones.
_CAN_ENTER = """(
  EXISTS {{ ({p})-[:CITIZEN_OF]->({d}) }}
  OR EXISTS {{ ({p})-[:CITIZEN_OF]->(:Country)-[{p}_e:ENTRY]->({d}) WHERE {p}_e.access IN $ok }}
  OR EXISTS {{ ({p})-[:HOLDS]->(:Document)-[:GRANTS]->({p}_r:EntryRule)-[:INTO]->({d})
              WHERE {p}_r.access IN $ok
                AND ({p}_r.any_passport OR EXISTS {{ ({p}_r)-[:FOR]->(:Country)<-[:CITIZEN_OF]-({p}) }}) }}
)"""

# Layover country `hub` refuses person `p` (passport `pc`): a TransitRule their passport is SUBJECT_TO that no
# held document EXEMPTS them from, or a no-airside-transit rule AT a country they cannot enter.
_REFUSED_AT = """(
  EXISTS {{ ({pc})-[:SUBJECT_TO]->({p}_t:TransitRule)-[:AT]->({hub})
            WHERE NOT EXISTS {{ ({p})-[:HOLDS]->(:Document)-[:EXEMPTS]->({p}_t) }} }}
  OR (EXISTS {{ (:TransitRule {{kind: 'no_airside'}})-[:AT]->({hub}) }} AND NOT {can})
)"""


def _can(p, d):
    return _CAN_ENTER.format(p=p, d=d)


def _refused(p, pc, hub):
    return _REFUSED_AT.format(p=p, pc=pc, hub=hub, can=_can(p, hub))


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
WHERE NOT (m)-[:HOLDS]->(doc) AND r.access IN $ok AND (r.any_passport OR EXISTS {{ (r)-[:FOR]->(pc) }})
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
  WHERE NOT EXISTS {{ (p)-[:HOLDS]->(:Document)-[:EXEMPTS]->(t) }}
  RETURN t, path
  UNION
  MATCH (t:TransitRule {{kind: 'no_airside'}})-[:AT]->(hub) WHERE NOT {_can('p', 'hub')}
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
          WHERE r.access IN $ok AND (r.any_passport OR EXISTS {{ (r)-[:FOR]->(pc) }}) }})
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

    # How (or whether) a person may enter a country, with the rule edges that decide it.
    "why": """MATCH (:Team {name: $team})<-[:MEMBER_OF]-(p:Person {name: $person})-[:CITIZEN_OF]->(pc:Country), (d:Country {code: $dest})
OPTIONAL MATCH (pc)-[e:ENTRY]->(d)
OPTIONAL MATCH (p)-[:HOLDS]->(doc:Document)-[:GRANTS]->(r:EntryRule)-[:INTO]->(d)
  WHERE r.any_passport OR EXISTS { (r)-[:FOR]->(pc) }
OPTIONAL MATCH (r)-[c:CITES]->(s:Source)
WITH pc, d, e, collect(CASE WHEN doc IS NULL THEN NULL ELSE {document: doc.kind, access: r.access, days: r.days,
               conditions: r.conditions, source: s.url, quote: c.quote} END) AS unlocks
// `can_enter` uses the same rule as every other query: no visa application needed ($ok access only);
// unlocks that still need an e-visa are listed but do not count
RETURN pc.name AS passport, d.name AS destination, pc = d AS citizen, e.access AS passport_rule,
       e.days AS passport_days, unlocks,
       pc = d OR coalesce(e.access IN $ok, false) OR any(x IN unlocks WHERE x.access IN $ok) AS can_enter""",
}


def run(db, name, **params):
    return list(db.execute(QUERIES[name], {"ok": OK, **params}))


def load_team(db, team):
    """team: {"name": ..., "members": [{"name", "passport", "home", "holds": [...]}]}.
    Returns the members that could not be loaded (unknown passport code or home airport)."""
    run(db, "clear_team", team=team["name"])
    run(db, "load_team", team=team["name"],
        members=[{**m, "holds": m.get("holds", [])} for m in team["members"]])
    loaded = set(members(db, team["name"]))
    return [m["name"] for m in team["members"] if m["name"] not in loaded]


def meet(db, team):
    return run(db, "meet", team=team)


def meet_ranked(db, team, top=10):
    return run(db, "meet_ranked", team=team, top=top)


def blockers(db, team):
    return run(db, "blockers", team=team)


def unlock(db, team, limit=5):
    return run(db, "unlock", team=team, limit=limit)


def route(db, team, person, dest_iata, k=5, legal=True):
    return run(db, "route", team=team, person=person, dest=dest_iata, k=k, legal=legal)


def blocked_layovers(db, team, person, airports):
    return run(db, "blocked_layovers", team=team, person=person, airports=airports)


def unchecked_layovers(db, team, person, airports):
    return run(db, "unchecked_layovers", team=team, person=person, airports=airports)


def why(db, team, person, country_code):
    rows = run(db, "why", team=team, person=person, dest=country_code)
    if not rows:
        raise LookupError(f"no member {person!r} in team {team!r}, or unknown country code {country_code!r}")
    return rows[0]


def route_pair(db, team, person, dest_iata):
    rows = run(db, "route_pair", team=team, person=person, dest=dest_iata)
    return rows[0] if rows else {"fastest": None, "legal": None}  # no flight path at all


def members(db, team):
    return [r["name"] for r in db.execute(
        "MATCH (:Team {name: $t})<-[:MEMBER_OF]-(p) RETURN p.name AS name ORDER BY name", {"t": team})]


def meet_by_flight_time(db, team, shortlist=6):
    """Re-rank the closest meeting places by everyone's total *legal* flight time.
    ponytail: only the `shortlist` closest by distance are routed (each needs one route_pair per member);
    places where someone has no legal route within two stops drop to the end."""
    out = []
    for c in meet_ranked(db, team, shortlist):
        routes = {m: route_pair(db, team, m, c["airport"]) for m in members(db, team)}
        stuck = [m for m, r in routes.items() if not r["legal"]]
        minutes = sum(r["legal"]["minutes"] for r in routes.values() if r["legal"])
        out.append({**c, "total_minutes": minutes, "no_legal_route": stuck, "routes": routes})
    return sorted(out, key=lambda c: (len(c["no_legal_route"]), c["total_minutes"]))


def unlock_merged(db, team, limit=3):
    """unlock(), with documents that open exactly the same countries for the same member merged
    ("Schengen visa or US visa")."""
    groups = {}
    for u in unlock(db, team, 50):
        key = (u["member"], tuple(sorted(u["adds"])))
        groups.setdefault(key, []).append(u["document"])
    merged = [{"member": m, "documents": docs, "adds": list(adds)} for (m, adds), docs in groups.items()]
    return sorted(merged, key=lambda u: -len(u["adds"]))[:limit]
