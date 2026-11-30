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


def test_route_avoids_transit_visa_and_no_sterile_transit():
    db = world()
    assert Q.route(db, "Ann", "MMM")[0]["airports"] == ["AAA", "HHH", "MMM"]
    # Bob: HHH needs an airport transit visa, UUU has no sterile transit and Bob can't enter Ustates
    assert Q.route(db, "Bob", "MMM") == []
    assert Q.route(db, "Bob", "MMM", legal=False)[0]["airports"] == ["BBB", "HHH", "MMM"]
    assert Q.blocked_layovers(db, "Bob", ["HHH"])[0]["source"] == "https://hh.gov"
    # a held US visa exempts him from Hubland's transit visa
    assert Q.route(world(["US visa"]), "Bob", "MMM")[0]["airports"] == ["BBB", "HHH", "MMM"]


def test_route_pair_flags_the_trap():
    pair = Q.route_pair(world(), "Bob", "MMM")
    assert pair["fastest"]["airports"] == ["BBB", "HHH", "MMM"] and not pair["fastest"]["legal"]
    assert pair["legal"] is None
    assert Q.route_pair(world(["US visa"]), "Bob", "MMM")["legal"]["airports"] == ["BBB", "HHH", "MMM"]


def test_why_cites_the_rule():
    w = Q.why(world(["US visa"]), "Bob", "MM")
    assert w["passport_rule"] == "required" and w["unlocks"][0]["source"] == "https://mm.gov"


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
    print("ok")
