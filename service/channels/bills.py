"""
bills channel: countdown to the next Buffalo Bills game, the scoreline for a
day or two after one finishes, and a pinned live score while one is on.

Data from ESPN's public site API (free, keyless), same family as the f1
(OpenF1) and weather (Open-Meteo) channels — nothing authenticated.

Unlike ESPN's soccer feed, the NFL team schedule returns played, live and
upcoming games in one response (`?fixture=true` is ignored), so one fetch
answers all three questions. It is split by `seasontype` though: 1 is
preseason, 2 is regular season, 3 is the playoffs, and a bare request only
covers one of them. We fetch all three and merge, so a playoff game can't
be invisible just because the default response is still regular season.

Runs every five minutes and decides for itself whether there's anything
worth posting — the cron is a polling cadence, not the trigger.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from ..compose.charset import COLS
from ..compose.templates import countdown, stat
from .base import Channel, ChannelMessage, countdown_parts, expires_in
from .http import get_json

_SCHEDULE = "https://site.api.espn.com/apis/site/v2/sports/football/nfl/teams/buf/schedule"
_SEASON_TYPES = (1, 2, 3)

_RESULTS_WINDOW = timedelta(days=2)  # how long a finished result stays postable
_COUNTDOWN_HORIZON = timedelta(days=10)  # don't count down from further out than this

# Matched on abbreviation, not name: it's the stable identifier, and ESPN's
# display names are exactly the kind of string that gets reworded.
_US = "BUF"
_NAME = "BILLS"  # what the board calls us

# A live scoreline is re-confirmed every five minutes, so it only has to
# outlive a couple of missed polls. Short on purpose: if the game ends and
# the feed stops saying "in", a pinned message must not outlast the game.
_LIVE_EXPIRY_HOURS = 0.25


def _now() -> datetime:
    # Wrapper so tests can monkeypatch "now" — datetime is an immutable C
    # type and its .now() can't be patched in place. Same approach as f1.py.
    return datetime.now(timezone.utc)


def _events() -> list[dict]:
    seen: dict[object, dict] = {}
    for season_type in _SEASON_TYPES:
        payload = get_json(_SCHEDULE, seasontype=season_type)
        events = payload.get("events") if isinstance(payload, dict) else None
        if not isinstance(events, list):
            continue
        for event in events:
            if isinstance(event, dict):
                seen.setdefault(event.get("id") or event.get("date"), event)
    return list(seen.values())


def _parse(event: dict) -> tuple[datetime, dict, dict] | None:
    """(kickoff, us, them) — or None if the event isn't shaped as expected."""
    try:
        # ESPN stamps these "...Z", which fromisoformat rejects before 3.11.
        kickoff = datetime.fromisoformat(event["date"].replace("Z", "+00:00"))
        competitors = event["competitions"][0]["competitors"]
    except (KeyError, IndexError, ValueError, TypeError, AttributeError):
        return None

    us = them = None
    for c in competitors:
        if (c.get("team") or {}).get("abbreviation") == _US:
            us = c
        else:
            them = c
    if us is None or them is None:
        return None
    return kickoff, us, them


def _opponent(them: dict) -> str:
    team = them.get("team") or {}
    return (team.get("shortDisplayName") or team.get("displayName") or "").upper()


def _score(competitor: dict) -> int | None:
    """Points as an int.

    ESPN nests this as {"value": 24.0, "displayValue": "24", ...}, but has
    been seen returning a bare number too. Returning an int rather than the
    display string matters twice: comparing "10" > "9" as strings is False,
    and str(24.0) would put "24.0" on the board.
    """
    score = competitor.get("score")
    if isinstance(score, dict):
        score = score.get("value", score.get("displayValue"))
    try:
        return int(float(score))
    except (TypeError, ValueError):
        return None


def _countdown_message(events: list[dict], now: datetime) -> ChannelMessage | None:
    upcoming = []
    for event in events:
        parsed = _parse(event)
        if parsed and parsed[0] > now:
            upcoming.append(parsed)
    if not upcoming:
        return None

    kickoff, us, them = min(upcoming, key=lambda p: p[0])
    remaining = kickoff - now
    if remaining > _COUNTDOWN_HORIZON:
        return None

    # Name both sides — "BILLS VS CHARGERS" reads as a game, where a bare
    # "VS CHARGERS" makes you supply the other half yourself. VS/AT still
    # carries home or away. If a long opponent pushes this past one row,
    # drop our own name rather than truncating theirs mid-word.
    prefix = "VS" if us.get("homeAway") == "home" else "AT"
    label = f"{_NAME} {prefix} {_opponent(them)}"
    if len(label) > COLS:
        label = f"{prefix} {_opponent(them)}"[:COLS]

    number, unit = countdown_parts(remaining)
    return ChannelMessage(grid=countdown(label, number, unit), priority=20, dwell_seconds=300, expires_at=expires_in(3))


def _live_message(events: list[dict]) -> ChannelMessage | None:
    """The game currently being played, if there is one.

    Pinned, so it holds the board for the duration and nothing else gets a
    turn — a scoreline you have to wait out a weather rotation to see is
    not a live scoreline.
    """
    for event in events:
        parsed = _parse(event)
        if not parsed:
            continue
        try:
            status = event["competitions"][0]["status"]
        except (KeyError, IndexError, TypeError):
            continue
        status_type = status.get("type") or {}
        if status_type.get("state") != "in":
            continue

        _, us, them = parsed
        ours, theirs = _score(us), _score(them)
        if ours is None or theirs is None:
            continue

        # shortDetail is already compact ("11:37 - 2nd", "Halftime",
        # "End of 1st") where `detail` spells out "2nd Quarter" and would
        # overflow the 22-column row once "LIVE" is prefixed.
        clock = status_type.get("shortDetail") or status_type.get("detail") or status.get("displayClock") or ""
        label = f"LIVE {clock}".strip().upper()[:COLS]
        line = f"{_NAME} {ours}-{theirs} {_opponent(them)}"[:COLS]
        return ChannelMessage(
            grid=stat(label, line),
            priority=5,
            dwell_seconds=300,
            pinned=True,
            expires_at=expires_in(_LIVE_EXPIRY_HOURS),
        )
    return None


def _results_message(events: list[dict], now: datetime) -> ChannelMessage | None:
    played = []
    for event in events:
        parsed = _parse(event)
        if not parsed:
            continue
        try:
            if not event["competitions"][0]["status"]["type"]["completed"]:
                continue
        except (KeyError, IndexError, TypeError):
            continue
        played.append(parsed)
    if not played:
        return None

    kickoff, us, them = max(played, key=lambda p: p[0])
    if now - kickoff > _RESULTS_WINDOW:
        return None

    ours, theirs = _score(us), _score(them)
    if ours is None or theirs is None:
        return None

    if ours > theirs:
        verdict = "WON"
    elif ours < theirs:
        verdict = "LOST"
    else:
        verdict = "TIED"

    # stat() puts each field on its own fixed row, so keep the scoreline to
    # one: "BILLS 24-16 CHARGERS" leaves room for the longer team names.
    line = f"{_NAME} {ours}-{theirs} {_opponent(them)}"[:COLS]
    return ChannelMessage(grid=stat(verdict, line), priority=20, dwell_seconds=300, expires_at=expires_in(3))


def run() -> ChannelMessage | None:
    now = _now()
    events = _events()
    # A game in progress outranks everything; then a just-finished result;
    # then counting down to the next one.
    return _live_message(events) or _results_message(events, now) or _countdown_message(events, now)


# Every five minutes, so a score reaches the board while people still care.
# Most of those polls find nothing and post nothing; the ones during a game
# mostly find an unchanged scoreline, which the scheduler collapses into an
# expiry bump rather than a new message.
CHANNEL = Channel(name="bills", cron="*/5 * * * *", run=run)
