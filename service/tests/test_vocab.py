import time
from datetime import date, timedelta

import pytest

from service.channels import vocab, vocab_feeds
from service.compose import CHARSET, COLS, ROWS, normalize, wrap

DAY = date(2026, 10, 23)


def _decode(grid: list[int]) -> list[str]:
    return [
        "".join(CHARSET.char_for(c) or " " for c in grid[r * COLS : (r + 1) * COLS]).strip()
        for r in range(ROWS)
    ]


@pytest.fixture(autouse=True)
def isolated(monkeypatch):
    """Pin the date, and take the network away: with every feed down the
    channel falls back to the baked-in list, which is what the tests outside
    the live section exercise. Tests that want live data use `feeds`."""
    monkeypatch.setattr(vocab, "_today", lambda: DAY)
    monkeypatch.setattr(vocab_feeds, "get_text", lambda url: None)
    vocab_feeds._last_good.clear()
    yield
    vocab_feeds._last_good.clear()


# --- the word list itself ----------------------------------------------
# A bad entry shouldn't be discovered on the wall at 7am, so every one is
# checked here: it fits, and nothing in it is silently dropped.


def _legal(text: str) -> str:
    return "".join(CHARSET.char_for(c) or " " for c in normalize(text))


@pytest.mark.parametrize("word,pos,definition", vocab.WORDS, ids=[w[0] for w in vocab.WORDS])
def test_every_entry_is_displayable(word, pos, definition):
    assert _legal(word) == word.upper(), "word contains characters the board can't show"
    assert len(word) <= COLS
    assert _legal(definition) == definition.upper(), "definition contains characters the board can't show"
    assert len(wrap(normalize(definition))) <= vocab.DEFINITION_ROWS, "definition needs more than three rows"
    assert pos in {"adj", "n", "v"}


def test_words_are_unique():
    words = [w[0] for w in vocab.WORDS]
    assert len(words) == len(set(words))


def test_there_are_enough_words_for_a_day():
    assert len(vocab.WORDS) >= vocab.WORDS_PER_DAY


# --- choosing the day's five -------------------------------------------


def test_a_day_has_five_distinct_words():
    todays = vocab.words_for(DAY)
    assert len(todays) == 5
    assert len({w[0] for w in todays}) == 5


def test_the_same_day_always_gives_the_same_words():
    # Hourly polls and restarts must see the identical set, or the scheduler
    # would think the content changed and reshuffle the rotation.
    assert vocab.words_for(DAY) == vocab.words_for(DAY)


def test_consecutive_days_do_not_overlap():
    assert not {w[0] for w in vocab.words_for(DAY)} & {w[0] for w in vocab.words_for(DAY + timedelta(days=1))}


def test_the_list_wraps_without_error():
    for offset in range(0, 3 * len(vocab.WORDS)):
        assert len(vocab.words_for(DAY + timedelta(days=offset))) == 5


def test_every_word_comes_up_in_a_full_cycle():
    seen = set()
    for offset in range(len(vocab.WORDS)):
        seen |= {w[0] for w in vocab.words_for(DAY + timedelta(days=offset))}
    assert seen == {w[0] for w in vocab.WORDS}


# --- what gets posted ---------------------------------------------------


def test_posts_five_messages():
    assert len(vocab.run()) == 5


def test_each_card_shows_word_definition_and_position():
    cards = vocab.run()
    for n, (word, pos, definition) in enumerate(vocab.words_for(DAY), start=1):
        text = _decode(cards[n - 1].grid)
        assert text[0] == word.upper()
        assert text[-1] == f"{pos.upper()} - {n} OF 5"
        assert " ".join(t for t in text[2:-1] if t) == definition.upper()


def test_cards_are_full_valid_grids():
    for message in vocab.run():
        assert len(message.grid) == ROWS * COLS
        assert all(0 <= code < CHARSET.size for code in message.grid)


def test_a_one_line_definition_still_leaves_the_footer_in_place():
    short = vocab.card("hapless", "adj", "unlucky", 4)
    long = vocab.card("hapless", "adj", "a fairly long definition that fills all three rows of it", 4)
    assert _decode(short)[-1] == _decode(long)[-1] == "ADJ - 4 OF 5"


def test_the_words_expire_at_midnight():
    from service.channels.base import expires_at_midnight

    for message in vocab.run():
        assert message.expires_at == pytest.approx(expires_at_midnight(), abs=2)
        assert message.expires_at > time.time()


def test_vocab_is_not_pinned_and_does_not_outrank_weather_or_milestone():
    # Pinned would take the whole board; priority below 30 would jump the
    # milestone banner. Vocab is meant to take its turn, not preempt.
    for message in vocab.run():
        assert message.pinned is False
        assert message.priority > 30


def test_channel_polls_hourly_through_the_day():
    assert vocab.CHANNEL.name == "vocab"
    assert vocab.CHANNEL.cron == "5 7-19 * * *"


# =========================================================================
# live feeds
# =========================================================================
# Trimmed copies of the real documents (fetched 2026-10-22), keeping every
# tag the parsers read and the awkward bits — CDATA, a namespaced shortdef,
# the part of speech buried in running text, an HTML entity.

MW_XML = """<?xml version='1.0' encoding='UTF-8'?>
<rss xmlns:merriam="https://www.merriam-webster.com/word-of-the-day"
     xmlns:itunes="http://www.itunes.com/dtds/podcast-1.0.dtd" version="2.0"><channel>
<title>Merriam-Webster's Word of the Day</title>
<item><title><![CDATA[vocation]]></title>
<pubDate>Thu, 22 Oct 2026 01:00:01 -0400</pubDate>
<itunes:summary><![CDATA[Merriam-Webster's Word of the Day for October 22, 2026 is: vocation  \\voh-KAY-shun\\ noun
Vocation can refer simply to an occupation.]]></itunes:summary>
<merriam:shortdef><![CDATA[an occupation, or a calling to do a certain kind of work]]></merriam:shortdef></item>
<item><title><![CDATA[jilt]]></title>
<pubDate>Wed, 21 Oct 2026 01:00:01 -0400</pubDate>
<itunes:summary><![CDATA[Merriam-Webster's Word of the Day for October 21, 2026 is: jilt  \\JILT\\ verb
To jilt someone is usually to abruptly end a romantic relationship.]]></itunes:summary>
<merriam:shortdef><![CDATA[to abruptly end a romantic relationship with someone]]></merriam:shortdef></item>
<item><title><![CDATA[fervid]]></title>
<pubDate>Mon, 19 Oct 2026 01:00:01 -0400</pubDate>
<itunes:summary><![CDATA[Merriam-Webster's Word of the Day for October 19, 2026 is: fervid  \\FER-vid\\ adjective
Fervid is used to describe intense feeling.]]></itunes:summary>
<merriam:shortdef><![CDATA[having or expressing intense feeling]]></merriam:shortdef></item>
</channel></rss>"""

TFD_XML = """<?xml version="1.0" encoding="utf-8"?>
<rss version="2.0"><channel><title>Word of the Day</title>
<item><pubDate>Thu, 22 Oct 2026 05:00:00 GMT</pubDate><title>illogic</title>
<description><![CDATA[Definition: (noun) Invalid or incorrect reasoning.<br/>
Synonyms: <a href="https://www.freethesaurus.com/inconsequence">inconsequence</a>.<br/>
Usage: Often have I been perturbed by the illogic.
]]></description></item>
<item><pubDate>Wed, 21 Oct 2026 05:00:00 GMT</pubDate><title>installment</title>
<description><![CDATA[Definition: (noun) A part of a broadcast serial.<br/>
Usage: The latest installment of my favorite show.
]]></description></item>
<item><pubDate>Tue, 20 Oct 2026 05:00:00 GMT</pubDate><title>coriaceous</title>
<description><![CDATA[Definition: (adjective) Resembling leather; tough but pliable.<br/>
Usage: Natalie ran her fingers across the plant&#39;s large, coriaceous leaves.
]]></description></item>
</channel></rss>"""

WS_XML = """<?xml version="1.0" encoding="UTF-8" ?>
<rss version="2.0"><channel><title>Wordsmith.org: Today's Word</title>
<item><title>pizzazz</title><link>https://wordsmith.org/words/pizzazz.html</link>
<description>noun: Flair, flamboyance, or vitality.</description>
<pubDate>Thu, 22 Oct 2026 00:01:02 EDT</pubDate></item>
</channel></rss>"""


@pytest.fixture
def feeds(monkeypatch):
    """Serve the three feeds by URL. Set a value to None to take that host down."""
    served = {
        "https://www.merriam-webster.com/wotd/feed/rss2": MW_XML,
        "https://www.thefreedictionary.com/_/WoD/rss.aspx": TFD_XML,
        "https://wordsmith.org/awad/rss1.xml": WS_XML,
    }
    monkeypatch.setattr(vocab_feeds, "get_text", lambda url: served.get(url))
    return served


MW, TFD, WS = list(vocab_feeds.SOURCES[i][1] for i in range(3))


# --- parsers ------------------------------------------------------------


def test_merriam_webster_word_definition_and_pos():
    by_word = {e.word: e for e in vocab_feeds.parse_merriam_webster(MW_XML)}
    assert by_word["vocation"].definition == "an occupation, or a calling to do a certain kind of work"
    assert by_word["vocation"].pos == "n"
    assert by_word["jilt"].pos == "v"
    assert by_word["fervid"].pos == "adj"


def test_thefreedictionary_word_definition_and_pos():
    by_word = {e.word: e for e in vocab_feeds.parse_thefreedictionary(TFD_XML)}
    assert by_word["illogic"].definition == "Invalid or incorrect reasoning."
    assert by_word["illogic"].pos == "n"
    assert by_word["coriaceous"].pos == "adj"


def test_thefreedictionary_stops_at_the_definition_not_the_usage_line():
    for e in vocab_feeds.parse_thefreedictionary(TFD_XML):
        assert "Usage" not in e.definition and "Synonyms" not in e.definition


def test_wordsmith_word_definition_and_pos():
    (entry,) = vocab_feeds.parse_wordsmith(WS_XML)
    assert (entry.word, entry.pos, entry.definition) == ("pizzazz", "n", "Flair, flamboyance, or vitality.")


def test_wordsmith_handles_multiword_pos_labels():
    xml = WS_XML.replace("noun: Flair", "verb tr.: To flair")
    assert vocab_feeds.parse_wordsmith(xml)[0].pos == "v"


def test_an_unrecognised_pos_is_left_blank_not_guessed():
    xml = WS_XML.replace("noun: Flair", "phrase: Flair")
    assert vocab_feeds.parse_wordsmith(xml)[0].pos == ""


def test_publish_times_are_timezone_aware_and_comparable():
    mw = vocab_feeds.parse_merriam_webster(MW_XML)[0].published  # 01:00 -0400
    ws = vocab_feeds.parse_wordsmith(WS_XML)[0].published  # 00:01 EDT
    assert mw.tzinfo and ws.tzinfo
    assert mw > ws


@pytest.mark.parametrize("parse", [
    vocab_feeds.parse_merriam_webster, vocab_feeds.parse_thefreedictionary, vocab_feeds.parse_wordsmith,
])
@pytest.mark.parametrize("garbage", ["", "not xml at all", "<html><body>Just a moment...</body></html>", "<rss><channel/></rss>"])
def test_a_parser_never_raises_on_garbage(parse, garbage):
    assert parse(garbage) == []


def test_an_item_missing_its_definition_is_skipped_not_fatal():
    xml = MW_XML.replace("<merriam:shortdef><![CDATA[to abruptly end a romantic relationship with someone]]></merriam:shortdef>", "")
    assert [e.word for e in vocab_feeds.parse_merriam_webster(xml)] == ["vocation", "fervid"]


# --- choosing the five --------------------------------------------------


def _words(messages):
    return [_decode(m.grid)[0] for m in messages]


def test_the_five_newest_words_across_all_feeds_are_shown(feeds):
    # today: vocation, illogic, pizzazz; yesterday: jilt, installment
    assert _words(vocab.run()) == ["VOCATION", "ILLOGIC", "PIZZAZZ", "JILT", "INSTALLMENT"]


def test_newest_means_by_instant_not_by_the_clock_time_in_the_feed(feeds):
    # 01:00 -0400 and 05:00 GMT are the same moment; wordsmith's 00:01 EDT
    # is earlier even though "05:00" looks later than "00:01" as text.
    order = [e.word for e in vocab_feeds.fetch_live()[:3]]
    assert order == ["vocation", "illogic", "pizzazz"]


def test_a_live_card_shows_its_own_definition_and_pos(feeds):
    text = _decode(vocab.run()[3].grid)  # jilt
    assert text[0] == "JILT"
    assert text[-1] == "V - 4 OF 5"
    assert " ".join(t for t in text[2:-1] if t) == "TO ABRUPTLY END A ROMANTIC RELATIONSHIP WITH SOMEONE"


def test_a_word_in_two_feeds_is_shown_once(feeds):
    feeds[WS] = WS_XML.replace("pizzazz", "vocation")
    words = _words(vocab.run())
    assert words.count("VOCATION") == 1
    assert len(words) == 5


def test_an_unknown_pos_drops_the_label_but_keeps_the_count(feeds):
    feeds[WS] = WS_XML.replace("noun: Flair", "phrase: Flair")
    footers = [_decode(m.grid)[-1] for m in vocab.run()]
    assert "3 OF 5" in footers


def test_posts_exactly_five_messages_from_live_data(feeds):
    assert len(vocab.run()) == 5


# --- when the feeds fall short ------------------------------------------


def test_all_feeds_down_falls_back_to_the_baked_list(feeds):
    for url in list(feeds):
        feeds[url] = None
    assert _words(vocab.run()) == [w[0].upper() for w in vocab.words_for(DAY)]


def test_one_feed_down_is_topped_up_not_shortened(feeds):
    # MW down leaves four live words (illogic, pizzazz, installment,
    # coriaceous), so exactly one slot comes from the baked list.
    feeds[MW] = None
    words = _words(vocab.run())
    assert words == ["ILLOGIC", "PIZZAZZ", "INSTALLMENT", "CORIACEOUS", vocab.words_for(DAY)[0][0].upper()]


def test_only_one_live_word_is_filled_out_from_the_baked_list(feeds):
    feeds[MW] = None
    feeds[TFD] = None
    words = _words(vocab.run())
    assert words[0] == "PIZZAZZ"
    assert words[1:] == [w[0].upper() for w in vocab.words_for(DAY)][:4]


def test_a_baked_word_that_is_also_live_is_not_shown_twice(feeds):
    feeds[MW] = None
    feeds[TFD] = None
    live_word = vocab.words_for(DAY)[0][0]
    feeds[WS] = WS_XML.replace("pizzazz", live_word)
    words = _words(vocab.run())
    assert words.count(live_word.upper()) == 1 and len(words) == 5


def test_a_feed_that_blinks_keeps_contributing_its_last_good_words(feeds):
    first = _words(vocab.run())
    feeds[MW] = None  # one bad poll
    feeds[TFD] = "<html>Just a moment...</html>"  # another, differently broken
    assert _words(vocab.run()) == first, "the day's five must not change because a host hiccuped"


def test_a_cold_start_with_a_dead_feed_has_no_stale_words_to_fall_back_on(feeds):
    feeds[MW] = None
    vocab_feeds._last_good.clear()
    assert "VOCATION" not in _words(vocab.run())


# --- fitting feed definitions to the board ------------------------------


def _rows_used(text):
    return len(wrap(normalize(text)))


def test_a_definition_that_fits_is_left_alone():
    assert vocab.fit_definition("a feeling of misgiving") == "a feeling of misgiving"


def test_a_trailing_period_is_dropped_to_match_the_other_definitions():
    assert vocab.fit_definition("Flair, flamboyance, or vitality.") == "Flair, flamboyance, or vitality"


def test_whitespace_runs_are_collapsed():
    assert vocab.fit_definition("a  feeling\n of   misgiving") == "a feeling of misgiving"


def test_a_long_definition_keeps_whole_clauses():
    text = "resembling leather; tough but pliable; able to withstand a great deal of rough treatment over many long years"
    out = vocab.fit_definition(text)
    assert out == "resembling leather; tough but pliable"
    assert _rows_used(out) <= vocab.DEFINITION_ROWS


def test_one_overlong_clause_is_cut_at_a_word_boundary():
    out = vocab.fit_definition("an extremely long single clause that just keeps going and going well past anything that could fit on the board")
    assert _rows_used(out) <= vocab.DEFINITION_ROWS
    assert out.startswith("an extremely long single clause")
    assert not out.endswith(" ") and "  " not in out


def test_a_cut_never_leaves_a_dangling_connector():
    # Built so the first three rows end exactly on "of" (21 + 21 + 19 + " of"
    # = 22 columns on the last row) and the next word spills to a fourth.
    x, y, z = "x" * 21, "y" * 21, "z" * 19
    assert _rows_used(f"{x} {y} {z} of") == 3 and _rows_used(f"{x} {y} {z} of overflow") == 4
    assert vocab.fit_definition(f"{x} {y} {z} of overflow") == f"{x} {y} {z}"


def test_every_fitted_definition_fits(feeds):
    for entry in vocab_feeds.fetch_live():
        assert _rows_used(vocab.fit_definition(entry.definition)) <= vocab.DEFINITION_ROWS


def test_an_entry_with_nothing_displayable_is_skipped_and_replaced(feeds):
    long_word = "x" * 30
    feeds[WS] = WS_XML.replace("pizzazz", long_word)
    words = _words(vocab.run())
    assert len(words) == 5
    assert long_word.upper() not in words
