"""borderless — where can a mixed-passport team meet, and how does everyone get there legally?"""
import argparse
import json
import os
import re
import sys
from pathlib import Path

import relate

from . import queries as Q
from .build import STORE, build, working_store


def fmt_minutes(m):
    return f"{m // 60}h{m % 60:02d}"


def fmt_path(b):
    """A refusal path as Cypher returned it: (Juan)-[:CITIZEN_OF]->(Mexico)-[:ENTRY {required}]->(...)"""
    out = ""
    for i, n in enumerate(b["path_nodes"]):
        out += f"(:{n['label']} {n['name']})" if n["label"] == "TransitRule" else f"({n['name']})"
        if i < len(b["path_rels"]):
            r = b["path_rels"][i]
            rel = f"[:{r['type']}{' {' + r['access'] + '}' if r['access'] else ''}]"
            out += f"-{rel}->" if r["forward"] else f"<-{rel}-"
    return out


def print_refusals(db, team_name, person, fastest, indent="      "):
    for b in Q.blocked_layovers(db, team_name, person, fastest["airports"][1:-1]):
        print(f"{indent}avoided {' → '.join(fastest['airports'])} ({fmt_minutes(fastest['minutes'])}): refused at "
              f"{b['iata']} ({b['country']}), {b['reason']} — {b['source']}")
        print(f"{indent}  path: {fmt_path(b)}")
        if b["fixes"]:
            print(f"{indent}  would be legal with: {', '.join(b['fixes'])}")


ACCESS = {"free": "visa free", "voa": "visa on arrival", "eta": "electronic travel authorisation",
          "evisa": "e-visa (apply online first)", "required": "visa required", "banned": "no admission"}


def print_why(person, w):
    verdict = "can enter without applying for a visa" if w["can_enter"] else "needs a visa"
    print(f"{person} ({w['passport']} passport) → {w['destination']}: {verdict}")
    if w["citizen"]:
        print("  citizen")
    elif w["passport_rule"]:
        days = f", {w['passport_days']} days" if w["passport_days"] else ""
        print(f"  passport rule: {ACCESS.get(w['passport_rule'], w['passport_rule'])}{days} (Passport Index)")
    for u in w["unlocks"]:
        days = f", {u['days']} days" if u["days"] else ""
        when = "".join(f", {w_} {u[k]}" for k, w_ in (("valid_from", "from"), ("valid_until", "until")) if u.get(k))
        print(f"  with {u['document']}: {ACCESS.get(u['access'], u['access'])}{days}{when}")
        if u["conditions"]:
            print(f"    conditions: {u['conditions']}")
        print(f"    \"{u['quote']}\"\n    source: {u['source']}")


def print_unchecked(db, team_name, person, route, indent="      "):
    for u in Q.unchecked_layovers(db, team_name, person, route["airports"][1:-1]):
        print(f"{indent}unchecked: layover at {u['iata']} ({u['country']}) has no curated transit rule; "
              "airside transit assumed allowed, confirm with the airline")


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
        print_unchecked(db, team_name, m, r)
        if fastest and fastest["airports"] != r["airports"]:
            print_refusals(db, team_name, m, fastest)
    print("\nOne document that would open the most new meeting countries:")
    for u in Q.unlock_merged(db, team_name, 3):
        print(f"  {u['member']} + {' or '.join(u['documents'])}: +{len(u['adds'])} "
              f"({', '.join(sorted(u['adds'])[:6])}…)")


def main(argv=None):
    ap = argparse.ArgumentParser(prog="borderless", description=__doc__)
    ap.add_argument("--store", default=None, help="default: a working copy of data/borderless.rl")
    ap.add_argument("--on", default=None, metavar="YYYY-MM-DD",
                    help="travel date the curated rules are judged on (default: today)")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("build", help="rebuild the Relate store from data/raw and rules/")
    t = sub.add_parser("team", help="load a team JSON file into the store"); t.add_argument("file")
    for name, h in (("plan", "where to meet, everyone's legal route, the one visa that opens the most"),
                    ("meet", "the closest countries every member can enter, by total distance"),
                    ("blockers", "per member: countries everyone else could enter but they can't"),
                    ("unlock", "which single document, for whom, opens the most meeting countries")):
        s = sub.add_parser(name, help=h); s.add_argument("team"); s.add_argument("--top", type=int, default=6)
    r = sub.add_parser("route", help="one member's legal routes to an airport, and any refused faster one")
    r.add_argument("team"); r.add_argument("person"); r.add_argument("airport", help="IATA code or a city name")
    w = sub.add_parser("why", help="whether a member can enter a country, and the rule that decides, with its source")
    w.add_argument("team"); w.add_argument("person"); w.add_argument("country", help="ISO code (GE) or a name")
    f = sub.add_parser("find", help="airports and countries by name, typos allowed (full-text index)")
    f.add_argument("text")
    q = sub.add_parser("sources", help="curated rules whose source says this (full-text search of the quotes)")
    q.add_argument("text")
    x = sub.add_parser("whatif", help="the plan if a member held one more document, in a rolled-back transaction")
    x.add_argument("team"); x.add_argument("person"); x.add_argument("document", help='e.g. "US visa"')
    x.add_argument("airport", nargs="?", help="also compare this member's route to this airport")
    a = ap.parse_args(argv)
    if a.on:
        if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", a.on):
            ap.error("--on takes a date as YYYY-MM-DD")
        os.environ["BORDERLESS_DATE"] = a.on

    if a.cmd == "build":
        print(build(Path(a.store) if a.store else STORE))
        return
    db = relate.connect(a.store or str(working_store()))
    try:
        run(db, a)
    except LookupError as e:
        db.close()
        sys.exit(f"borderless: {e}")
    db.close()


def check(db, team, person=None):
    names = Q.members(db, team)
    if not names:
        raise LookupError(f"no team {team!r}; load one with `borderless team <file.json>`")
    if person is not None and person not in names:
        raise LookupError(f"no member {person!r} in team {team!r}; members: {', '.join(names)}")


def place(db, text, kind):
    """An IATA / ISO code as typed, or the best full-text match for a name ("marakesh" -> RAK)."""
    code = text.upper()
    if kind == "Airport" and list(db.execute("MATCH (a:Airport {iata: $c}) RETURN a", {"c": code})):
        return code
    if kind == "Country" and list(db.execute("MATCH (c:Country {code: $c}) RETURN c", {"c": code})):
        return code
    hits = [h for h in Q.find_place(db, text, 10) if h["kind"] == kind]
    if not hits:
        raise LookupError(f"no {kind.lower()} matches {text!r}")
    h = hits[0]
    print(f"({text!r} → {h['code']}: {h['city'] or h['name']}{', ' + h['country'] if h['country'] else ''})")
    return h["code"]


def run(db, a):
    if a.cmd not in ("team", "build", "find", "sources"):
        check(db, a.team, getattr(a, "person", None))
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
            n = len(b["blocked"])
            print(f"{b['member']}: blocks {n} {'country' if n == 1 else 'countries'} the rest could enter")
    elif a.cmd == "unlock":
        for u in Q.unlock(db, a.team, a.top):
            print(f"{u['member']} + {u['document']}: +{len(u['adds'])} — {', '.join(u['adds'])}")
    elif a.cmd == "route":
        a.airport = place(db, a.airport, "Airport")
        dest = list(db.execute("MATCH (:Airport {iata: $i})-[:IN]->(c:Country) RETURN c.code AS code, c.name AS name",
                               {"i": a.airport}))
        if not Q.why(db, a.team, a.person, dest[0]["code"])["can_enter"]:
            print(f"note: {a.person} cannot enter {dest[0]['name']} without applying for a visa "
                  f"(see `borderless why {a.team} {a.person} {dest[0]['code']}`); layovers judged below")
        rows = Q.route(db, a.team, a.person, a.airport.upper())
        for r in rows:
            print(f"{' → '.join(r['airports'])}  ({fmt_minutes(r['minutes'])})")
            print_unchecked(db, a.team, a.person, r, indent="  ")
        if not rows:
            print("no legal route with up to 2 stops")
        fastest = Q.route_pair(db, a.team, a.person, a.airport.upper())["fastest"]
        if fastest and (not rows or fastest["airports"] != rows[0]["airports"]):
            print_refusals(db, a.team, a.person, fastest, indent="")
    elif a.cmd == "why":
        print_why(a.person, Q.why(db, a.team, a.person, place(db, a.country, "Country")))
    elif a.cmd == "find":
        for h in Q.find_place(db, a.text, 8):
            where = f"{h['city']}, {h['country']}, {h['routes']} routes" if h["kind"] == "Airport" else "country"
            print(f"{h['code']:4} {h['name']} ({where})")
    elif a.cmd == "sources":
        for h in Q.search_sources(db, a.text):
            docs = f" via {', '.join(h['documents'])}" if h["documents"] else ""
            print(f"{h['rule']} → {h['country']}{docs} ({h['rules']} rule{'s' if h['rules'] > 1 else ''})")
            print(f"  \"{h['quote']}\"\n  {h['source']}")
    elif a.cmd == "whatif":
        dest = a.airport and place(db, a.airport, "Airport")
        w = Q.what_if(db, a.team, a.person, a.document, dest)
        print(f"{a.person} + {a.document}: {w['meet_before']} → {w['meet_after']} countries everyone can enter")
        if w["opens"]:
            print(f"  opens: {', '.join(w['opens'])}")
        if w["closes"]:
            print(f"  closes: {', '.join(w['closes'])}")
        for k in ("route_before", "route_after") if dest else ():
            r = w[k]["legal"]
            legs = f"{' → '.join(r['airports'])} ({fmt_minutes(r['minutes'])})" if r else "no legal route"
            print(f"  {k.replace('_', ' ')}: {legs}")
        print("  (computed in a transaction that was rolled back; the store is unchanged)")
    elif a.cmd == "plan":
        plan(db, a.team, a.top)


if __name__ == "__main__":
    main()
