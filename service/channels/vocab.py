"""
vocab channel: five words a day, each on its own card, all five live at
once so the board's normal round-robin keeps cycling through them.

The words come live from three free, keyless daily feeds (vocab_feeds.py):
the five most recently published across all of them. Three of those are
published each day, so a typical day is three new words plus the two newest
from yesterday — which also means a word is seen for about two days, not
once. A baked-in list of 100 (WORDS, below) fills any slot the feeds can't:
all three hosts down, a feed changing shape, or a cold start with no
network. The board never has fewer than five, and never goes without.

Hourly poll, not a once-a-day post: the scheduler collapses an unchanged
set into an expiry bump, so polling is free, and it means a restart or a
missed 7am run fills the board by the next hour. All three feeds publish
before 7am Eastern, so the set is stable for the whole day.

Definitions have to fit three board lines (66 columns). Feed definitions
are trimmed to fit (`fit_definition`); the baked-in ones are checked by
test_vocab.py instead, so a bad one fails there rather than rendering oddly.
"""
from __future__ import annotations

import re
from datetime import date

from ..compose.charset import COLS
from ..compose.normalize import normalize
from ..compose.templates import _one_line, _place
from ..compose.wrap import wrap
from . import vocab_feeds
from .base import Channel, ChannelMessage, expires_at_midnight

WORDS_PER_DAY = 5
DEFINITION_ROWS = 3  # rows 2-4 of the card; row 5 is the footer

# The fallback list: (word, part of speech, definition), in deliberately
# mixed order so a day's five aren't all neighbours in the alphabet.
WORDS: list[tuple[str, str, str]] = [
    ("ubiquitous", "adj", "present or found everywhere at once"),
    ("perspicacious", "adj", "quick to notice and understand things"),
    ("ephemeral", "adj", "lasting only a very short time"),
    ("sycophant", "n", "a person who flatters the powerful to gain favor"),
    ("laconic", "adj", "using very few words"),
    ("obfuscate", "v", "to make something deliberately unclear"),
    ("magnanimous", "adj", "generous and forgiving, especially to a rival"),
    ("recalcitrant", "adj", "stubbornly resisting authority or control"),
    ("equivocate", "v", "to speak vaguely to avoid committing"),
    ("pernicious", "adj", "harmful in a gradual, subtle way"),
    ("mellifluous", "adj", "sweet and smooth to the ear"),
    ("truculent", "adj", "eager to argue or fight"),
    ("sanguine", "adj", "optimistic, even when things look bad"),
    ("querulous", "adj", "complaining in a whining way"),
    ("insouciant", "adj", "casually carefree and unbothered"),
    ("pellucid", "adj", "transparently clear, in sound or style"),
    ("loquacious", "adj", "very talkative"),
    ("inexorable", "adj", "impossible to stop or change"),
    ("quixotic", "adj", "idealistic but wildly impractical"),
    ("ineffable", "adj", "too great to be put into words"),
    ("cogent", "adj", "clear, logical and convincing"),
    ("fastidious", "adj", "very attentive to detail; hard to please"),
    ("taciturn", "adj", "habitually silent and reserved"),
    ("nefarious", "adj", "wicked or criminal"),
    ("capricious", "adj", "given to sudden, unpredictable changes of mood"),
    ("dilettante", "n", "one who dabbles without serious commitment"),
    ("enervate", "v", "to drain of energy or vitality"),
    ("fulsome", "adj", "excessively flattering or lavish"),
    ("gregarious", "adj", "fond of company; sociable"),
    ("hubris", "n", "excessive pride or self-confidence"),
    ("iconoclast", "n", "one who attacks cherished beliefs"),
    ("juxtapose", "v", "to place side by side for contrast"),
    ("kismet", "n", "fate; destiny"),
    ("lugubrious", "adj", "mournful, often to an exaggerated degree"),
    ("maudlin", "adj", "tearfully and overly sentimental"),
    ("nadir", "n", "the lowest point"),
    ("obstreperous", "adj", "noisy and hard to control"),
    ("paragon", "n", "a model of excellence"),
    ("quotidian", "adj", "ordinary; happening every day"),
    ("rancor", "n", "bitter, lasting resentment"),
    ("sagacious", "adj", "wise and shrewd"),
    ("tenacious", "adj", "holding on firmly; refusing to give up"),
    ("umbrage", "n", "offense or resentment, as in taking umbrage"),
    ("venerate", "v", "to regard with deep respect"),
    ("wistful", "adj", "longing, with a touch of sadness"),
    ("zealous", "adj", "fervently devoted to a cause"),
    ("abstruse", "adj", "hard to understand"),
    ("bucolic", "adj", "pleasantly rural and pastoral"),
    ("cacophony", "n", "a harsh jumble of sounds"),
    ("deleterious", "adj", "causing harm or damage"),
    ("ebullient", "adj", "overflowing with enthusiasm"),
    ("fecund", "adj", "highly fertile or productive"),
    ("garrulous", "adj", "talking too much, usually about trivial things"),
    ("halcyon", "adj", "peaceful and happy, as in the past"),
    ("impecunious", "adj", "having little or no money"),
    ("jejune", "adj", "naive or dull"),
    ("languid", "adj", "slow, relaxed and without energy"),
    ("mendacious", "adj", "untruthful"),
    ("nonchalant", "adj", "calm and casually unconcerned"),
    ("ostensible", "adj", "apparent, but not necessarily real"),
    ("panacea", "n", "a cure for all problems"),
    ("quandary", "n", "a state of perplexity over what to do"),
    ("reticent", "adj", "reluctant to share thoughts or feelings"),
    ("serendipity", "n", "a happy accident"),
    ("trepidation", "n", "fearful anxiety about what may happen"),
    ("unctuous", "adj", "excessively smooth and flattering"),
    ("vicarious", "adj", "experienced through someone else"),
    ("winsome", "adj", "charming in a childlike way"),
    ("alacrity", "n", "cheerful readiness to act"),
    ("benevolent", "adj", "kindly and well-meaning"),
    ("circumspect", "adj", "careful to consider the consequences"),
    ("disparate", "adj", "so different as to be unrelated"),
    ("effusive", "adj", "unrestrained in showing feeling"),
    ("facetious", "adj", "joking at an inappropriate time"),
    ("gauche", "adj", "socially awkward"),
    ("harangue", "n", "a long, aggressive speech"),
    ("idiosyncrasy", "n", "a quirk peculiar to one person"),
    ("judicious", "adj", "showing good judgment"),
    ("laudable", "adj", "deserving praise"),
    ("meticulous", "adj", "showing great attention to detail"),
    ("nebulous", "adj", "vague and unclear"),
    ("onerous", "adj", "a burden; involving heavy effort"),
    ("pragmatic", "adj", "practical rather than idealistic"),
    ("quintessential", "adj", "the most perfect example of something"),
    ("resilient", "adj", "able to recover quickly"),
    ("spurious", "adj", "fake; not what it claims to be"),
    ("tangible", "adj", "able to be touched; real"),
    ("usurp", "v", "to seize power or a position wrongfully"),
    ("vacuous", "adj", "empty of thought or meaning"),
    ("whimsical", "adj", "playfully odd or fanciful"),
    ("acquiesce", "v", "to accept without protest"),
    ("belligerent", "adj", "hostile and eager to fight"),
    ("candor", "n", "honesty and openness"),
    ("dichotomy", "n", "a sharp division into two opposites"),
    ("fortuitous", "adj", "happening by lucky chance"),
    ("gossamer", "n", "something light, delicate and thin"),
    ("hapless", "adj", "unlucky"),
    ("indolent", "adj", "wanting to avoid effort; lazy"),
    ("jocular", "adj", "fond of joking"),
    ("incredulous", "adj", "unwilling or unable to believe"),
]


def _today() -> date:
    # Wrapper so tests can pin the date, same approach as f1/bills `_now`.
    return date.today()


def words_for(day: date) -> list[tuple[str, str, str]]:
    """The fallback list's five for a day: consecutive, wrapping, fixed all day."""
    start = (day.toordinal() * WORDS_PER_DAY) % len(WORDS)
    return [WORDS[(start + i) % len(WORDS)] for i in range(WORDS_PER_DAY)]


def card(word: str, pos: str, definition: str, n: int) -> list[int]:
    """One word on one board: the word, its definition, and a footer.

        UBIQUITOUS
        (blank)
        PRESENT OR FOUND
        EVERYWHERE AT ONCE
        (blank)
        ADJ - 1 OF 5

    Placed at literal rows rather than vertically centred, so the word and
    footer sit in the same place on every card and only the definition's
    length varies.
    """
    lines = wrap(normalize(definition))[:DEFINITION_ROWS]
    footer = _one_line(f"{pos} - {n} OF {WORDS_PER_DAY}" if pos else f"{n} OF {WORDS_PER_DAY}")
    return _place([_one_line(word), []] + lines + [[]] * (DEFINITION_ROWS - len(lines)) + [footer])


_DANGLING = {"a", "an", "the", "of", "or", "and", "to", "in", "with", "for", "that", "who", "which", "as", "by", "on"}


def _rows(text: str) -> int:
    return len(wrap(normalize(text)))


def fit_definition(text: str) -> str:
    """A definition cut down to what fits in DEFINITION_ROWS, or "" if
    nothing sensible does.

    Feeds write full sentences; the board has three short lines. Prefers
    keeping whole clauses (dropping from the last ";" back), and only
    cuts mid-clause when even the first one is too long — then at a word
    boundary, never leaving a dangling "of" or "the" on the end.
    """
    text = re.sub(r"\s+", " ", text).strip().rstrip(".")
    if _rows(text) <= DEFINITION_ROWS:
        return text

    kept = ""
    for clause in (c.strip() for c in text.split(";")):
        candidate = f"{kept}; {clause}" if kept else clause
        if _rows(candidate) > DEFINITION_ROWS:
            break
        kept = candidate
    if kept:
        return kept

    words = text.split(";")[0].split()
    while words and _rows(" ".join(words)) > DEFINITION_ROWS:
        words.pop()
    while words and words[-1].lower().strip(",") in _DANGLING:
        words.pop()
    return " ".join(words).rstrip(",:-")


def _displayable(word: str, definition: str) -> bool:
    shown = normalize(word)
    return bool(definition) and 0 < len(shown) <= COLS


def todays_words(live: list[vocab_feeds.Entry], day: date) -> list[tuple[str, str, str]]:
    """The five to show: the newest live words, then the fallback list for
    whatever's left. `live` must be newest first (fetch_live returns it so)."""
    chosen: list[tuple[str, str, str]] = []
    seen: set[str] = set()

    def take(word: str, pos: str, definition: str) -> None:
        key = word.strip().lower()
        if key in seen or len(chosen) >= WORDS_PER_DAY:
            return
        definition = fit_definition(definition)
        if _displayable(word, definition):
            seen.add(key)
            chosen.append((word.strip(), pos, definition))

    for entry in live:
        take(entry.word, entry.pos, entry.definition)
    for word, pos, definition in words_for(day):
        take(word, pos, definition)
    return chosen


def run() -> list[ChannelMessage]:
    expires = expires_at_midnight()  # the words are only right for today
    words = todays_words(vocab_feeds.fetch_live(), _today())
    return [
        ChannelMessage(
            grid=card(word, pos, definition, n),
            # 40 is below weather (25) and milestone (30): priority is only a
            # tie-break among never-shown messages, so vocab doesn't jump
            # ahead of them, it just takes its turn.
            priority=40,
            # Long enough to read a definition, short enough that five cards
            # don't crowd out everything else in the rotation.
            dwell_seconds=90,
            expires_at=expires,
        )
        for n, (word, pos, definition) in enumerate(words, start=1)
    ]


# Hourly through the day; quiet hours gates the evening and night itself.
CHANNEL = Channel(name="vocab", cron="5 7-19 * * *", run=run)
