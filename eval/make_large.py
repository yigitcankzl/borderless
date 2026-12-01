"""Write eval/large.jsonl: 200 yes/no questions sampled (fixed seed) from the officially sourced rule rows.

  80 transit  — can this passport connect airside at this hub? (airport transit visas, documents that exempt
                you, no-airside-transit hubs such as the US and Canada)
  80 enter    — can this passport enter this country with the one document they hold? (third-country visa rules,
                each pair chosen so the passport alone is NOT enough, so the document decides)
  40 team     — can every member of a 3-5 person team enter this country?

Each category is half yes, half no. Ground truth is computed through the graph with the same queries the CLI
and MCP server use; each question lists the rule sources it rests on. Only rules with source_type=official
are sampled; questions whose answer rests on an unofficial (Wikipedia) row are skipped.
"""
import os

os.environ.setdefault("BORDERLESS_DATE", "2026-12-01")  # rules as checked when the questions were written
import csv
import json
import random
import shutil
import tempfile
from pathlib import Path

import relate

from borderless import queries as Q
from borderless.build import STORE

ROOT = Path(__file__).resolve().parent.parent
SEED = 20261201
N_TRANSIT, N_ENTER, N_TEAM = 80, 80, 40
NO_DOCS = "no visas or residence permits of any other country"
DOC_TEXT = {"US green card": "a US green card", "Canada PR": "Canadian permanent residence",
            "GCC residence permit": "a GCC (Gulf) residence permit"}


def doc_text(d):
    return DOC_TEXT.get(d, f"a valid {d}")


def holds_text(holds):
    return f"{doc_text(holds[0])} and no other visas or residence permits" if holds else NO_DOCS


def main():
    rnd = random.Random(SEED)
    _tmpdir = tempfile.TemporaryDirectory()  # removed at exit
    tmp = Path(_tmpdir.name) / "large.rl"  # never write eval teams into the committed store
    shutil.copy(STORE, tmp)
    db = relate.connect(str(tmp))
    name = {r["c"]: r["n"] for r in db.execute("MATCH (c:Country) RETURN c.code AS c, c.name AS n")}
    the = ("United ", "Netherlands", "Philippines", "Czech Republic", "Dominican Republic", "Central African",
           "Bahamas", "Gambia", "Maldives", "Comoros", "Marshall", "Solomon", "Cayman", "Turks", "Virgin")
    name = {c: ("the " + n if n.startswith(the) else n) for c, n in name.items()}
    hub = {r["cc"]: (r["iata"], r["city"]) for r in db.execute(
        "MATCH (a:Airport)-[:IN]->(c:Country) WITH c, a ORDER BY a.degree DESC "
        "WITH c, collect(a)[0] AS a RETURN c.code AS cc, a.iata AS iata, a.city AS city")}
    transit = [r for r in csv.DictReader(open(ROOT / "rules/transit.csv")) if r["source_type"] == "official"]
    unlocks = [r for r in csv.DictReader(open(ROOT / "rules/unlocks.csv")) if r["source_type"] == "official"]
    nst = sorted({r["country"] for r in csv.DictReader(open(ROOT / "rules/no_sterile_transit.csv"))})
    passports = sorted({r["passport"] for r in transit} | {p for r in unlocks for p in r["passports"].split(";") if p}
                       | {"TR", "BR", "MX", "CO", "PE", "ID", "TH", "MA", "KE", "ZA", "UA", "RU", "AR", "DE", "JP"})
    passports = [p for p in passports if p in name]
    docs = sorted({r["document"] for r in unlocks})

    def person(pp, holds):
        Q.load_team(db, {"name": "q", "members": [{"name": "x", "passport": pp, "home": "IST", "holds": holds}]})

    qs, seen = [], set()

    def add(q, key):
        if key not in seen:
            seen.add(key)
            qs.append(q)
            return True
        return False

    # ---- transit: refused pairs from the rule rows, the same pairs with an exempting document, and controls
    want = {"yes": N_TRANSIT // 2, "no": N_TRANSIT // 2}
    tries = 0
    while (want["yes"] or want["no"]) and tries < 5000:
        tries += 1
        kind = rnd.random()
        if kind < 0.45:                       # a rule row, maybe with one of its exempt documents
            r = rnd.choice(transit)
            pp, cc = r["passport"], r["transit_country"]
            ex = [d for d in r["exempt_documents"].split(";") if d]
            holds = [rnd.choice(ex)] if ex and rnd.random() < 0.5 else []
        elif kind < 0.7:                      # a no-airside-transit hub
            pp, cc = rnd.choice(passports), rnd.choice(nst)
            holds = [rnd.choice(["US visa", "Canada visa", "Schengen visa"])] if rnd.random() < 0.4 else []
        else:                                 # control: any passport at a hub that has transit rules
            pp, cc = rnd.choice(passports), rnd.choice(sorted({r["transit_country"] for r in transit}))
            holds = []
        if pp == cc or cc not in hub or pp not in name:
            continue
        person(pp, holds)
        refused = Q.blocked_layovers(db, "q", "x", [hub[cc][0]])
        ans = "no" if refused else "yes"
        srcs = sorted({x["source"] for x in refused if x["source"]})
        if not want[ans] or (refused and not srcs):
            continue
        iata, city = hub[cc]
        if add({"id": f"lg-transit-{pp}-{iata}-{'-'.join(h.replace(' ', '') for h in holds) or 'none'}",
                "kind": "transit", "passport": pp, "holds": holds, "airport": iata,
                "question": f"A citizen of {name[pp]} holding {holds_text(holds)} has a connecting flight through "
                            f"{city} ({iata}), {name[cc]}: international to international, not planning to leave the "
                            f"airport. Can they make this connection without applying for a visa for {name[cc]} in "
                            f"advance? A visa on arrival or an online travel authorisation (eTA/ESTA) counts as no "
                            f"visa; an e-visa application does not.",
                "answer": ans, "sources": srcs}, ("t", pp, cc, tuple(holds))):
            want[ans] -= 1

    # ---- enter: the passport alone is not enough; does the one held document open it?
    want = {"yes": N_ENTER // 2, "no": N_ENTER // 2}
    tries = 0
    while (want["yes"] or want["no"]) and tries < 8000:
        tries += 1
        r = rnd.choice(unlocks)
        dest = r["destination"]
        pp = rnd.choice([p for p in r["passports"].split(";") if p] or passports)
        if pp == dest or pp not in name or dest not in name:
            continue
        person(pp, [])
        if Q.why(db, "q", "x", dest)["can_enter"]:
            continue                          # passport alone works: not a document question
        holds = [r["document"] if rnd.random() < 0.5 else rnd.choice(docs)]
        person(pp, holds)
        w = Q.why(db, "q", "x", dest)
        ans = "yes" if w["can_enter"] else "no"
        srcs = sorted({u["source"] for u in w["unlocks"] if u["source"]})
        if not want[ans] or (ans == "yes" and not srcs and holds[0] not in ("US visa", "UK visa")):
            continue
        if add({"id": f"lg-enter-{pp}-{dest}-{holds[0].replace(' ', '')}", "kind": "enter", "passport": pp,
                "holds": holds, "country": dest,
                "question": f"A citizen of {name[pp]} holds {holds_text(holds)}. Can they enter {name[dest]} as a "
                            f"tourist today (December 2026) without applying for a visa in advance? A visa on "
                            f"arrival or an online travel authorisation (eTA) counts as no visa; an e-visa "
                            f"application does not.",
                "answer": ans, "sources": srcs}, ("e", pp, dest, holds[0])):
            want[ans] -= 1

    # ---- team: every member must qualify
    dests = sorted({r["destination"] for r in unlocks if r["destination"] in name})
    want = {"yes": N_TEAM // 2, "no": N_TEAM // 2}
    tries = 0
    while (want["yes"] or want["no"]) and tries < 3000:
        tries += 1
        dest = rnd.choice(dests)
        members = [(p, [rnd.choice(docs)] if rnd.random() < 0.5 else [])
                   for p in rnd.sample([p for p in passports if p != dest], rnd.randint(3, 5))]
        Q.load_team(db, {"name": "q", "members": [{"name": f"m{i}", "passport": p, "home": "IST", "holds": h}
                                                  for i, (p, h) in enumerate(members)]})
        ans = "yes" if dest in {x["code"] for x in Q.meet(db, "q")} else "no"
        if not want[ans]:
            continue
        people = "; ".join(f"a citizen of {name[p]} holding {holds_text(h)}" for p, h in members)
        if add({"id": f"lg-team{len(qs)}-{dest}", "kind": "team", "country": dest,
                "members": [{"passport": p, "holds": h} for p, h in members],
                "question": f"A team of {len(members)} wants to meet in {name[dest]}: {people}. Can every one of them "
                            f"enter {name[dest]} as a tourist today (December 2026) without applying for a visa in "
                            f"advance? A visa on arrival or an online travel authorisation (eTA) counts as no visa; "
                            f"an e-visa application does not.",
                "answer": ans, "sources": []}, ("m", dest, tuple(sorted((p, tuple(h)) for p, h in members)))):
            want[ans] -= 1

    db.close()
    rnd.shuffle(qs)
    (ROOT / "eval/large.jsonl").write_text("".join(json.dumps(q, ensure_ascii=False) + "\n" for q in qs))
    for k in ("transit", "enter", "team"):
        sub = [q for q in qs if q["kind"] == k]
        print(f"{k}: {len(sub)} ({sum(q['answer'] == 'yes' for q in sub)} yes)")
    print(len(qs), "questions")


if __name__ == "__main__":
    main()
