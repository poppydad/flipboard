import time
from datetime import datetime, timedelta, timezone

import pytest

from service.channels import bills
from service.compose import CHARSET, COLS, ROWS

NOW = datetime(2026, 10, 22, 12, 0, tzinfo=timezone.utc)


def _decode(grid: list[int]) -> str:
    rows = []
    for r in range(ROWS):
        row = grid[r * COLS : (r + 1) * COLS]
        rows.append("".join(CHARSET.char_for(c) or " " for c in row))
    return "\n".join(rows)


def _event(kickoff, opponent="Chargers", home=True, completed=False, us_score=None, them_score=None, id=None):
    """One ESPN NFL schedule event, shaped like the real payload."""

    def side(abbr, name, score):
        c = {"team": {"abbreviation": abbr, "shortDisplayName": name}}
        if score is not None:
            c["score"] = {"value": float(score), "displayValue": str(score)}
        return c

    us = side("BUF", "Bills", us_score)
    them = side("XXX", opponent, them_score)
    us["homeAway"] = "home" if home else "away"
    them["homeAway"] = "away" if home else "home"
    return {
        "id": id or f"{opponent}-{kickoff.isoformat()}",
        "date": kickoff.strftime("%Y-%m-%dT%H:%MZ"),
        "competitions": [
            {"competitors": [us, them], "status": {"type": {"state": "post" if completed else "pre", "completed": completed}}}
        ],
    }


@pytest.fixture
def api(monkeypatch):
    """Wire the schedule endpoint, keyed by seasontype like the real one."""
    state = {1: [], 2: [], 3: []}

    def fake_get_json(url, **params):
        return {"events": state[params["seasontype"]]}

    monkeypatch.setattr(bills, "get_json", fake_get_json)
    monkeypatch.setattr(bills, "_now", lambda: NOW)
    return state


# --- countdown ----------------------------------------------------------


def test_days_out_counts_down_in_days(api):
    api[2] = [_event(NOW + timedelta(days=3, hours=4), "Ravens")]
    text = _decode(bills.run().grid)
    assert "BILLS VS RAVENS" in text
    assert "3" in text and "DAYS" in text


def test_exactly_one_day_is_singular(api):
    api[2] = [_event(NOW + timedelta(days=1, hours=22), "Jets")]
    text = _decode(bills.run().grid)
    assert "DAY" in text
    assert "DAYS" not in text


def test_away_game_says_at_not_vs(api):
    api[2] = [_event(NOW + timedelta(days=2), "Vikings", home=False)]
    assert "BILLS AT VIKINGS" in _decode(bills.run().grid)


def test_hours_when_kickoff_is_today(api):
    api[2] = [_event(NOW + timedelta(hours=5), "Dolphins")]
    text = _decode(bills.run().grid)
    assert "5" in text and "HOURS" in text


def test_nearest_game_wins_not_the_first_listed(api):
    api[2] = [
        _event(NOW + timedelta(days=9), "Chiefs"),
        _event(NOW + timedelta(days=2), "Jets"),
    ]
    assert "JETS" in _decode(bills.run().grid)


def test_game_beyond_the_horizon_is_not_worth_a_countdown(api):
    api[2] = [_event(NOW + timedelta(days=40), "Bears")]
    assert bills.run() is None


def test_a_game_already_kicked_off_is_not_upcoming(api):
    api[2] = [_event(NOW - timedelta(hours=1), "Bears")]
    assert bills.run() is None


def test_the_longest_team_names_still_fit_on_one_row(api):
    api[2] = [_event(NOW + timedelta(days=2), "Buccaneers", home=False)]
    assert "BILLS AT BUCCANEERS" in _decode(bills.run().grid)


# --- season types -------------------------------------------------------


def test_a_playoff_game_is_found_even_though_the_default_feed_would_miss_it(api):
    api[3] = [_event(NOW + timedelta(days=3), "Chiefs")]
    assert "BILLS VS CHIEFS" in _decode(bills.run().grid)


def test_a_preseason_game_gets_a_countdown_too(api):
    api[1] = [_event(NOW + timedelta(days=3), "Panthers")]
    assert "PANTHERS" in _decode(bills.run().grid)


def test_the_same_event_in_two_feeds_is_not_counted_twice(api):
    game = _event(NOW - timedelta(hours=3), "Chiefs", completed=True, us_score=27, them_score=24, id="401")
    api[2] = [game]
    api[3] = [game]
    # Would make no visible difference to the board, but a dedupe bug would
    # show up as the live path picking the same game twice.
    assert "WON" in _decode(bills.run().grid)


# --- results ------------------------------------------------------------


def test_recent_win_shows_the_scoreline(api):
    api[2] = [_event(NOW - timedelta(hours=6), "Chargers", completed=True, us_score=24, them_score=16)]
    text = _decode(bills.run().grid)
    assert "WON" in text
    assert "BILLS 24-16 CHARGERS" in text


def test_recent_loss_says_lost(api):
    api[2] = [_event(NOW - timedelta(hours=6), "Patriots", completed=True, us_score=26, them_score=29)]
    text = _decode(bills.run().grid)
    assert "LOST" in text
    assert "BILLS 26-29 PATRIOTS" in text


def test_a_tie_says_tied(api):
    api[2] = [_event(NOW - timedelta(hours=6), "Jets", completed=True, us_score=20, them_score=20)]
    assert "TIED" in _decode(bills.run().grid)


def test_double_digit_score_compares_numerically_not_as_text(api):
    # "10" > "9" is False as strings — a 10-9 win would have read as LOST.
    api[2] = [_event(NOW - timedelta(hours=6), "Jets", completed=True, us_score=10, them_score=9)]
    assert "WON" in _decode(bills.run().grid)


def test_a_result_is_preferred_over_the_next_countdown(api):
    api[2] = [
        _event(NOW - timedelta(hours=3), "Chargers", completed=True, us_score=24, them_score=16),
        _event(NOW + timedelta(days=4), "Ravens"),
    ]
    text = _decode(bills.run().grid)
    assert "WON" in text
    assert "RAVENS" not in text


def test_a_stale_result_falls_through_to_the_countdown(api):
    api[2] = [
        _event(NOW - timedelta(days=5), "Chargers", completed=True, us_score=24, them_score=16),
        _event(NOW + timedelta(days=4), "Ravens"),
    ]
    text = _decode(bills.run().grid)
    assert "BILLS VS RAVENS" in text
    assert "WON" not in text


def test_an_unfinished_game_is_not_reported_as_a_result(api):
    api[2] = [_event(NOW - timedelta(hours=1), "Chargers", completed=False, us_score=7, them_score=3)]
    assert bills.run() is None


# --- the API being unhelpful --------------------------------------------


def test_network_failure_posts_nothing_rather_than_raising(monkeypatch):
    monkeypatch.setattr(bills, "get_json", lambda *a, **k: None)
    monkeypatch.setattr(bills, "_now", lambda: NOW)
    assert bills.run() is None


def test_one_season_type_failing_does_not_hide_the_others(monkeypatch):
    game = _event(NOW + timedelta(days=2), "Jets")

    def flaky(url, **params):
        return {"events": [game]} if params["seasontype"] == 2 else None

    monkeypatch.setattr(bills, "get_json", flaky)
    monkeypatch.setattr(bills, "_now", lambda: NOW)
    assert "JETS" in _decode(bills.run().grid)


def test_malformed_event_is_skipped_not_fatal(api):
    api[2] = [{"date": "not-a-date"}, _event(NOW + timedelta(days=2), "Jets")]
    assert "JETS" in _decode(bills.run().grid)


def test_a_game_we_are_not_in_is_ignored(api):
    odd = _event(NOW + timedelta(days=1), "Jets")
    odd["competitions"][0]["competitors"][0]["team"]["abbreviation"] = "KC"
    api[2] = [odd]
    assert bills.run() is None


def test_we_are_matched_by_abbreviation_not_display_name(api):
    # ESPN rewording the display name must not make the channel go dark.
    game = _event(NOW + timedelta(days=2), "Jets")
    game["competitions"][0]["competitors"][0]["team"]["shortDisplayName"] = "Buffalo"
    api[2] = [game]
    assert "JETS" in _decode(bills.run().grid)


def test_output_is_always_a_full_valid_grid(api):
    api[2] = [_event(NOW + timedelta(days=2), "Washington Commanders")]
    grid = bills.run().grid
    assert len(grid) == ROWS * COLS
    for code in grid:
        assert 0 <= code < CHARSET.size


def test_channel_polls_every_five_minutes(api):
    assert bills.CHANNEL.name == "bills"
    assert bills.CHANNEL.cron == "*/5 * * * *"


# --- live game ----------------------------------------------------------


def _live(kickoff, opponent="Patriots", home=True, us_score=0, them_score=0, short="11:37 - 2nd"):
    e = _event(kickoff, opponent, home=home, us_score=us_score, them_score=them_score)
    e["competitions"][0]["status"] = {
        "period": 2,
        "displayClock": "11:37",
        "type": {
            "state": "in",
            "completed": False,
            "detail": "11:37 - 2nd Quarter",
            "shortDetail": short,
        },
    }
    return e


def test_a_game_in_progress_shows_the_running_score(api):
    api[2] = [_live(NOW - timedelta(minutes=50), us_score=10, them_score=6)]
    text = _decode(bills.run().grid)
    assert "LIVE 11:37 - 2ND" in text
    assert "BILLS 10-6 PATRIOTS" in text


def test_halftime_reads_as_halftime(api):
    api[2] = [_live(NOW - timedelta(minutes=90), short="Halftime")]
    assert "LIVE HALFTIME" in _decode(bills.run().grid)


def test_a_live_game_is_pinned_so_nothing_else_shows(api):
    api[2] = [_live(NOW - timedelta(minutes=20))]
    assert bills.run().pinned is True


def test_a_live_scoreline_expires_quickly(api):
    # If the feed stops saying "in", a pinned board must not outlast the game.
    api[2] = [_live(NOW - timedelta(minutes=20))]
    minutes = (bills.run().expires_at - time.time()) / 60
    assert 10 < minutes < 20


def test_live_outranks_both_the_result_and_the_countdown(api):
    api[2] = [
        _event(NOW - timedelta(hours=3), "Chargers", completed=True, us_score=24, them_score=16),
        _live(NOW - timedelta(minutes=30), "Patriots", us_score=3, them_score=3),
        _event(NOW + timedelta(days=4), "Ravens"),
    ]
    text = _decode(bills.run().grid)
    assert "LIVE" in text
    assert "WON" not in text and "RAVENS" not in text


def test_a_live_playoff_game_is_pinned(api):
    api[3] = [_live(NOW - timedelta(minutes=30), "Chiefs", us_score=7, them_score=0)]
    assert bills.run().pinned is True


def test_a_finished_game_is_not_treated_as_live(api):
    api[2] = [_event(NOW - timedelta(hours=5), "Jets", completed=True, us_score=24, them_score=16)]
    assert bills.run().pinned is False


def test_a_live_game_at_nil_nil_is_still_shown(api):
    api[2] = [_live(NOW - timedelta(minutes=3), short="15:00 - 1st", us_score=0, them_score=0)]
    assert "BILLS 0-0 PATRIOTS" in _decode(bills.run().grid)
