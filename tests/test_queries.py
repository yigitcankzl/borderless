"""Tiny synthetic world: run with `python -m pytest tests` or `python tests/test_queries.py`."""
import relate

from borderless import queries as Q

WORLD = """
CREATE (a:Country {code:'AA', name:'Alpha', no_sterile_transit:false}),
       (b:Country {code:'BB', name:'Beta', no_sterile_transit:false}),
       (h:Country {code:'HH', name:'Hubland', no_sterile_transit:false}),
       (u:Country {code:'US', name:'Ustates', no_sterile_transit:true}),
       (m:Country {code:'MM', name:'Meetland', no_sterile_transit:false}),
       (a)-[:ENTRY {access:'free'}]->(m), (b)-[:ENTRY {access:'required'}]->(m),
       (a)-[:ENTRY {access:'required'}]->(u), (b)-[:ENTRY {access:'required'}]->(u),
       (doc:Document {kind:'US visa'})-[:UNLOCKS {passports: [], access:'free', source_url:'https://mm.gov', quote:'q'}]->(m),
       (b)-[:TRANSIT_VISA {needs:'atv', exempt:['US visa'], source_url:'https://hh.gov', quote:'atv'}]->(h),
       (pa:Airport {iata:'AAA', lat:0.0, lon:0.0, degree:3})-[:IN]->(a),
       (pb:Airport {iata:'BBB', lat:0.0, lon:1.0, degree:3})-[:IN]->(b),
       (ph:Airport {iata:'HHH', lat:0.0, lon:2.0, degree:90})-[:IN]->(h),
       (pu:Airport {iata:'UUU', lat:0.0, lon:2.5, degree:90})-[:IN]->(u),
       (pm:Airport {iata:'MMM', lat:0.0, lon:3.0, degree:3})-[:IN]->(m),
       (pa)-[:FLIGHT {minutes:60}]->(ph), (pb)-[:FLIGHT {minutes:60}]->(ph), (ph)-[:FLIGHT {minutes:60}]->(pm),
       (pb)-[:FLIGHT {minutes:100}]->(pu), (pu)-[:FLIGHT {minutes:100}]->(pm)
"""


def world(bob_holds=()):
    db = relate.connect(":memory:")
    db.execute(WORLD)
    Q.load_team(db, {"name": "t", "members": [
        {"name": "Ann", "passport": "AA", "home": "AAA"},
        {"name": "Bob", "passport": "BB", "home": "BBB", "holds": list(bob_holds)}]})
    return db


def test_meet_needs_everyone():
    assert [r["code"] for r in Q.meet(world(), "t")] == []  # Bob (BB) needs a visa for Meetland
    assert [r["code"] for r in Q.meet(world(["US visa"]), "t")] == ["MM"]  # US visa unlocks it


def test_unlock_suggests_the_document():
    top = Q.unlock(world(), "t")[0]
    assert (top["member"], top["document"], top["adds"]) == ("Bob", "US visa", ["Meetland"])


def test_unlock_counts_members_who_enter_by_document():
    # Cara (AA) needs a visa for Ustates? no: add a rule so Ustates opens to US-visa holders of any passport,
    # Bob holds one, Ann does not: Ann's missing US visa is the only thing closing Ustates.
    db = world(["US visa"])
    db.execute("""MATCH (doc:Document {kind:'US visa'}), (u:Country {code:'US'})
                  CREATE (doc)-[:UNLOCKS {passports: [], access:'free'}]->(u)""")
    top = Q.unlock(db, "t")[0]
    assert top["member"] == "Ann" and "Ustates" in top["adds"]


def test_unlock_does_not_reuse_the_candidate_rule_for_others():
    # Bob enters Meetland via his US visa; a candidate UK-visa rule for Ann must still see Bob as able to go.
    db = world(["US visa"])
    db.execute("""MATCH (m:Country {code:'MM'}), (a:Country {code:'AA'}), (u:Country {code:'US'})
                  MATCH (a)-[e:ENTRY]->(m) DELETE e
                  WITH m, u CREATE (:Document {kind:'UK visa'})-[:UNLOCKS {passports: [], access:'free'}]->(m)""")
    found = {(r["member"], r["document"]): r["adds"] for r in Q.unlock(db, "t")}
    assert found[("Ann", "UK visa")] == ["Meetland"] and found[("Ann", "US visa")] == ["Meetland"]


def test_route_avoids_transit_visa_and_no_sterile_transit():
    db = world()
    assert Q.route(db, "t", "Ann", "MMM")[0]["airports"] == ["AAA", "HHH", "MMM"]
    # Bob: HHH needs an airport transit visa, UUU has no sterile transit and Bob can't enter Ustates
    assert Q.route(db, "t", "Bob", "MMM") == []
    assert Q.route(db, "t", "Bob", "MMM", legal=False)[0]["airports"] == ["BBB", "HHH", "MMM"]
    assert Q.blocked_layovers(db, "t", "Bob", ["HHH"])[0]["source"] == "https://hh.gov"
    # a held US visa exempts him from Hubland's transit visa
    assert Q.route(world(["US visa"]), "t", "Bob", "MMM")[0]["airports"] == ["BBB", "HHH", "MMM"]


def test_route_pair_flags_the_trap():
    pair = Q.route_pair(world(), "t", "Bob", "MMM")
    assert pair["fastest"]["airports"] == ["BBB", "HHH", "MMM"] and not pair["fastest"]["legal"]
    assert pair["legal"] is None
    assert Q.route_pair(world(["US visa"]), "t", "Bob", "MMM")["legal"]["airports"] == ["BBB", "HHH", "MMM"]


def test_same_name_in_two_teams_stays_separate():
    db = world()
    Q.load_team(db, {"name": "other", "members": [{"name": "Bob", "passport": "AA", "home": "AAA"}]})
    assert Q.route(db, "other", "Bob", "MMM")[0]["airports"] == ["AAA", "HHH", "MMM"]
    assert Q.route(db, "t", "Bob", "MMM") == []


def test_evisa_unlock_does_not_count_as_no_visa():
    db = world(["UK visa"])
    db.execute("""MATCH (m:Country {code:'MM'}) MERGE (doc:Document {kind:'UK visa'}) CREATE (doc)-[:UNLOCKS
                  {passports: [], access:'evisa', source_url:'https://mm.gov/e'}]->(m)""")
    assert Q.meet(db, "t") == []  # Bob would still have to apply for an e-visa
    w = Q.why(db, "t", "Bob", "MM")
    assert not w["can_enter"] and w["unlocks"][0]["access"] == "evisa"
    db2 = world()
    db2.execute("""MATCH (m:Country {code:'MM'}) CREATE (:Document {kind:'UK visa'})-[:UNLOCKS
                   {passports: [], access:'evisa'}]->(m)""")
    assert all(r["document"] != "UK visa" for r in Q.unlock(db2, "t"))


def test_why_cites_the_rule():
    w = Q.why(world(["US visa"]), "t", "Bob", "MM")
    assert w["passport_rule"] == "required" and w["unlocks"][0]["source"] == "https://mm.gov" and w["can_enter"]


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
    print("ok")
