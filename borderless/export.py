"""Export the Relate store for the browser demo: web/graph.json (rows read back out of data/borderless.rl)
and web/queries.json (the same Cypher the CLI runs, plus the statements that rebuild the graph in WASM).
"""
import json
import shutil
import sys
import tempfile
from pathlib import Path

import relate

from .build import FULLTEXT, RULE_LOAD, STORE
from .queries import OK, QUERIES

WEB = Path(__file__).resolve().parent.parent / "web"

# read side: pull every node/edge type back out of the store, in the row shapes RULE_LOAD takes
READ = {
    "countries": "MATCH (c:Country) RETURN c.code AS code, c.name AS name",
    "entries": "MATCH (s:Country)-[e:ENTRY]->(d:Country) "
               "RETURN s.code AS s, d.code AS d, e.access AS a, e.days AS n",
    "airports": "MATCH (a:Airport)-[:IN]->(c:Country) RETURN a.iata AS i, a.name AS name, a.city AS city, "
                "a.lat AS lat, a.lon AS lon, a.degree AS deg, c.code AS cc",
    "flights": "MATCH (s:Airport)-[f:FLIGHT]->(d:Airport) RETURN s.iata AS s, d.iata AS d, f.minutes AS m",
    "sources": "MATCH (s:Source) RETURN s.url AS url, s.type AS type",
    "entry_rules": """MATCH (doc:Document)-[:GRANTS]->(r:EntryRule)-[:INTO]->(d:Country)
CALL (r) { OPTIONAL MATCH (r)-[:FOR]->(c:Country) RETURN collect(c.code) AS passports }
CALL (r) { OPTIONAL MATCH (r)-[x:CITES]->(s:Source) RETURN collect(CASE WHEN s IS NULL THEN NULL ELSE
    {url: s.url, quote: x.quote, checked_on: x.checked_on, ord: x.ord} END) AS sources }
RETURN r.id AS id, doc.kind AS doc, d.code AS dest, r.access AS access, r.days AS days,
       r.conditions AS conditions, r.valid_from AS valid_from, r.valid_until AS valid_until, passports, sources
ORDER BY id""",
    "transit_rules": """MATCH (t:TransitRule)-[:AT]->(hub:Country)
CALL (t) { OPTIONAL MATCH (c:Country)-[:SUBJECT_TO]->(t) RETURN collect(c.code) AS passports }
CALL (t) { OPTIONAL MATCH (d:Document)-[:EXEMPTS]->(t) RETURN collect(d.kind) AS exempt }
CALL (t) { OPTIONAL MATCH (t)-[x:CITES]->(s:Source) RETURN collect(CASE WHEN s IS NULL THEN NULL ELSE
    {url: s.url, quote: x.quote, checked_on: x.checked_on, ord: x.ord} END) AS sources }
RETURN t.id AS id, t.kind AS kind, t.needs AS needs, t.rule AS rule, hub.code AS hub, t.valid_from AS valid_from,
       t.valid_until AS valid_until, passports, exempt, sources
ORDER BY id""",
}

# write side: the same graph shape, rebuilt in the browser's in-memory Relate (WASM has no .rl codec).
# Each step is a list of statements run in order over the same rows; the rule steps are build.py's own.
LOAD = {
    "countries": ["UNWIND $rows AS r CREATE (:Country {code: r.code, name: r.name})"],
    "entries": ["UNWIND $rows AS r MATCH (s:Country {code: r.s}), (d:Country {code: r.d}) "
                "CREATE (s)-[:ENTRY {access: r.a, days: r.n}]->(d)"],
    "airports": ["UNWIND $rows AS r MATCH (c:Country {code: r.cc}) CREATE (:Airport {iata: r.i, name: r.name, "
                 "city: r.city, lat: r.lat, lon: r.lon, degree: r.deg})-[:IN]->(c)"],
    "flights": ["UNWIND $rows AS r MATCH (s:Airport {iata: r.s}), (d:Airport {iata: r.d}) "
                "CREATE (s)-[:FLIGHT {minutes: r.m}]->(d)"],
    **RULE_LOAD,
}
INDEXES = ["CREATE INDEX country_code IF NOT EXISTS FOR (c:Country) ON (c.code)",
           "CREATE INDEX airport_iata IF NOT EXISTS FOR (a:Airport) ON (a.iata)"]
# full-text indexes are created after the data is in (the browser builds them the same way as build.py)


def export(store=STORE, out=WEB):
    out.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp:  # read a copy: closing a store rewrites the file
        shutil.copy(store, Path(tmp) / "store.rl")
        db = relate.connect(str(Path(tmp) / "store.rl"))
        graph = {k: list(db.execute(q)) for k, q in READ.items()}
        db.close()
    (out / "graph.json").write_text(json.dumps(graph, separators=(",", ":")))
    (out / "queries.json").write_text(json.dumps({"ok": OK, "queries": QUERIES, "indexes": INDEXES, "fulltext": FULLTEXT, "steps": list(LOAD), "load": LOAD}, indent=1))
    return {k: len(v) for k, v in graph.items()}


if __name__ == "__main__":
    print(export(Path(sys.argv[1]) if len(sys.argv) > 1 else STORE))
