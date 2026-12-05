import subprocess

import pytest

from service import watchdog

CHROME_UA = "Mozilla/5.0 (X11; Linux aarch64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/151.0.0.0 Safari/537.36"


class Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


@pytest.fixture
def wd(monkeypatch):
    """Fresh watchdog state on a fake clock, daytime, with restarts recorded
    instead of performed."""
    clock = Clock()
    restarts = []
    monkeypatch.setattr(watchdog, "_now", clock)
    monkeypatch.setattr(watchdog, "_last_board_poll", clock.t)
    monkeypatch.setattr(watchdog, "_last_restart", None)
    monkeypatch.setattr(watchdog, "is_quiet_hours", lambda: False)
    monkeypatch.setattr(watchdog, "_restart_kiosk", lambda: restarts.append(clock.t) or True)
    return clock, restarts


def _poll(host="127.0.0.1", ua=CHROME_UA):
    watchdog.note_poll(host, ua)


# --- what counts as the board -------------------------------------------


def test_the_kiosk_browser_on_this_machine_is_the_board():
    assert watchdog.is_board_poll("127.0.0.1", CHROME_UA)
    assert watchdog.is_board_poll("::1", CHROME_UA)


def test_panel_sh_polling_with_curl_is_not_the_board():
    # panel.sh hits /current every 30s; counting it would keep a dead page
    # looking alive forever — which is exactly what hid the Nov 26 hang.
    assert not watchdog.is_board_poll("127.0.0.1", "curl/8.14.1")


def test_a_phone_on_the_lan_is_not_the_board():
    assert not watchdog.is_board_poll("192.168.1.42", CHROME_UA)


def test_a_missing_client_or_user_agent_is_handled():
    assert not watchdog.is_board_poll(None, CHROME_UA)
    assert watchdog.is_board_poll("127.0.0.1", None)


# --- when it restarts ---------------------------------------------------


def test_a_polling_board_is_left_alone(wd):
    clock, restarts = wd
    for _ in range(100):
        clock.t += 5
        _poll()
        watchdog.check()
    assert restarts == []


def test_a_board_that_stops_polling_is_restarted(wd):
    clock, restarts = wd
    clock.t += watchdog.STALE_AFTER + 1
    assert watchdog.check() is True
    assert len(restarts) == 1


def test_a_short_gap_is_not_a_hang(wd):
    clock, restarts = wd
    clock.t += watchdog.STALE_AFTER - 1
    assert watchdog.check() is False
    assert restarts == []


def test_only_curl_polling_still_counts_as_a_hang(wd):
    clock, restarts = wd
    for _ in range(10):
        clock.t += 30
        _poll(ua="curl/8.14.1")
    watchdog.check()
    assert len(restarts) == 1


def test_a_page_that_never_loads_after_service_start_is_restarted(wd):
    # The Nov 26 shape: the page never polled at all. Service start is the
    # baseline, so it still gets caught.
    clock, restarts = wd
    clock.t += watchdog.STALE_AFTER + 30
    watchdog.check()
    assert len(restarts) == 1


def test_no_restart_during_quiet_hours(wd, monkeypatch):
    # Restarting lights the panel; a stuck page at night is invisible anyway.
    clock, restarts = wd
    monkeypatch.setattr(watchdog, "is_quiet_hours", lambda: True)
    clock.t += 8 * 3600
    assert watchdog.check() is False
    assert restarts == []


def test_a_page_stuck_overnight_is_restarted_when_quiet_hours_end(wd, monkeypatch):
    clock, restarts = wd
    quiet = {"on": True}
    monkeypatch.setattr(watchdog, "is_quiet_hours", lambda: quiet["on"])
    clock.t += 8 * 3600
    watchdog.check()
    quiet["on"] = False
    clock.t += 60
    watchdog.check()
    assert len(restarts) == 1


def test_restarts_are_spaced_out_if_they_do_not_help(wd):
    # A fault a restart can't fix must not become a restart loop.
    clock, restarts = wd
    clock.t += watchdog.STALE_AFTER + 1
    watchdog.check()
    for _ in range(9):  # nine more minutes, still silent
        clock.t += 60
        watchdog.check()
    assert len(restarts) == 1
    clock.t += 60  # ten minutes after the first
    watchdog.check()
    assert len(restarts) == 2


def test_a_restart_that_fixes_it_stops_further_restarts(wd):
    clock, restarts = wd
    clock.t += watchdog.STALE_AFTER + 1
    watchdog.check()
    for _ in range(60):  # an hour of healthy polling
        clock.t += 5
        _poll()
        if _ % 12 == 0:
            watchdog.check()
    assert len(restarts) == 1


# --- the restart itself -------------------------------------------------


def test_restart_runs_systemctl_on_the_kiosk_unit(monkeypatch):
    calls = []

    def fake_run(cmd, **kwargs):
        calls.append(cmd)
        return subprocess.CompletedProcess(cmd, 0, "", "")

    monkeypatch.setattr(watchdog.subprocess, "run", fake_run)
    assert watchdog._restart_kiosk() is True
    assert calls == [["systemctl", "--user", "restart", "kiosk.service"]]


def test_a_failed_restart_is_reported_not_raised(monkeypatch):
    monkeypatch.setattr(
        watchdog.subprocess, "run", lambda cmd, **kw: subprocess.CompletedProcess(cmd, 5, "", "Unit kiosk.service not found.")
    )
    assert watchdog._restart_kiosk() is False


def test_no_systemctl_at_all_is_reported_not_raised(monkeypatch):
    def missing(*a, **kw):
        raise FileNotFoundError("systemctl")

    monkeypatch.setattr(watchdog.subprocess, "run", missing)
    assert watchdog._restart_kiosk() is False


def test_a_failed_restart_still_waits_before_trying_again(wd, monkeypatch):
    clock, _ = wd
    attempts = []
    monkeypatch.setattr(watchdog, "_restart_kiosk", lambda: attempts.append(clock.t) or False)
    clock.t += watchdog.STALE_AFTER + 1
    watchdog.check()
    clock.t += 60
    watchdog.check()
    assert len(attempts) == 1


def test_off_unless_enabled_by_environment():
    # The test run itself doesn't set it — this also guards against a dev
    # laptop trying to restart a kiosk it doesn't have.
    assert watchdog.ENABLED is False
