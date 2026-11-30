"""borderless — where can a mixed-passport team meet, and how does everyone get there legally?"""
import argparse
import json
from pathlib import Path

import relate

from . import queries as Q
from .build import STORE, build, working_store


def fmt_minutes(m):
    return f"{m // 60}h{m % 60:02d}"


def plan(db, team_name, top):
    print(f"\n{len(Q.meet(db, team_name))} countries every member can enter without applying for a visa.")
    ranked = Q.meet_by_flight_time(db, team_name, shortlist=top)
    print(f"The {len(ranked)} closest, ranked by everyone's total legal flight time:")
    for i, c in enumerate(ranked, 1):
        stuck = f" — no legal route for {', '.join(c['no_legal_route'])}" if c["no_legal_route"] else ""
        print(f"  {i}. {c['city']}, {c['country']} ({c['airport']}) — {fmt_minutes(c['total_minutes'])} in the air{stuck}")
    if not ranked:
        return
    dest = ranked[0]
    print(f"\nRoutes to {dest['city']} ({dest['airport']}):")
    for m, pair in dest["routes"].items():
        r, fastest = pair["legal"], pair["fastest"]
        if not r:
            print(f"  {m}: no legal route with up to 2 stops")
            continue
        print(f"  {m}: {' → '.join(r['airports'])}  ({fmt_minutes(r['minutes'])})")
        if fastest and fastest["airports"] != r["airports"]:
            for b in Q.blocked_layovers(db, team_name, m, fastest["airports"][1:-1]):
                print(f"      avoided {' → '.join(fastest['airports'])}: refused at {b['iata']} ({b['country']}), "
                      f"{b['reason']} — {b['source']}")
    print("\nOne document that would open the most new meeting countries:")
    for u in Q.unlock_merged(db, team_name, 3):
        print(f"  {u['member']} + {' or '.join(u['documents'])}: +{len(u['adds'])} "
              f"({', '.join(sorted(u['adds'])[:6])}…)")


def main(argv=None):
    ap = argparse.ArgumentParser(prog="borderless", description=__doc__)
    ap.add_argument("--store", default=None, help="default: a working copy of data/borderless.rl")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("build", help="rebuild the Relate store from data/raw and rules/")
    t = sub.add_parser("team", help="load a team JSON file into the store"); t.add_argument("file")
    for name in ("meet", "blockers", "unlock", "plan"):
        s = sub.add_parser(name); s.add_argument("team"); s.add_argument("--top", type=int, default=6)
    r = sub.add_parser("route"); r.add_argument("team"); r.add_argument("person"); r.add_argument("airport")
    w = sub.add_parser("why"); w.add_argument("team"); w.add_argument("person"); w.add_argument("country")
    a = ap.parse_args(argv)

    if a.cmd == "build":
        print(build(Path(a.store) if a.store else STORE))
        return
    db = relate.connect(a.store or str(working_store()))
    if a.cmd == "team":
        team = json.load(open(a.file))
        dropped = Q.load_team(db, team)
        print(f"loaded team {team['name']} ({len(team['members']) - len(dropped)} members)")
        if dropped:
            print(f"not loaded (unknown passport code or home airport): {', '.join(dropped)}")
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
        rows = Q.route(db, a.team, a.person, a.airport.upper())
        for r in rows:
            print(f"{' → '.join(r['airports'])}  ({fmt_minutes(r['minutes'])})")
        if not rows:
            print(f"no legal route with up to 2 stops (or unknown member {a.person!r} / airport {a.airport!r})")
    elif a.cmd == "why":
        try:
            print(json.dumps(Q.why(db, a.team, a.person, a.country.upper()), indent=2, ensure_ascii=False))
        except LookupError as e:
            print(e)
    elif a.cmd == "plan":
        plan(db, a.team, a.top)
    db.close()


if __name__ == "__main__":
    main()
