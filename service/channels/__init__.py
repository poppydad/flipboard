"""
The channel registry. calendar and markets still need external auth, a
data source, or a watchlist not wired up yet. milestone, weather, f1 and
bills are built — milestone needed only a reference date, weather only a
location, and f1/bills need nothing external at all (OpenF1 and ESPN's
site API are both free and keyless). holiday and vocab carry their own
tables (festival dates, words) and need no network at all.

"manual" isn't here: it's not scheduled, it's POST /message, handled
directly in main.py.
"""
from .base import Channel, ChannelMessage
from .bills import CHANNEL as _bills
from .f1 import CHANNEL as _f1
from .holiday import CHANNEL as _holiday
from .milestone import CHANNEL as _milestone
from .vocab import CHANNEL as _vocab
from .weather import CHANNEL as _weather

CHANNELS: list[Channel] = [_milestone, _weather, _f1, _bills, _holiday, _vocab]

__all__ = ["Channel", "ChannelMessage", "CHANNELS"]
