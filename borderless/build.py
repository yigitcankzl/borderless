"""Build the Borderless graph into a single Relate file (data/borderless.rl).

Sources (downloaded by scripts/fetch_data.sh into data/raw/):
- passport-index-tidy{,-iso2}.csv  imorte/passport-index-data (MIT), visa rules for 199 passports
- airline_routes.json               Jonty/airline-route-data, airports + scheduled routes (weekly)
- rules/*.csv                       curated, cited rules (third-country visa unlocks, transit visas)
"""
import csv
import json
import os
import shutil
import sys
from pathlib import Path

import relate

ROOT = Path(__file__).resolve().parent.parent
RAW = ROOT / "data" / "raw"
RULES = ROOT / "rules"
STORE = ROOT / "data" / "borderless.rl"   # committed, rebuilt only by `borderless build`
WORK = ROOT / "data" / "work.rl"          # git-ignored copy the CLI and MCP server read and write


def working_store():
    """Path of the working copy, created from the committed store on first use, so running the
    CLI or the MCP server never modifies the committed file. Refreshed when the committed store is newer
    (after a pull or a rebuild); teams loaded into the old copy are dropped then."""
    if not WORK.exists() or STORE.stat().st_mtime > WORK.stat().st_mtime:
        shutil.copy(STORE, WORK)
    return WORK

# passport-index "Requirement" values -> (access, days)
ACCESS = {"visa free": "free", "visa on arrival": "voa", "eta": "eta", "e-visa": "evisa",
          "visa required": "required", "no admission": "banned"}


def entry_rows():
    iso = list(csv.reader(open(RAW / "passport-index-tidy-iso2.csv")))[1:]
    named = list(csv.reader(open(RAW / "passport-index-tidy.csv")))[1:]
    names, rows = {}, []
    for (src, dst, req), (src_name, dst_name, _) in zip(iso, named):
        names[src], names[dst] = src_name, dst_name
        if req == "-1":
            continue
        days = int(req) if req.isdigit() else None
        rows.append({"src": src, "dst": dst, "access": "free" if days else ACCESS[req], "days": days})
    return names, rows


def batches(rows, n=5000):
    for i in range(0, len(rows), n):
        yield rows[i:i + n]


def read_rules(name):
    path = RULES / name
    return list(csv.DictReader(open(path))) if path.exists() else []


def split(s):
    return [x.strip() for x in (s or "").split(";") if x.strip()]


SCHENGEN = "AT BE BG CH CZ DE DK EE ES FI FR GR HR HU IS IT LI LT LU LV MT NL NO PL PT RO SE SI SK".split()
ISSUER = {"US visa": ["US"], "US green card": ["US"], "UK visa": ["GB"], "UK residence permit": ["GB"],
          "Canada visa": ["CA"], "Canada PR": ["CA"], "Japan visa": ["JP"], "Australia visa": ["AU"],
          "Ireland visa": ["IE"], "Schengen visa": SCHENGEN, "Schengen residence permit": SCHENGEN}
# ponytail: "GCC residence permit" has no single issuer, so it gets no issuer edge


# Curated rules are nodes, so a rule can name the passports it applies to, the documents that exempt you
# from it and the official pages that state it, all as edges:
#   (:Document)-[:GRANTS]->(:EntryRule)-[:INTO]->(:Country), (:EntryRule)-[:FOR]->(passport :Country)
#   (passport :Country)-[:SUBJECT_TO]->(:TransitRule)-[:AT]->(:Country), (:Document)-[:EXEMPTS]->(:TransitRule)
#   (:EntryRule|TransitRule)-[:CITES {quote}]->(:Source {url, type})
# An EntryRule with no FOR edge applies to every passport (any_passport). A TransitRule of kind 'no_airside'
# has no SUBJECT_TO edges: it refuses anyone who cannot enter that country.
# The same statements rebuild the rules in the browser (export.py ships them in web/queries.json).
RULE_LOAD = {
    "sources": ["UNWIND $rows AS r CREATE (:Source {url: r.url, type: r.type})"],
    "entry_rules": [
        """UNWIND $rows AS r MATCH (d:Country {code: r.dest}) MERGE (doc:Document {kind: r.doc})
CREATE (doc)-[:GRANTS]->(:EntryRule {id: r.id, access: r.access, days: r.days, conditions: r.conditions,
    any_passport: size(r.passports) = 0, valid_from: r.valid_from, valid_until: r.valid_until})-[:INTO]->(d)""",
        """UNWIND $rows AS r MATCH (e:EntryRule {id: r.id}) UNWIND r.passports AS code
MATCH (c:Country {code: code}) CREATE (e)-[:FOR]->(c)""",
        """UNWIND $rows AS r MATCH (e:EntryRule {id: r.id}) UNWIND r.sources AS s
MATCH (src:Source {url: s.url}) CREATE (e)-[:CITES {quote: s.quote, checked_on: s.checked_on, ord: s.ord}]->(src)"""],
    "transit_rules": [
        """UNWIND $rows AS r MATCH (hub:Country {code: r.hub})
CREATE (:TransitRule {id: r.id, kind: r.kind, needs: r.needs, rule: r.rule, valid_from: r.valid_from,
    valid_until: r.valid_until})-[:AT]->(hub)""",
        """UNWIND $rows AS r MATCH (t:TransitRule {id: r.id}) UNWIND r.passports AS code
MATCH (c:Country {code: code}) CREATE (c)-[:SUBJECT_TO]->(t)""",
        """UNWIND $rows AS r MATCH (t:TransitRule {id: r.id}) UNWIND r.exempt AS kind
MERGE (doc:Document {kind: kind}) CREATE (doc)-[:EXEMPTS]->(t)""",
        """UNWIND $rows AS r MATCH (t:TransitRule {id: r.id}) UNWIND r.sources AS s
MATCH (src:Source {url: s.url}) CREATE (t)-[:CITES {quote: s.quote, checked_on: s.checked_on, ord: s.ord}]->(src)"""],
}


def rule_rows():
    """Rows for RULE_LOAD, from rules/*.csv. Transit rows that share hub, exemptions and source become one rule."""
    src = lambda r, i=0: {"url": r["source_url"], "quote": r["quote"], "checked_on": r["checked_on"], "ord": i}
    # validity dates (YYYY-MM-DD, both ends inclusive), taken from the rule's own source; empty = no known limit
    dates = lambda r: {"valid_from": r.get("valid_from") or None, "valid_until": r.get("valid_until") or None}
    sources = {}
    entry = [{"id": f"I{i}", "doc": d, "dest": c, "access": "free", "days": None, "conditions": "issued by this country",
              "passports": [], "sources": [], "valid_from": None, "valid_until": None}
             for i, (d, c) in enumerate((d, c) for d, cs in ISSUER.items() for c in cs)]
    for i, r in enumerate(read_rules("unlocks.csv")):
        sources[r["source_url"]] = r["source_type"]
        entry.append({"id": f"E{i}", "doc": r["document"], "dest": r["destination"], "access": r["access"],
                      "days": int(r["days"]) if r["days"].strip().isdigit() else None, "conditions": r["conditions"],
                      "passports": [] if r["passports"].strip() == "*" else split(r["passports"]), "sources": [src(r)],
                      **dates(r)})
    transit = {}
    for r in read_rules("transit.csv"):
        sources[r["source_url"]] = r["source_type"]
        key = (r["transit_country"], r["needs"], r["exempt_documents"], r["source_url"], r["quote"],
               r["valid_from"], r["valid_until"])
        t = transit.setdefault(key, {"id": f"T{len(transit)}", "kind": "atv", "needs": r["needs"], "rule": None,
                                     "hub": r["transit_country"], "passports": [], "exempt": split(r["exempt_documents"]),
                                     "sources": [src(r)], **dates(r)})
        t["passports"].append(r["passport"])
    nst = {}
    for r in read_rules("no_sterile_transit.csv"):  # one rule per country, every row is a source for it
        sources[r["source_url"]] = r["source_type"]
        t = nst.setdefault(r["country"], {"id": f"N{len(nst)}", "kind": "no_airside", "needs": None, "rule": r["rule"],
                                          "hub": r["country"], "passports": [], "exempt": [], "sources": [],
                                          "valid_from": None, "valid_until": None})
        t["sources"].append(src(r, len(t["sources"])))
        t["valid_from"] = t["valid_from"] or r["valid_from"] or None
    return {"sources": [{"url": u, "type": t} for u, t in sources.items()],
            "entry_rules": entry, "transit_rules": list(transit.values()) + list(nst.values())}


def load_rules(db, codes):
    rows = rule_rows()
    used = {c for r in rows["entry_rules"] for c in r["passports"] + [r["dest"]]} | \
           {c for r in rows["transit_rules"] for c in r["passports"] + [r["hub"]]}
    assert used <= codes, f"unknown country codes in rules/: {sorted(used - codes)}"
    for step, statements in RULE_LOAD.items():
        for q in statements:
            db.execute(q, {"rows": rows[step]})


# Full-text indexes: places by (misspelt) name, and the quoted text of every source a rule cites.
FULLTEXT = ["CREATE FULLTEXT INDEX places IF NOT EXISTS FOR (n:Airport|Country) ON EACH [n.name, n.city]",
            "CREATE FULLTEXT INDEX quotes IF NOT EXISTS FOR ()-[c:CITES]-() ON EACH [c.quote]"]


def set_ontology(db):
    """Store the graph's ontology (Ontology Graph Spec 1.1.0) in the store, so an agent writing its own Cypher can
    read labels, relationship types and what each means with `CALL db.ontology.get()` (RELATE_PREVIEW=ontology)."""
    try:
        db.execute("CALL db.ontology.set($o)", {"o": (ROOT / "borderless" / "ontology.json").read_text()})
    except relate.Error as e:  # preview feature off: the store works the same without it
        print(f"ontology not stored ({e}); set RELATE_PREVIEW=ontology", file=sys.stderr)


def build(store=STORE):
    os.environ.setdefault("RELATE_PREVIEW", "ontology")  # db.ontology.* is a Relate preview feature
    if store.exists():
        os.remove(store)
    db = relate.connect(str(store))
    names, entries = entry_rows()
    airports = json.load(open(RAW / "airline_routes.json"))

    for a in airports.values():  # territories with airports but no passport row
        names.setdefault(a["country_code"], a["country"])
    db.execute("CREATE INDEX country_code IF NOT EXISTS FOR (c:Country) ON (c.code)")
    db.execute("CREATE INDEX airport_iata IF NOT EXISTS FOR (a:Airport) ON (a.iata)")
    db.execute("UNWIND $rows AS r CREATE (:Country {code: r.code, name: r.name})",
               {"rows": [{"code": c, "name": n} for c, n in sorted(names.items())]})

    for chunk in batches(entries):
        db.execute("""UNWIND $rows AS r
            MATCH (s:Country {code: r.src}), (d:Country {code: r.dst})
            CREATE (s)-[:ENTRY {access: r.access, days: r.days}]->(d)""", {"rows": chunk})

    ap_rows = [{"iata": a["iata"], "name": a["name"], "city": a["city_name"], "cc": a["country_code"],
                "lat": float(a["latitude"] or 0), "lon": float(a["longitude"] or 0)} for a in airports.values()]
    for chunk in batches(ap_rows):
        db.execute("""UNWIND $rows AS r MATCH (c:Country {code: r.cc})
            CREATE (:Airport {iata: r.iata, name: r.name, city: r.city, lat: r.lat, lon: r.lon})-[:IN]->(c)""",
                   {"rows": chunk})

    flights = [{"src": a["iata"], "dst": r["iata"], "min": r.get("min"), "km": r.get("km"),
                "carriers": [c["name"] for c in r.get("carriers", [])]}
               for a in airports.values() for r in a["routes"] if r["iata"] in airports
               # ponytail: 32 records imply >1000 km/h (IATA code collisions in the source); drop them
               and not (r.get("km") and r.get("min") and r["km"] / r["min"] * 60 > 1000)]
    for chunk in batches(flights):
        db.execute("""UNWIND $rows AS r MATCH (s:Airport {iata: r.src}), (d:Airport {iata: r.dst})
            CREATE (s)-[:FLIGHT {minutes: r.min, km: r.km, carriers: r.carriers}]->(d)""", {"rows": chunk})

    db.execute("MATCH (a:Airport) SET a.degree = COUNT { (a)-[:FLIGHT]->() }")
    load_rules(db, set(names))
    for q in FULLTEXT:
        db.execute(q)
    set_ontology(db)
    counts = db.execute("""MATCH (c:Country) WITH count(c) AS countries
        MATCH (a:Airport) WITH countries, count(a) AS airports
        MATCH ()-[e:ENTRY]->() WITH countries, airports, count(e) AS passport_rules
        MATCH ()-[f:FLIGHT]->() RETURN countries, airports, passport_rules, count(f) AS flights""")
    counts = list(counts)[0]
    from .queries import load_team  # the committed store ships with the README's example teams
    for example in sorted((ROOT / "examples").glob("*.json")):
        load_team(db, json.load(open(example)))
    db.close()
    if WORK.exists():
        os.remove(WORK)  # next CLI call starts from the fresh store
    return counts


if __name__ == "__main__":
    print(build(Path(sys.argv[1]) if len(sys.argv) > 1 else STORE))
