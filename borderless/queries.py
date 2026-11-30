"""Borderless queries. Every answer is computed in Cypher over the Relate store."""
import json

OK = ["free", "voa", "eta"]  # no visa application needed before travel

# One person `p` may enter country `d`: own passport, a passport rule, or a document they hold unlocks it.
# (Inlined as a Cypher fragment because Cypher has no user functions.)
CAN_ENTER = """(
  EXISTS {{ ({p})-[:CITIZEN_OF]->({d}) }}
  OR EXISTS {{ ({p})-[:CITIZEN_OF]->(:Country)-[e:ENTRY]->({d}) WHERE e.access IN $ok }}
  OR EXISTS {{ ({p})-[:CITIZEN_OF]->(pc:Country), ({p})-[:HOLDS]->(:Document)-[u:UNLOCKS]->({d})
              WHERE size(u.passports) = 0 OR pc.code IN u.passports }}
)"""


def can_enter(p, d):
    return CAN_ENTER.format(p=p, d=d)


def load_team(db, team):
    """team: {"name": ..., "members": [{"name", "passport", "home", "holds": [...]}]}"""
    db.execute("MATCH (t:Team {name: $n}) OPTIONAL MATCH (t)<-[:MEMBER_OF]-(p) DETACH DELETE t, p",
               {"n": team["name"]})
    db.execute("""CREATE (t:Team {name: $n}) WITH t UNWIND $members AS m
        MATCH (c:Country {code: m.passport}), (h:Airport {iata: m.home})
        CREATE (t)<-[:MEMBER_OF]-(p:Person {name: m.name})-[:CITIZEN_OF]->(c), (p)-[:LIVES_NEAR]->(h)
        WITH p, m UNWIND m.holds AS kind
        MERGE (d:Document {kind: kind}) CREATE (p)-[:HOLDS]->(d)""",
               {"n": team["name"], "members": [{**m, "holds": m.get("holds", [])} for m in team["members"]]})


def meet(db, team_name):
    """Countries every member of the team can enter without applying for a visa."""
    q = f"""MATCH (:Team {{name: $team}})<-[:MEMBER_OF]-(p:Person)
    WITH collect(p) AS members
    MATCH (d:Country) WHERE all(p IN members WHERE {can_enter('p', 'd')})
    RETURN d.code AS code, d.name AS name ORDER BY name"""
    return list(db.execute(q, {"team": team_name, "ok": OK}))


def blockers(db, team_name):
    """For each member: countries where everyone else could go but this member cannot."""
    q = f"""MATCH (t:Team {{name: $team}})<-[:MEMBER_OF]-(p:Person)
    WITH t, collect(p) AS members
    UNWIND members AS m
    MATCH (d:Country)
    WHERE NOT {can_enter('m', 'd')} AND all(o IN members WHERE o = m OR {can_enter('o', 'd')})
    RETURN m.name AS member, collect(d.code) AS blocked ORDER BY size(blocked) DESC"""
    return list(db.execute(q, {"team": team_name, "ok": OK}))


def unlock(db, team_name, limit=5):
    """Which single document, held by which member, adds the most meeting countries."""
    q = f"""MATCH (t:Team {{name: $team}})<-[:MEMBER_OF]-(p:Person)
    WITH collect(p) AS members
    UNWIND members AS m
    MATCH (m)-[:CITIZEN_OF]->(pc:Country)
    MATCH (doc:Document)-[u:UNLOCKS]->(d:Country)
    WHERE NOT (m)-[:HOLDS]->(doc) AND (size(u.passports) = 0 OR pc.code IN u.passports)
      AND NOT {can_enter('m', 'd')} AND all(o IN members WHERE o = m OR {can_enter('o', 'd')})
    RETURN m.name AS member, doc.kind AS document, collect(DISTINCT d.name) AS adds
    ORDER BY size(adds) DESC LIMIT $limit"""
    return list(db.execute(q, {"team": team_name, "ok": OK, "limit": limit}))


def route(db, person, dest_iata, k=5):
    """Fastest flight paths (<=2 stops) whose layovers never need a visa this person lacks.
    A layover country blocks if it requires a transit visa for the passport (TRANSIT_VISA edge,
    unless a held document exempts it), or if it has no sterile transit and the person can't enter."""
    q = f"""MATCH (p:Person {{name: $person}})-[:LIVES_NEAR]->(a:Airport), (b:Airport {{iata: $dest}})
    MATCH (p)-[:CITIZEN_OF]->(pc:Country)
    MATCH path = (a)-[:FLIGHT]->{{1,3}}(b)
    WHERE all(x IN nodes(path)[1..-1] WHERE NOT EXISTS {{
        MATCH (x)-[:IN]->(hub:Country)
        WHERE (EXISTS {{ MATCH (pc)-[t:TRANSIT_VISA]->(hub)
                         WHERE NOT any(k IN t.exempt WHERE EXISTS {{ (p)-[:HOLDS]->(:Document {{kind: k}}) }}) }}
               OR (hub.no_sterile_transit AND NOT {can_enter('p', 'hub')}))
    }})
    WITH path, reduce(m = 0, f IN relationships(path) | m + f.minutes) + 90 * (length(path) - 1) AS minutes
    RETURN [n IN nodes(path) | n.iata] AS airports, minutes ORDER BY minutes LIMIT $k"""
    return list(db.execute(q, {"person": person, "dest": dest_iata, "ok": OK, "k": k}))


if __name__ == "__main__":
    import sys
    import relate
    db = relate.connect(sys.argv[1])
    team = json.load(open(sys.argv[2]))
    load_team(db, team)
    print("meet:", [r["name"] for r in meet(db, team["name"])])
    for b in blockers(db, team["name"]):
        print("blocker:", b["member"], len(b["blocked"]))
