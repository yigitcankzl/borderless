"""Borderless MCP server: lets an AI agent plan a mixed-passport meetup on the Relate graph instead of
guessing visa rules. Every tool answers from the graph and returns the source of each rule it used.

Run: `borderless-mcp` (stdio). Store: $BORDERLESS_STORE or a working copy of data/borderless.rl;
BORDERLESS_STORE=private gives each server process its own throwaway copy (parallel agents in the eval).
BORDERLESS_LOG=<file> appends one JSON line per tool call (the eval uses it to show the agent used the tools).
"""
import asyncio
import json
import os
import re
import shutil
import signal
import sys
import tempfile
import time
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor

import relate
from mcp.server.mcpserver import MCPServer

from . import queries as Q
from .build import STORE, working_store

DOCUMENTS = ["US visa", "US green card", "Schengen visa", "Schengen residence permit", "UK visa",
             "UK residence permit", "Canada visa", "Canada PR", "Japan visa", "Australia visa", "Ireland visa",
             "GCC residence permit"]

mcp = MCPServer(
    "borderless",
    instructions=(
        "Answer visa, transit and meetup questions only from these tools, never from memory. "
        "First call set_team. Quote the source URL of every rule you rely on. "
        "Passports and countries are ISO 3166-1 alpha-2 codes; home airports are IATA codes. "
        "Use find_place to turn a city or country name into a code. Pass travel_date (YYYY-MM-DD) when the user "
        "gives one: some rules start or expire on a date. Use what_if to test a document a member might get. "
        "Rules were checked on 2026-11-30; tell the user to confirm with the official source before booking."),
)
# Relate connections are thread-affine: open, use and close the store on one dedicated thread.
_pool = ThreadPoolExecutor(max_workers=1)
_db = None
_private = None  # throwaway store dir (BORDERLESS_STORE=private), removed on exit


def db():
    global _db
    if _db is None:
        store = os.environ.get("BORDERLESS_STORE")
        if store == "private":
            global _private
            _private = tempfile.mkdtemp()
            store = Path(_private) / "borderless.rl"
            shutil.copy(STORE, store)
        _db = relate.connect(str(store or working_store()))
    return _db


def _close():
    if _db is not None:
        _pool.submit(_db.close).result()
    if _private:
        shutil.rmtree(_private, ignore_errors=True)



async def on_db(fn, *args):
    if os.environ.get("BORDERLESS_LOG"):
        with open(os.environ["BORDERLESS_LOG"], "a") as f:
            f.write(json.dumps({"ts": time.time(), "pid": os.getpid(), "tool": fn.__name__.lstrip("_"),
                                "args": args}, default=str) + "\n")
    return await asyncio.get_running_loop().run_in_executor(_pool, fn, *args)


async def on_db_dated(fn, *args, travel_date=None):
    """on_db() for tools that take a travel date: None means today; anything but YYYY-MM-DD is an error."""
    if travel_date and not re.fullmatch(r"\d{4}-\d{2}-\d{2}", travel_date):
        return {"error": f"travel_date must be YYYY-MM-DD, got {travel_date!r}"}
    return await on_db(fn, *args, travel_date or None)


def _no_coords(path):
    return path and {k: v for k, v in path.items() if k != "coords"}


def _set_team(team, members):
    incomplete = [i for i, m in enumerate(members) if not all(m.get(k) for k in ("name", "passport", "home"))]
    if incomplete:
        return {"error": f"members at positions {incomplete} need name, passport (ISO code) and home (IATA airport)"}
    bad = [d for m in members for d in m.get("holds", []) if d not in DOCUMENTS]
    if bad:
        return {"error": f"unknown documents {bad}; use one of {DOCUMENTS}"}
    missing = Q.load_team(db(), {"name": team, "members": members})
    return {"team": team, "members": len(members) - len(missing),
            "not_loaded": missing and f"{missing}: unknown passport code or home airport"}


@mcp.tool()
def list_documents() -> list[str]:
    """Visa and residence-permit names the graph knows (for set_team `holds`)."""
    return DOCUMENTS


def _missing(team, person=None):
    """An error dict when the team (or the person in it) doesn't exist; None otherwise."""
    names = Q.members(db(), team)
    if not names:
        return {"error": f"no team {team!r}; call set_team first"}
    if person is not None and person not in names:
        return {"error": f"no member {person!r} in team {team!r}; members: {names}"}
    return None


def _where_can_we_meet(team, top, on):
    if err := _missing(team):
        return err
    everyone = Q.meet(db(), team, on=on)
    return {"countries_everyone_can_enter": [f"{r['name']} ({r['code']})" for r in everyone],
            "count": len(everyone), "travel_date": on or Q.today(),
            "closest": Q.meet_ranked(db(), team, top, on=on),
            "blockers": [{"member": b["member"], "blocks": len(b["blocked"])} for b in Q.blockers(db(), team, on=on)]}


def _plan_route(team, person, airport, on):
    if err := _missing(team, person):
        return err
    dest = list(db().execute("MATCH (:Airport {iata: $i})-[:IN]->(c:Country) RETURN c.code AS code",
                             {"i": airport.upper()}))
    if not dest:
        return {"error": f"unknown airport {airport!r}; use an IATA code"}
    home = list(db().execute("MATCH (:Team {name: $t})<-[:MEMBER_OF]-(:Person {name: $p})-[:LIVES_NEAR]->(a:Airport) "
                             "RETURN a.iata AS iata", {"t": team, "p": person}))
    if home and home[0]["iata"] == airport.upper():
        return {"error": f"{airport.upper()} is {person}'s home airport; `airport` is the destination"}
    entry = Q.why(db(), team, person, dest[0]["code"], on=on)
    pair = Q.route_pair(db(), team, person, airport.upper(), on=on)
    # `legal` judges the layovers only; entry to the destination itself is `can_enter_destination`
    out = {"can_enter_destination": entry["can_enter"], "destination_entry": entry,
           "legal": _no_coords(pair["legal"]), "fastest": _no_coords(pair["fastest"])}
    if pair["legal"]:
        out["unchecked_layovers"] = Q.unchecked_layovers(db(), team, person, pair["legal"]["airports"][1:-1], on=on)
    if pair["fastest"] and pair["fastest"] != pair["legal"]:
        out["refused_layovers"] = Q.blocked_layovers(db(), team, person, pair["fastest"]["airports"][1:-1], on=on)
    return out


def _can_transit(team, person, airport, on):
    if err := _missing(team, person):
        return err
    if not list(db().execute("MATCH (a:Airport {iata: $i}) RETURN a.iata", {"i": airport.upper()})):
        return {"error": f"unknown airport {airport!r}; use an IATA code"}
    refused = Q.blocked_layovers(db(), team, person, [airport.upper()], on=on)
    return {"airport": airport.upper(), "allowed": not refused, "refused_because": refused}


def _best_visa_to_get(team, limit, on):
    if err := _missing(team):
        return [err]
    return Q.unlock(db(), team, limit, on=on)


def _why_can_enter(team, person, country, on):
    try:
        return Q.why(db(), team, person, country.upper(), on=on)
    except LookupError as e:
        return {"error": str(e)}


def _find_place(text):
    return Q.find_place(db(), text, 8)


def _search_sources(text):
    return Q.search_sources(db(), text, 10)


def _what_if(team, person, document, airport, on):
    if err := _missing(team, person):
        return err
    if document not in DOCUMENTS:
        return {"error": f"unknown document {document!r}; use one of {DOCUMENTS}"}
    w = Q.what_if(db(), team, person, document, airport and airport.upper(), on=on)
    for k in ("route_before", "route_after"):
        if k in w:
            w[k] = {"legal": _no_coords(w[k]["legal"]), "fastest": _no_coords(w[k]["fastest"])}
    return w


@mcp.tool()
async def set_team(team: str, members: list[dict]) -> dict:
    """Create or replace a team. members: [{"name": "Kofi", "passport": "GH", "home": "ACC",
    "holds": ["US visa"]}]. `holds` uses the names from list_documents (visas/permits a person already has)."""
    return await on_db(_set_team, team, members)


@mcp.tool()
async def where_can_we_meet(team: str, top: int = 10, travel_date: str | None = None) -> dict:
    """Every country all members can enter without applying for a visa (own passport, passport rule, or a
    held document that unlocks it), the `top` closest of them by total distance from everyone's home
    airport, and which member's passport blocks the most otherwise-open countries."""
    return await on_db_dated(_where_can_we_meet, team, top, travel_date=travel_date)


@mcp.tool()
async def plan_route(team: str, person: str, airport: str, travel_date: str | None = None) -> dict:
    """Fastest flight route (up to 2 stops) from a member's home airport (set in set_team) to `airport`, the
    destination IATA code, whose layovers never need a visa they lack.
    `legal` covers the layovers only: check `can_enter_destination` (with `destination_entry`, the rule and
    its source) before telling the member the trip works. `unchecked_layovers` lists layovers of the legal
    route that no curated transit rule covers (airside transit assumed allowed there; say so).
    If the fastest route overall is not legal for them, it is returned too, with the refused layover,
    the rule, and its source."""
    return await on_db_dated(_plan_route, team, person, airport, travel_date=travel_date)


@mcp.tool()
async def can_transit(team: str, person: str, airport: str, travel_date: str | None = None) -> dict:
    """Whether a member may change planes airside at this airport (IATA code) without a visa they lack: an
    airport transit visa rule for their passport (minus held documents that exempt them), or a hub with no
    airside transit (US, Canada, ...) that they cannot enter. Returns each refusing rule with its sources, the
    refusal as a path through the graph (path_nodes, path_rels), and `fixes`: documents that would lift it."""
    return await on_db_dated(_can_transit, team, person, airport, travel_date=travel_date)


@mcp.tool()
async def best_visa_to_get(team: str, limit: int = 5, travel_date: str | None = None) -> list[dict]:
    """Which single visa or permit, given to which member, would add the most new meeting countries."""
    out = await on_db_dated(_best_visa_to_get, team, limit, travel_date=travel_date)
    return [out] if isinstance(out, dict) else out


@mcp.tool()
async def why_can_enter(team: str, person: str, country: str, travel_date: str | None = None) -> dict:
    """How (or whether) a member may enter a country: their passport rule and any held document that
    unlocks it, with conditions, validity dates, source URL and a verbatim quote."""
    return await on_db_dated(_why_can_enter, team, person, country, travel_date=travel_date)


@mcp.tool()
async def find_place(text: str) -> list[dict]:
    """Airports (IATA) and countries (ISO code) whose name matches `text`, typos allowed ("marakesh" finds RAK).
    Busiest airports first. Use it before any tool that takes an airport or country code."""
    return await on_db(_find_place, text)


@mcp.tool()
async def search_sources(text: str) -> list[dict]:
    """Curated rules whose cited official source says `text` (full-text search over the verbatim quotes), with
    the country, documents, quote and URL. For questions like "which rules rely on a residence permit?"."""
    return await on_db(_search_sources, text)


@mcp.tool()
async def what_if(team: str, person: str, document: str, airport: str | None = None,
                  travel_date: str | None = None) -> dict:
    """The team's options if `person` also held `document` (a name from list_documents): meeting countries before
    and after, the ones it opens or closes, and with `airport` (IATA) that person's route before and after.
    Computed in a database transaction that is rolled back, so nothing is saved; use set_team to keep it."""
    return await on_db_dated(_what_if, team, person, document, airport, travel_date=travel_date)


def main():
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))  # MCP clients stop servers with SIGTERM: still clean up
    try:
        mcp.run()
    finally:
        _close()  # checkpoint the store on its own thread while the pool is still alive


if __name__ == "__main__":
    main()
