"""
Restarts the kiosk browser when the board page stops polling.

Why it exists: after the 2026-11-26 reboot, Chromium sat on "Loading..." for
eight days (a locked keyring blocked every network request — see
deploy/kiosk.sh) while this service, the scheduler and panel.sh were all
healthy. Nothing noticed, because nothing watched the one signal that says
the wall is actually showing the board: the page asking for it.

The page polls GET /current every 5s, day and night — it keeps polling with
the panel powered off (checked on the Pi). panel.sh polls the same endpoint
every 30s with curl, so a board poll is one from this machine that isn't
curl. A phone viewing display.html over the LAN deliberately doesn't count:
it would mask a stuck kiosk.

Restarts only outside quiet hours. At night a stuck page is invisible, and
restarting the browser lights the panel (kiosk.sh runs `wlopm --on`) until
panel.sh turns it off again — a flash in a dark hallway with an infant in
the house. A page that sticks overnight is restarted at 07:00, when it would
first be seen.

Off unless FLIPBOARD_KIOSK_WATCHDOG=on (deploy/flipboard.service sets it):
a dev laptop has no kiosk unit to restart.
"""
from __future__ import annotations

import logging
import os
import subprocess
import time

from .config import is_quiet_hours

logger = logging.getLogger("flipboard.watchdog")

ENABLED = os.environ.get("FLIPBOARD_KIOSK_WATCHDOG", "").lower() == "on"
CHECK_SECONDS = 60
STALE_AFTER = 120.0  # 24 missed 5s polls; a page load takes a few seconds
# Long enough for a restarted browser to load and start polling, and so a
# fault a restart can't fix (the keyring, again) costs one restart per ten
# minutes rather than a restart loop.
MIN_RESTART_INTERVAL = 600.0

_LOOPBACK = {"127.0.0.1", "::1"}


def _now() -> float:
    return time.monotonic()


# Service start counts as a poll: the page gets STALE_AFTER to show up.
_last_board_poll: float = _now()
_last_restart: float | None = None


def is_board_poll(host: str | None, user_agent: str | None) -> bool:
    return host in _LOOPBACK and not (user_agent or "").lower().startswith("curl/")


def note_poll(host: str | None, user_agent: str | None) -> None:
    global _last_board_poll
    if is_board_poll(host, user_agent):
        _last_board_poll = _now()


def _restart_kiosk() -> bool:
    try:
        result = subprocess.run(
            ["systemctl", "--user", "restart", "kiosk.service"],
            capture_output=True,
            text=True,
            timeout=30,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        logger.error("could not restart kiosk: %s", exc)
        return False
    if result.returncode != 0:
        logger.error("restarting kiosk failed (%d): %s", result.returncode, result.stderr.strip())
        return False
    return True


def check() -> bool:
    """One watchdog pass. Returns True if it restarted the kiosk."""
    global _last_restart
    now = _now()
    silent_for = now - _last_board_poll
    if silent_for < STALE_AFTER or is_quiet_hours():
        return False
    if _last_restart is not None and now - _last_restart < MIN_RESTART_INTERVAL:
        return False

    logger.warning("board page hasn't polled /current for %.0fs; restarting kiosk", silent_for)
    # Counted even if the restart fails, so a broken systemctl can't turn
    # this into a once-a-minute retry.
    _last_restart = now
    return _restart_kiosk()
