"""borderless — where can a mixed-passport team meet, and how does everyone get there legally?"""
import argparse
import json
from pathlib import Path

import relate

from . import queries as Q
from .build import STORE, build


def fmt_minutes(m):
    return f"{m // 60}h{m % 60:02d}"


def plan(db, team_name, top):
    cities = Q.meet_ranked(db, team_name, top)
    print(f"\n{len(Q.meet(db, team_name))} countries every member can enter without applying for a visa.")
    print("Closest for the whole team:")
    for i, c in enumerate(cities, 1):
        print(f"  {i}. {c['city']}, {c['country']} ({c['airport']}) — {c['total_km']:,} km total")
    if not cities:
        return
    dest = cities[0]
    print(f"\nRoutes to {dest['city']} ({dest['airport']}):")
    members = [r["name"] for r in db.execute(
        "MATCH (:Team {name: $t})<-[:MEMBER_OF]-(p) RETURN p.name AS name ORDER BY name", {"t": team_name})]
    for m in members:
        pair = Q.route_pair(db, team_name, m, dest["airport"])
        r, fastest = pair["legal"], pair["fastest"]
        if not r:
            print(f"  {m}: no legal route with up to 2 stops")
            continue
        print(f"  {m}: {' → '.join(r['airports'])}  ({fmt_minutes(r['minutes'])})")
        if fastest and fastest["airports"] != r["airports"]:
            for b in Q.blocked_layovers(db, team_name, m, fastest["airports"][1:-1]):
                print(f"      avoided {b['iata']} ({b['country']}): {b['reason']} — {b['source']}")
    print("\nOne document that would open the most new meeting countries:")
    for u in Q.unlock(db, team_name, 3):
        print(f"  {u['member']} + {u['document']}: +{len(u['adds'])} ({', '.join(u['adds'][:6])}…)")


def main(argv=None):
    ap = argparse.ArgumentParser(prog="borderless", description=__doc__)
    ap.add_argument("--store", default=str(STORE))
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("build", help="rebuild the Relate store from data/raw and rules/")
    t = sub.add_parser("team", help="load a team JSON file into the store"); t.add_argument("file")
    for name in ("meet", "blockers", "unlock", "plan"):
        s = sub.add_parser(name); s.add_argument("team"); s.add_argument("--top", type=int, default=10)
    r = sub.add_parser("route"); r.add_argument("team"); r.add_argument("person"); r.add_argument("airport")
    w = sub.add_parser("why"); w.add_argument("team"); w.add_argument("person"); w.add_argument("country")
    a = ap.parse_args(argv)

    if a.cmd == "build":
        print(build(Path(a.store)))
        return
    db = relate.connect(a.store)
    if a.cmd == "team":
        team = json.load(open(a.file))
        Q.load_team(db, team)
        print(f"loaded team {team['name']} ({len(team['members'])} members)")
    elif a.cmd == "meet":
        for c in Q.meet_ranked(db, a.team, a.top):
            print(f"{c['city']}, {c['country']} ({c['airport']}) — {c['total_km']:,} km total")
    elif a.cmd == "blockers":
        for b in Q.blockers(db, a.team):
            print(f"{b['member']}: blocks {len(b['blocked'])} countries the rest could enter")
    elif a.cmd == "unlock":
        for u in Q.unlock(db, a.team, a.top):
            print(f"{u['member']} + {u['document']}: +{len(u['adds'])} — {', '.join(u['adds'])}")
    elif a.cmd == "route":
        for r in Q.route(db, a.team, a.person, a.airport.upper()):
            print(f"{' → '.join(r['airports'])}  ({fmt_minutes(r['minutes'])})")
    elif a.cmd == "why":
        print(json.dumps(Q.why(db, a.team, a.person, a.country.upper()), indent=2, ensure_ascii=False))
    elif a.cmd == "plan":
        plan(db, a.team, a.top)
    db.close()


if __name__ == "__main__":
    main()
