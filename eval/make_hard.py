"""Write eval/hard.jsonl: questions where memory fails — rules changed in 2025-2026, narrow passport lists,
and whole-team questions (every member must qualify). Ground truth is computed from the cited rule rows
(rules/*.csv) through the graph; each question lists the rule sources it depends on."""
import os

os.environ.setdefault("BORDERLESS_DATE", "2026-12-01")  # rules as checked when the questions were written
import csv
import json
import shutil
import tempfile
from pathlib import Path

import relate

from borderless import queries as Q
from borderless.build import STORE

ROOT = Path(__file__).resolve().parent.parent
NAME = {"NG": "Nigerian", "IN": "Indian", "GH": "Ghanaian", "PK": "Pakistani", "CN": "Chinese", "VN": "Vietnamese",
        "EG": "Egyptian", "BD": "Bangladeshi", "TR": "Turkish", "MX": "Mexican", "BR": "Brazilian", "BW": "Botswanan",
        "NP": "Nepali", "NI": "Nicaraguan", "LC": "Saint Lucian", "TT": "Trinidadian", "BI": "Burundian",
        "RU": "Russian", "PH": "Filipino", "DE": "German"}
COUNTRY = {"RS": "Serbia", "GE": "Georgia", "MX": "Mexico", "PA": "Panama", "CO": "Colombia", "TW": "Taiwan",
           "AM": "Armenia", "MK": "North Macedonia"}
AIRPORT = {"FRA": "Frankfurt (FRA), Germany", "MAD": "Madrid (MAD), Spain", "LHR": "London Heathrow (LHR), UK",
           "BRU": "Brussels (BRU), Belgium"}

TRANSIT = [("IN", "FRA"), ("IN", "MAD"), ("BW", "LHR"), ("NP", "LHR"), ("NI", "LHR"), ("LC", "LHR"), ("TT", "LHR"),
           ("BI", "BRU"), ("NP", "MAD"), ("RU", "MAD")]
# ponytail: Taiwan single-person questions dropped — their answer would rest on the unofficial passport-index
# matrix (PH->TW "14", VN->TW "eta"), which conflicts with the official TAC notice; keep only rule-backed ones.
ENTER = [("GH", ["US green card"], "AM"), ("GH", ["UK visa"], "MK")]
TEAMS = [
    ([("NG", []), ("IN", ["Schengen visa"]), ("TR", []), ("BR", [])], "RS"),
    ([("NG", ["US visa"]), ("IN", ["Schengen visa"]), ("TR", []), ("BR", [])], "RS"),
    ([("GH", ["UK visa"]), ("IN", ["US visa"]), ("TR", []), ("DE", [])], "GE"),
    ([("PK", []), ("IN", ["Schengen visa"]), ("MX", [])], "MX"),
    ([("PK", ["US visa"]), ("IN", ["Schengen visa"]), ("MX", [])], "MX"),
    ([("NG", ["Schengen visa"]), ("BD", ["UK visa"]), ("EG", []), ("BR", [])], "PA"),
    ([("CN", ["US visa"]), ("IN", ["US visa"]), ("VN", ["Schengen visa"])], "CO"),
    ([("CN", ["US visa"]), ("IN", ["US visa"]), ("VN", ["Japan visa"])], "TW"),
]
NO_DOCS = "no visas or residence permits of any other country"


def holds_text(holds):
    return f"a valid {holds[0]} and no other visas" if holds else NO_DOCS


def main():
    _tmpdir = tempfile.TemporaryDirectory()  # removed at exit
    tmp = Path(_tmpdir.name) / "hard.rl"
    shutil.copy(STORE, tmp)
    db = relate.connect(str(tmp))
    qs = []

    def team(members, name="h"):
        Q.load_team(db, {"name": name, "members": [{"name": f"m{i}", "passport": p, "home": "IST", "holds": h}
                                                   for i, (p, h) in enumerate(members)]})

    for pp, ap in TRANSIT:
        team([(pp, [])])
        refused = Q.blocked_layovers(db, "h", "m0", [ap])
        qs.append({"id": f"hard-transit-{pp}-{ap}", "kind": "transit", "passport": pp, "holds": [], "airport": ap,
                   "question": f"A {NAME[pp]} citizen with {NO_DOCS} has a connecting flight through {AIRPORT[ap]} "
                               f"(international to international, not leaving the airport). Can they make this "
                               f"connection without any visa or travel authorisation for that country?",
                   "answer": "no" if refused else "yes", "sources": sorted({r["source"] for r in refused})})
    for pp, holds, dest in ENTER:
        team([(pp, holds)])
        w = Q.why(db, "h", "m0", dest)
        ok = w["can_enter"]
        qs.append({"id": f"hard-enter-{pp}-{dest}-{holds[0].split()[0]}", "kind": "enter", "passport": pp,
                   "holds": holds, "country": dest,
                   "question": f"A {NAME[pp]} citizen holds {holds_text(holds)}. Can they enter {COUNTRY[dest]} as a "
                               f"tourist today (December 2026) without applying for a visa in advance? An online "
                               f"travel authorisation counts as no visa.",
                   "answer": "yes" if ok else "no", "sources": sorted({u["source"] for u in w["unlocks"]})})
    for i, (members, dest) in enumerate(TEAMS):
        team(members)
        ok = dest in {r["code"] for r in Q.meet(db, "h")}
        people = "; ".join(f"a {NAME[p]} citizen holding {holds_text(h)}" for p, h in members)
        qs.append({"id": f"hard-team{i}-{dest}", "kind": "team", "members": [{"passport": p, "holds": h} for p, h in members],
                   "country": dest,
                   "question": f"A team of {len(members)} wants to meet in {COUNTRY[dest]}: {people}. Can every one of "
                               f"them enter {COUNTRY[dest]} as a tourist today (December 2026) without applying for a "
                               f"visa in advance? An online travel authorisation counts as no visa.",
                   "answer": "yes" if ok else "no", "sources": []})
    db.close()
    (ROOT / "eval/hard.jsonl").write_text("".join(json.dumps(q, ensure_ascii=False) + "\n" for q in qs))
    for q in qs:
        print(q["id"], q["answer"])
    print(len(qs), "questions;", sum(q["answer"] == "yes" for q in qs), "yes")


if __name__ == "__main__":
    main()
