"""How often is the fastest flight a trap? Computed from the Borderless graph, written to web/stats.json.

For each passport: fly from that country's busiest airport to the busiest airport of every country the
passport can enter without a visa application (own country excluded). For each trip, route_pair
returns the fastest path (up to two stops) and the fastest legal one. A trip counts as a trap when the
fastest path has a layover that refuses this passport (transit visa, or a no-airside-transit hub the
passport can't enter).

  python scripts/stats.py            # ~a few minutes
"""
import json
import shutil
import tempfile
import time
from pathlib import Path

import relate

from borderless import queries as Q
from borderless.build import STORE

ROOT = Path(__file__).resolve().parent.parent
PASSPORTS = ["NG", "GH", "IN", "PK", "TR", "CN", "EG", "CO", "MX", "BR", "ID", "DE"]


def main():
    _tmpdir = tempfile.TemporaryDirectory()  # removed at exit
    tmp = Path(_tmpdir.name) / "stats.rl"  # never write into the committed store
    shutil.copy(STORE, tmp)
    db = relate.connect(str(tmp))
    hubs = [dict(r) for r in db.execute(  # each country's busiest airport
        "MATCH (a:Airport)-[:IN]->(c:Country) WITH c, a ORDER BY a.degree DESC "
        "WITH c, collect(a)[0] AS a RETURN a.iata AS iata, c.code AS cc")]
    out, t0 = [], time.time()
    for pp in PASSPORTS:
        home = list(db.execute("MATCH (a:Airport)-[:IN]->(:Country {code: $cc}) RETURN a.iata AS iata, a.city AS city "
                          "ORDER BY a.degree DESC LIMIT 1", {"cc": pp}))[0]
        team = f"stats-{pp}"
        Q.load_team(db, {"name": team, "members": [{"name": "x", "passport": pp, "home": home["iata"], "holds": []}]})
        ok = {r["code"] for r in Q.meet(db, team)} - {pp}
        trips = traps = no_legal = 0
        examples = []
        for h in hubs:
            if h["cc"] not in ok or h["iata"] == home["iata"]:
                continue
            r = Q.route_pair(db, team, "x", h["iata"])
            if not r["fastest"]:
                continue
            trips += 1
            if not r["fastest"]["legal"]:
                traps += 1
                no_legal += r["legal"] is None
                if len(examples) < 3:
                    examples.append({"fastest": r["fastest"]["airports"],
                                     "legal": r["legal"] and r["legal"]["airports"],
                                     "extra_minutes": r["legal"] and r["legal"]["minutes"] - r["fastest"]["minutes"]})
        name = list(db.execute("MATCH (c:Country {code: $cc}) RETURN c.name AS n", {"cc": pp}))[0]["n"]
        out.append({"passport": pp, "name": name, "from": home["iata"], "trips": trips, "traps": traps,
                    "no_legal_route": no_legal, "examples": examples})
        print(f"{pp} from {home['iata']}: {traps}/{trips} fastest routes refused ({no_legal} with no legal route) "
              f"[{time.time() - t0:.0f}s]", flush=True)
    (ROOT / "web" / "stats.json").write_text(json.dumps({
        "method": __doc__.strip().split("\n\n")[1], "passports": out}, indent=1))


if __name__ == "__main__":
    main()
