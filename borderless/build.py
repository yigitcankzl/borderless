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
    CLI or the MCP server never modifies the committed file."""
    if not WORK.exists():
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


def load_rules(db):
    """Curated, cited rules. Each edge keeps its source URL and a verbatim quote."""
    # A held visa/permit admits its holder to the country (or area) that issued it.
    db.execute("""UNWIND $rows AS r MATCH (c:Country {code: r.code}) MERGE (doc:Document {kind: r.doc})
        CREATE (doc)-[:UNLOCKS {passports: [], access: 'free', days: null, conditions: 'issued by this country',
            source_url: null, source_type: 'issuer', quote: null, checked_on: null}]->(c)""",
               {"rows": [{"doc": d, "code": c} for d, cs in ISSUER.items() for c in cs]})
    unlocks = [{**r, "passports": [] if r["passports"].strip() == "*" else split(r["passports"]),
                "days": int(r["days"]) if r["days"].strip().isdigit() else None}
               for r in read_rules("unlocks.csv")]
    db.execute("""UNWIND $rows AS r MATCH (d:Country {code: r.destination})
        MERGE (doc:Document {kind: r.document})
        CREATE (doc)-[:UNLOCKS {passports: r.passports, access: r.access, days: r.days,
            conditions: r.conditions, source_url: r.source_url, source_type: r.source_type,
            quote: r.quote, checked_on: r.checked_on}]->(d)""", {"rows": unlocks})

    transit = [{**r, "exempt": split(r["exempt_documents"])} for r in read_rules("transit.csv")]
    db.execute("""UNWIND $rows AS r MATCH (pc:Country {code: r.passport}), (hub:Country {code: r.transit_country})
        CREATE (pc)-[:TRANSIT_VISA {needs: r.needs, exempt: r.exempt, source_url: r.source_url,
            source_type: r.source_type, quote: r.quote, checked_on: r.checked_on}]->(hub)""", {"rows": transit})

    db.execute("MATCH (c:Country) SET c.no_sterile_transit = false")
    db.execute("""UNWIND $rows AS r MATCH (c:Country {code: r.country})
        SET c.no_sterile_transit = true, c.transit_rule = r.rule, c.transit_source = r.source_url,
            c.transit_quote = r.quote""",
               {"rows": list({r["country"]: r for r in reversed(read_rules("no_sterile_transit.csv"))}.values())})
    # ^ one rule per country: the first row in the file wins


def build(store=STORE):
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
    load_rules(db)
    counts = db.execute("""MATCH (c:Country) WITH count(c) AS countries
        MATCH (a:Airport) WITH countries, count(a) AS airports
        MATCH ()-[e:ENTRY]->() WITH countries, airports, count(e) AS entry_rules
        MATCH ()-[f:FLIGHT]->() RETURN countries, airports, entry_rules, count(f) AS flights""")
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
