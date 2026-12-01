"""Why the route query spells out its legs: timings behind the README's routing notes.

  python scripts/bench_routes.py [trips]     # default 60 random trips, fixed seed, a few minutes

Compares, on the same random trips (busiest airport of one country to the busiest airport of another,
one of 8 passports, no documents held):
  route_pair   the shipped query: 1/2/3-leg paths in a CALL subquery, each distinct layover judged once
  per_path     the same paths, but every path's layovers judged inside the path filter (the `route` query)
  qpp          a quantified path pattern, (a) ((:Airport)-[:FLIGHT]->(y) WHERE y = b OR y.degree >= 60){1,3} (b),
               with the same per-path legality filter
and reports total time and how often each finds a legal route that is slower than route_pair's.
"""
import random
import shutil
import sys
import tempfile
import time
from pathlib import Path

import relate

from borderless import queries as Q
from borderless.build import STORE

QPP = Q.QUERIES["route"].replace(
    Q.QUERIES["route"][Q.QUERIES["route"].index("CALL (a, b) {"):Q.QUERIES["route"].index("WITH p, pc, path")],
    "MATCH path = (a) ((:Airport)-[:FLIGHT]->(y:Airport) WHERE y = b OR y.degree >= 60){1,3} (b)\n")


def main(n=60):
    tmpdir = tempfile.TemporaryDirectory()
    tmp = Path(tmpdir.name) / "bench.rl"
    shutil.copy(STORE, tmp)
    db = relate.connect(str(tmp))
    hubs = [r["iata"] for r in db.execute(
        "MATCH (a:Airport)-[:IN]->(c:Country) WITH c, a ORDER BY a.degree DESC "
        "WITH c, collect(a)[0] AS a WHERE a.degree >= 20 RETURN a.iata AS iata ORDER BY iata")]
    rnd = random.Random(7)
    passports = ["NG", "GH", "IN", "PK", "TR", "CN", "MX", "CO"]
    trips = [(rnd.choice(passports), *rnd.sample(hubs, 2)) for _ in range(n)]
    t = {"route_pair": 0.0, "per_path": 0.0, "qpp": 0.0}
    worse = {"per_path": 0, "qpp": 0}
    for i, (pp, home, dest) in enumerate(trips):
        Q.load_team(db, {"name": "bench", "members": [{"name": "x", "passport": pp, "home": home}]})
        s = time.time(); pair = Q.route_pair(db, "bench", "x", dest); t["route_pair"] += time.time() - s
        best = pair["legal"]["minutes"] if pair["legal"] else None
        for name, q in (("per_path", Q.QUERIES["route"]), ("qpp", QPP)):
            s = time.time()
            rows = list(db.execute(q, {"ok": Q.OK, "on": Q.today(), "team": "bench", "person": "x", "dest": dest, "k": 1, "legal": True}))
            t[name] += time.time() - s
            got = rows[0]["minutes"] if rows else None
            if got != best:
                worse[name] += 1
        print(f"{i + 1}/{n} {pp} {home}->{dest}", end="\r", file=sys.stderr)
    print(f"{n} trips (seed 7)")
    for name, secs in t.items():
        extra = f", different legal route on {worse[name]} trips" if name in worse else ""
        print(f"  {name:10s} {secs:6.1f} s total{extra}")


if __name__ == "__main__":
    main(int(sys.argv[1]) if len(sys.argv) > 1 else 60)
