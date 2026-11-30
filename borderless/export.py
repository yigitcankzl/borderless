"""Export the Relate store for the browser demo: web/graph.json (rows read back out of data/borderless.rl)
and web/queries.json (the same Cypher the CLI runs, plus the statements that rebuild the graph in WASM).
"""
import json
import sys
from pathlib import Path

import relate

from .build import STORE
from .queries import OK, QUERIES

WEB = Path(__file__).resolve().parent.parent / "web"

# read side: pull every node/edge type back out of the store
READ = {
    "countries": "MATCH (c:Country) RETURN c.code AS code, c.name AS name, c.no_sterile_transit AS nst, "
                 "c.transit_rule AS rule, c.transit_source AS src, c.transit_quote AS quote",
    "entries": "MATCH (s:Country)-[e:ENTRY]->(d:Country) WHERE e.access <> 'required' "
               "RETURN s.code AS s, d.code AS d, e.access AS a, e.days AS n",
    "airports": "MATCH (a:Airport)-[:IN]->(c:Country) RETURN a.iata AS i, a.name AS name, a.city AS city, "
                "a.lat AS lat, a.lon AS lon, a.degree AS deg, c.code AS cc",
    "flights": "MATCH (s:Airport)-[f:FLIGHT]->(d:Airport) RETURN s.iata AS s, d.iata AS d, f.minutes AS m",
    "unlocks": "MATCH (doc:Document)-[u:UNLOCKS]->(d:Country) RETURN doc.kind AS doc, d.code AS d, "
               "u.passports AS pp, u.access AS a, u.days AS n, u.conditions AS cond, u.source_url AS src, u.quote AS quote",
    "transit": "MATCH (pc:Country)-[t:TRANSIT_VISA]->(h:Country) RETURN pc.code AS p, h.code AS h, "
               "t.exempt AS ex, t.source_url AS src, t.quote AS quote",
}

# write side: the same graph shape, rebuilt in the browser's in-memory Relate (WASM has no .rl codec)
LOAD = {
    "countries": "UNWIND $rows AS r CREATE (:Country {code: r.code, name: r.name, no_sterile_transit: r.nst, "
                 "transit_rule: r.rule, transit_source: r.src, transit_quote: r.quote})",
    "index": "CREATE INDEX country_code IF NOT EXISTS FOR (c:Country) ON (c.code)",
    "index2": "CREATE INDEX airport_iata IF NOT EXISTS FOR (a:Airport) ON (a.iata)",
    "entries": "UNWIND $rows AS r MATCH (s:Country {code: r.s}), (d:Country {code: r.d}) "
               "CREATE (s)-[:ENTRY {access: r.a, days: r.n}]->(d)",
    "airports": "UNWIND $rows AS r MATCH (c:Country {code: r.cc}) CREATE (:Airport {iata: r.i, name: r.name, "
                "city: r.city, lat: r.lat, lon: r.lon, degree: r.deg})-[:IN]->(c)",
    "flights": "UNWIND $rows AS r MATCH (s:Airport {iata: r.s}), (d:Airport {iata: r.d}) "
               "CREATE (s)-[:FLIGHT {minutes: r.m}]->(d)",
    "unlocks": "UNWIND $rows AS r MATCH (d:Country {code: r.d}) MERGE (doc:Document {kind: r.doc}) "
               "CREATE (doc)-[:UNLOCKS {passports: r.pp, access: r.a, days: r.n, conditions: r.cond, "
               "source_url: r.src, quote: r.quote}]->(d)",
    "transit": "UNWIND $rows AS r MATCH (pc:Country {code: r.p}), (h:Country {code: r.h}) "
               "CREATE (pc)-[:TRANSIT_VISA {exempt: r.ex, source_url: r.src, quote: r.quote}]->(h)",
}


def export(store=STORE, out=WEB):
    out.mkdir(exist_ok=True)
    db = relate.connect(str(store))
    graph = {k: list(db.execute(q)) for k, q in READ.items()}
    db.close()
    # ponytail: 'required' ENTRY edges are dropped for the browser — every query only asks for $ok access
    (out / "graph.json").write_text(json.dumps(graph, separators=(",", ":")))
    (out / "queries.json").write_text(json.dumps({"ok": OK, "queries": QUERIES, "load": LOAD}, indent=1))
    return {k: len(v) for k, v in graph.items()}


if __name__ == "__main__":
    print(export(Path(sys.argv[1]) if len(sys.argv) > 1 else STORE))
