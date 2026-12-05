"""
Live word sources for the vocab channel: three free, keyless daily feeds,
parsed into one shape.

    Merriam-Webster  the last 10 words; a clean `shortdef` per item
    TheFreeDictionary the last 3; "Definition: (noun) ..."
    Wordsmith.org    today's only; "noun: ..."

Wiktionary's word-of-the-day feed also works, but it ships each entry as a
page of styled HTML rather than a definition, so getting a one-line gloss
out of it means scraping markup that can change under us. Not worth it for
a fourth word. dictionary.com, Collins, Cambridge and Oxford Learner's all
sit behind bot protection or have no feed, and wouldn't be reachable from
the Pi either.

Each parser is tolerant: a malformed item is skipped, a malformed document
yields nothing. Nothing here raises, so a feed changing shape costs that
feed's words, never the channel.
"""
from __future__ import annotations

import html
import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from typing import Callable

from .http import get_text


@dataclass(frozen=True)
class Entry:
    word: str
    pos: str  # "n" / "v" / "adj" / "adv", or "" when the feed doesn't say
    definition: str
    published: datetime


_POS = {
    "noun": "n",
    "verb": "v",
    "adjective": "adj",
    "adverb": "adv",
    "preposition": "prep",
    "conjunction": "conj",
    "interjection": "interj",
    "pronoun": "pron",
}

_MW_NS = "{https://www.merriam-webster.com/word-of-the-day}"
_MW_POS = re.compile(r"\\[^\\\n]*\\\s+([a-z]+)")  # "\voh-KAY-shun\ noun"


def _pos(label: str | None) -> str:
    """'verb tr.' / 'Adjective' / '(noun)' -> the short form, or '' if unknown."""
    if not label:
        return ""
    first = re.sub(r"[^a-z ]", " ", label.lower()).split()
    return _POS.get(first[0], "") if first else ""


def _when(raw: str | None) -> datetime | None:
    try:
        when = parsedate_to_datetime((raw or "").strip())
    except (TypeError, ValueError):
        return None
    return when if when.tzinfo else when.replace(tzinfo=timezone.utc)


def _root(text: str) -> ET.Element | None:
    try:
        return ET.fromstring(text)
    except ET.ParseError:
        return None


def parse_merriam_webster(text: str) -> list[Entry]:
    root = _root(text)
    if root is None:
        return []
    entries = []
    for item in root.iter("item"):
        word = (item.findtext("title") or "").strip()
        definition = (item.findtext(f"{_MW_NS}shortdef") or "").strip()
        published = _when(item.findtext("pubDate"))
        if not (word and definition and published):
            continue
        # The part of speech only appears in running text, after the
        # pronunciation: "... is: vocation  \voh-KAY-shun\ noun  Vocation can ..."
        summary = item.findtext("{http://www.itunes.com/dtds/podcast-1.0.dtd}summary") or ""
        match = _MW_POS.search(summary)
        entries.append(Entry(word, _pos(match.group(1)) if match else "", definition, published))
    return entries


_TFD_DEFINITION = re.compile(r"Definition:\s*(?:\(([^)]*)\))?\s*(.*?)\s*(?:<br|$)", re.S)


def parse_thefreedictionary(text: str) -> list[Entry]:
    root = _root(text)
    if root is None:
        return []
    entries = []
    for item in root.iter("item"):
        word = (item.findtext("title") or "").strip()
        published = _when(item.findtext("pubDate"))
        match = _TFD_DEFINITION.search(item.findtext("description") or "")
        if not (word and published and match and match.group(2).strip()):
            continue
        entries.append(Entry(word, _pos(match.group(1)), html.unescape(match.group(2)).strip(), published))
    return entries


def parse_wordsmith(text: str) -> list[Entry]:
    root = _root(text)
    if root is None:
        return []
    entries = []
    for item in root.iter("item"):
        word = (item.findtext("title") or "").strip()
        published = _when(item.findtext("pubDate"))
        label, sep, definition = (item.findtext("description") or "").partition(":")
        if not (word and published and sep and definition.strip()):
            continue
        entries.append(Entry(word, _pos(label), html.unescape(definition).strip(), published))
    return entries


# (name, url, parser), in tie-break order: when two words were published at
# the same instant, the earlier source here is listed first.
SOURCES: list[tuple[str, str, Callable[[str], list[Entry]]]] = [
    ("merriam-webster", "https://www.merriam-webster.com/wotd/feed/rss2", parse_merriam_webster),
    ("thefreedictionary", "https://www.thefreedictionary.com/_/WoD/rss.aspx", parse_thefreedictionary),
    ("wordsmith", "https://wordsmith.org/awad/rss1.xml", parse_wordsmith),
]

# The last good result from each source. A feed that hiccups for one hourly
# poll then contributes what it said last time instead of nothing — without
# this the day's five would change whenever any one host blinked, and the
# scheduler would retire and re-post the whole set each time.
_last_good: dict[str, list[Entry]] = {}


def fetch_live() -> list[Entry]:
    """Every source's entries, newest first. A source that fails falls back
    to its last good result, or contributes nothing if it never succeeded."""
    entries: list[Entry] = []
    for name, url, parse in SOURCES:
        text = get_text(url)
        got = parse(text) if text else []
        if got:
            _last_good[name] = got
        entries.extend(got or _last_good.get(name, []))
    # sorted() is stable, so equal timestamps keep SOURCES order.
    return sorted(entries, key=lambda e: e.published, reverse=True)
