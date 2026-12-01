"""Tiny synthetic world: run with `python tests/test_queries.py` (or pytest, if installed)."""
import relate

from borderless import queries as Q

WORLD = """
CREATE (a:Country {code:'AA', name:'Alpha'}),
       (b:Country {code:'BB', name:'Beta'}),
       (h:Country {code:'HH', name:'Hubland'}),
       (u:Country {code:'US', name:'Ustates'}),
       (m:Country {code:'MM', name:'Meetland'}),
       (:TransitRule {kind:'no_airside', rule:'no airside transit'})-[:AT]->(u),
       (a)-[:ENTRY {access:'free'}]->(m), (b)-[:ENTRY {access:'required'}]->(m),
       (a)-[:ENTRY {access:'required'}]->(u), (b)-[:ENTRY {access:'required'}]->(u),
       (doc:Document {kind:'US visa'})-[:GRANTS]->(mr:EntryRule {access:'free', any_passport:true})-[:INTO]->(m),
       (mr)-[:CITES {quote:'q', ord:0}]->(:Source {url:'https://mm.gov', type:'official'}),
       (b)-[:SUBJECT_TO]->(t:TransitRule {kind:'atv', needs:'atv'})-[:AT]->(h), (doc)-[:EXEMPTS]->(t),
       (t)-[:CITES {quote:'atv', ord:0}]->(:Source {url:'https://hh.gov', type:'official'}),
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


def test_passport_specific_rule_needs_an_edge_for_that_passport():
    db = world(["UK visa"])
    db.execute("""MATCH (m:Country {code:'MM'}), (a:Country {code:'AA'}) MERGE (doc:Document {kind:'UK visa'})
                  CREATE (doc)-[:GRANTS]->(r:EntryRule {access:'free', any_passport:false})-[:INTO]->(m),
                         (r)-[:FOR]->(a)""")
    assert Q.meet(db, "t") == []  # the rule is FOR Alpha passports, Bob holds a Beta passport
    db.execute("MATCH (r:EntryRule {any_passport:false}), (b:Country {code:'BB'}) CREATE (r)-[:FOR]->(b)")
    assert [r["code"] for r in Q.meet(db, "t")] == ["MM"]


def test_unlock_suggests_the_document():
    top = Q.unlock(world(), "t")[0]
    assert (top["member"], top["document"], top["adds"]) == ("Bob", "US visa", ["Meetland"])


def test_unlock_counts_members_who_enter_by_document():
    # Cara (AA) needs a visa for Ustates? no: add a rule so Ustates opens to US-visa holders of any passport,
    # Bob holds one, Ann does not: Ann's missing US visa is the only thing closing Ustates.
    db = world(["US visa"])
    db.execute("""MATCH (doc:Document {kind:'US visa'}), (u:Country {code:'US'})
                  CREATE (doc)-[:GRANTS]->(:EntryRule {access:'free', any_passport:true})-[:INTO]->(u)""")
    top = Q.unlock(db, "t")[0]
    assert top["member"] == "Ann" and "Ustates" in top["adds"]


def test_unlock_does_not_reuse_the_candidate_rule_for_others():
    # Bob enters Meetland via his US visa; a candidate UK-visa rule for Ann must still see Bob as able to go.
    db = world(["US visa"])
    db.execute("""MATCH (m:Country {code:'MM'}), (a:Country {code:'AA'}), (u:Country {code:'US'})
                  MATCH (a)-[e:ENTRY]->(m) DELETE e
                  WITH m, u CREATE (:Document {kind:'UK visa'})-[:GRANTS]->(:EntryRule {access:'free', any_passport:true})-[:INTO]->(m)""")
    found = {(r["member"], r["document"]): r["adds"] for r in Q.unlock(db, "t")}
    assert found[("Ann", "UK visa")] == ["Meetland"] and found[("Ann", "US visa")] == ["Meetland"]


def test_route_avoids_transit_visa_and_no_sterile_transit():
    db = world()
    assert Q.route(db, "t", "Ann", "MMM")[0]["airports"] == ["AAA", "HHH", "MMM"]
    # Bob: HHH needs an airport transit visa, UUU has no sterile transit and Bob can't enter Ustates
    assert Q.route(db, "t", "Bob", "MMM") == []
    assert Q.route(db, "t", "Bob", "MMM", legal=False)[0]["airports"] == ["BBB", "HHH", "MMM"]
    b = Q.blocked_layovers(db, "t", "Bob", ["HHH"])[0]
    assert b["source"] == "https://hh.gov" and b["exempt"] == ["US visa"]
    # the refusal comes back as a path through the graph: Bob -> Beta -> rule -> Hubland
    assert [n["name"] for n in b["path_nodes"]] == ["Bob", "Beta", "airport transit visa", "Hubland"]
    assert [r["type"] for r in b["path_rels"]] == ["CITIZEN_OF", "SUBJECT_TO", "AT"]
    u = Q.blocked_layovers(db, "t", "Bob", ["UUU"])[0]
    assert u["kind"] == "no_airside" and [r["type"] for r in u["path_rels"]] == ["CITIZEN_OF", "ENTRY", "AT"]
    assert u["path_rels"][1]["access"] == "required" and not u["path_rels"][2]["forward"]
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
    db.execute("""MATCH (m:Country {code:'MM'}) MERGE (doc:Document {kind:'UK visa'})
                  CREATE (doc)-[:GRANTS]->(:EntryRule {access:'evisa', any_passport:true})-[:INTO]->(m)""")
    assert Q.meet(db, "t") == []  # Bob would still have to apply for an e-visa
    w = Q.why(db, "t", "Bob", "MM")
    assert not w["can_enter"] and w["unlocks"][0]["access"] == "evisa"
    db2 = world()
    db2.execute("""MATCH (m:Country {code:'MM'}) CREATE (:Document {kind:'UK visa'})-[:GRANTS]->
                   (:EntryRule {access:'evisa', any_passport:true})-[:INTO]->(m)""")
    assert all(r["document"] != "UK visa" for r in Q.unlock(db2, "t"))


def test_why_cites_the_rule():
    w = Q.why(world(["US visa"]), "t", "Bob", "MM")
    assert w["passport_rule"] == "required" and w["unlocks"][0]["source"] == "https://mm.gov" and w["can_enter"]



def test_unchecked_layover_is_one_no_rule_covers():
    # HHH has a curated TransitRule (checked), Ann can enter Meetland; Beta has no rule and Ann can't enter it
    assert Q.unchecked_layovers(world(), "t", "Ann", ["HHH", "BBB", "MMM"]) == [{"iata": "BBB", "country": "Beta"}]


def test_rules_apply_only_on_their_dates():
    db = world(["US visa"])
    db.execute("MATCH (r:EntryRule) SET r.valid_until = '2026-12-31'")
    assert Q.why(db, "t", "Bob", "MM", on="2026-12-31")["can_enter"]
    assert not Q.why(db, "t", "Bob", "MM", on="2027-01-01")["can_enter"]
    db = world()
    db.execute("MATCH (t:TransitRule {kind: 'atv'}) SET t.valid_from = '2030-01-01'")
    assert Q.route(db, "t", "Bob", "MMM", on="2029-12-31")[0]["airports"] == ["BBB", "HHH", "MMM"]
    assert Q.route(db, "t", "Bob", "MMM", on="2030-01-01") == []

if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
    print("ok")
