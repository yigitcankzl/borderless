"""Write eval/questions.jsonl: yes/no travel questions whose ground truth is a cited official rule.
Entry "yes" answers come from rules/unlocks.csv, transit "no" answers from rules/transit.csv and
rules/no_sterile_transit.csv; "no-entry" and "transit-ok" answers cite the passport-index matrix /
the absence of a transit rule (weaker evidence, marked as such)."""
import os

os.environ.setdefault("BORDERLESS_DATE", "2026-12-01")  # rules as checked when the questions were written
import csv
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
U = list(csv.DictReader(open(ROOT / "rules/unlocks.csv")))
T = list(csv.DictReader(open(ROOT / "rules/transit.csv")))
N = {r["country"]: r for r in csv.DictReader(open(ROOT / "rules/no_sterile_transit.csv"))}
HUB = {"DE": "FRA", "NL": "AMS", "FR": "CDG", "ES": "MAD", "GB": "LHR", "US": "ATL", "TR": "IST"}
NAME = {"NG": "Nigerian", "IN": "Indian", "GH": "Ghanaian", "PK": "Pakistani", "CN": "Chinese", "VN": "Vietnamese",
        "EG": "Egyptian", "BD": "Bangladeshi", "TR": "Turkish", "MX": "Mexican", "ET": "Ethiopian", "BR": "Brazilian",
        "LK": "Sri Lankan"}
COUNTRY = {"GE": "Georgia", "MX": "Mexico", "RS": "Serbia", "PA": "Panama", "AR": "Argentina", "CL": "Chile",
           "CO": "Colombia", "BS": "the Bahamas", "PH": "the Philippines", "MK": "North Macedonia", "QA": "Qatar",
           "DO": "the Dominican Republic"}

ENTER_YES = [("NG", "US visa", "GE"), ("IN", "Schengen visa", "MX"), ("GH", "UK visa", "RS"), ("PK", "US visa", "PA"),
             ("IN", "US visa", "AR"), ("CN", "US visa", "CL"), ("VN", "Schengen visa", "CO"), ("IN", "US visa", "BS"),
             ("IN", "UK visa", "PH"), ("NG", "Schengen visa", "MK"), ("EG", "US visa", "QA"), ("BD", "UK visa", "DO")]
ENTER_NO = [("GH", "GE"), ("NG", "RS"), ("PK", "MX"), ("IN", "PA")]
TRANSIT = [("NG", "DE"), ("TR", "DE"), ("IN", "DE"), ("MX", "US"), ("GH", "GB"), ("PK", "FR"), ("ET", "ES"),
           ("BR", "DE"), ("NG", "TR"), ("TR", "NL")]


def unlock_row(pp, doc, dest):
    for r in U:
        if r["document"] == doc and r["destination"] == dest and (r["passports"].strip() == "*" or pp in r["passports"].split(";")):
            return r
    raise SystemExit(f"no unlock rule for {pp} {doc} {dest}")


qs = []
for pp, doc, dest in ENTER_YES:
    r = unlock_row(pp, doc, dest)
    qs.append({"id": f"enter-{pp}-{doc.split()[0]}-{dest}", "kind": "enter", "passport": pp, "holds": [doc], "country": dest,
               "question": f"A {NAME[pp]} citizen holds a valid {doc} and no other visas. Can they enter {COUNTRY[dest]} "
                           f"as a tourist without applying for a visa in advance (an online travel authorisation counts as no visa)?",
               "answer": "yes", "source": r["source_url"], "quote": r["quote"], "evidence": r["source_type"]})
for pp, dest in ENTER_NO:
    qs.append({"id": f"enter-{pp}-none-{dest}", "kind": "enter", "passport": pp, "holds": [], "country": dest,
               "question": f"A {NAME[pp]} citizen holds no visas or residence permits of any other country. Can they enter "
                           f"{COUNTRY[dest]} as a tourist without applying for a visa in advance (an online travel authorisation counts as no visa)?",
               "answer": "no", "source": "passport-index matrix 2026-03 (visa required) and no matching unlock rule",
               "quote": "", "evidence": "dataset"})
for pp, hub in TRANSIT:
    rows = [r for r in T if r["passport"] == pp and r["transit_country"] == hub]
    blocked = bool(rows) or hub in N
    src = rows[0] if rows else N.get(hub)
    qs.append({"id": f"transit-{pp}-{HUB[hub]}", "kind": "transit", "passport": pp, "holds": [], "airport": HUB[hub],
               "question": f"A {NAME[pp]} citizen with no visas or residence permits of any other country has a connecting "
                           f"flight through {HUB[hub]} airport (international to international, not leaving the airport). "
                           f"Can they make this connection without any visa or travel authorisation for that country?",
               "answer": "no" if blocked else "yes",
               "source": src["source_url"] if src else "no transit-visa rule for this nationality in the cited lists",
               "quote": src["quote"] if src else "", "evidence": src["source_type"] if src else "absence"})

out = ROOT / "eval/questions.jsonl"
out.write_text("".join(json.dumps(q, ensure_ascii=False) + "\n" for q in qs))
print(len(qs), "questions;", sum(q["answer"] == "yes" for q in qs), "yes /", sum(q["answer"] == "no" for q in qs), "no")
