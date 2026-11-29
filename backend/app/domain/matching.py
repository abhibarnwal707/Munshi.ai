"""Fuzzy matching of spoken vendor / item / worker names against site master data (rapidfuzz).

Aliases include Latin, Devanagari and Tamil-script spellings so a transcript in any script matches.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Sequence
from dataclasses import dataclass

from rapidfuzz import fuzz

MATCH_THRESHOLD = 80.0  # below this: UNKNOWN_*
AMBIGUITY_MARGIN = 6.0  # top-2 closer than this: ambiguous -> CLARIFY with candidates

# Filler words people wrap names in: "Ambuja wala", "Tata ka", "Murugan Aggregates-la irundhu".
_STOP = {
    "ka", "ki", "ke", "se", "wala", "wale", "vala", "vale", "ne", "ko", "company", "co", "ltd", "the", "from",
    "la", "irundhu", "kitta", "oda", "ji", "bhai", "sahab", "का", "की", "के", "से", "वाला", "वाले",
}


@dataclass(frozen=True)
class Entity:
    id: int
    name: str
    aliases: tuple[str, ...] = ()


@dataclass(frozen=True)
class Candidate:
    id: int
    name: str
    score: float


@dataclass(frozen=True)
class MatchOutcome:
    best: Candidate | None  # None => unknown
    candidates: tuple[Candidate, ...]
    ambiguous: bool

    @property
    def matched(self) -> bool:
        return self.best is not None and not self.ambiguous


def normalise(text: str) -> str:
    t = text.lower().strip()
    t = re.sub(r"[-_,.;:!?()\"']", " ", t)
    words = [w for w in t.split() if w not in _STOP]
    return " ".join(words)


def _score(query: str, alias: str) -> float:
    q, a = normalise(query), normalise(alias)
    if not q or not a:
        return 0.0
    if q == a:
        return 100.0
    # token_set handles "ambuja cement opc" vs "ambuja"; partial handles prefixes. WRatio blends both.
    return max(fuzz.WRatio(q, a), fuzz.token_set_ratio(q, a))


def match(query: str | None, entities: Iterable[Entity], *, top: int = 3,
          threshold: float = MATCH_THRESHOLD) -> MatchOutcome:
    if not query or not query.strip():
        return MatchOutcome(None, (), False)
    scored: list[Candidate] = []
    for e in entities:
        s = max(_score(query, alias) for alias in (e.name, *e.aliases))
        scored.append(Candidate(e.id, e.name, round(s, 1)))
    scored.sort(key=lambda c: c.score, reverse=True)
    cands = tuple(scored[:top])
    if not cands or cands[0].score < threshold:
        return MatchOutcome(None, cands, False)
    ambiguous = len(cands) > 1 and cands[1].score >= threshold and cands[0].score - cands[1].score < AMBIGUITY_MARGIN
    return MatchOutcome(cands[0], cands, ambiguous)


def same_item(a: str | None, b: str | None, entities: Sequence[Entity]) -> bool | None:
    """Do two free-text item mentions resolve to the same item? None if either can't be resolved."""
    ma, mb = match(a, entities), match(b, entities)
    if not (ma.best and mb.best):
        return None
    return ma.best.id == mb.best.id


_PLATE_RE = re.compile(r"[^A-Z0-9]")


def normalise_plate(plate: str | None) -> str:
    """'MH 12 AB 4321' / 'mh12-ab-4321' -> 'MH12AB4321'. O/0 and I/1 confusions in the numeric tail."""
    if not plate:
        return ""
    p = _PLATE_RE.sub("", plate.upper())
    if len(p) >= 4:
        head, tail = p[:-4], p[-4:]
        tail = tail.replace("O", "0").replace("I", "1")
        p = head + tail
    return p
