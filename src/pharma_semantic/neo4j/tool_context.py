"""Rank graph context. The P1 entries are shaped in shared/context_shape.py."""

from __future__ import annotations

import re

from pharma_semantic.neo4j.graph import Row
from pharma_semantic.shared.concept_match import ConceptTerms

CONTEXT_LIMIT = 8
NAME_SCORE = 3.0
MIN_OVERLAP = 0.5


STOPWORDS = frozenset(
    {
        "a",
        "about",
        "after",
        "all",
        "an",
        "and",
        "any",
        "are",
        "as",
        "at",
        "be",
        "been",
        "before",
        "but",
        "by",
        "can",
        "could",
        "did",
        "do",
        "doe",
        "does",
        "for",
        "from",
        "get",
        "got",
        "had",
        "ha",
        "has",
        "have",
        "how",
        "i",
        "if",
        "in",
        "into",
        "is",
        "it",
        "its",
        "last",
        "me",
        "my",
        "next",
        "not",
        "now",
        "of",
        "on",
        "or",
        "our",
        "over",
        "same",
        "so",
        "than",
        "that",
        "the",
        "their",
        "them",
        "then",
        "there",
        "these",
        "they",
        "thi",
        "this",
        "time",
        "to",
        "under",
        "up",
        "us",
        "use",
        "using",
        "wa",
        "was",
        "way",
        "we",
        "were",
        "what",
        "when",
        "where",
        "which",
        "who",
        "whom",
        "why",
        "will",
        "with",
        "would",
        "you",
    }
)
"""Words too common to tie a question to a concept or a prior decision. The
list holds both spellings of words ``_words`` strips an ``s`` from."""

ID_PATTERN = re.compile(r"\b([A-Za-z]+)-[A-Za-z0-9]+\b")


def _words(text: str) -> list[str]:
    """Lower-case word tokens with a trailing plural ``s`` dropped."""
    out = []
    for word in re.findall(r"[a-z0-9]+", text.lower()):
        if len(word) > 3 and word.endswith("s") and not word.endswith("ss"):
            word = word[:-1]
        out.append(word)
    return out


def _phrase(name: str) -> list[str]:
    """Words of a CamelCase, snake_case or spaced name."""
    spaced = re.sub(r"(?<=[a-z0-9])(?=[A-Z])", " ", name).replace("_", " ")
    return _words(spaced)


def _contains(words: list[str], phrase: list[str]) -> bool:
    n = len(phrase)
    return n > 0 and any(words[i : i + n] == phrase for i in range(len(words) - n + 1))


def _content(words: list[str]) -> set[str]:
    """The words that carry meaning: no stopwords, digits or single letters."""
    return {w for w in words if len(w) > 1 and not w.isdigit() and w not in STOPWORDS}


def phrase_score(words: list[str], phrase: list[str]) -> float:
    """How well a question's words match a name or synonym, from 0 to 1.

    The whole phrase in order scores 1. Otherwise the score is the share of the
    phrase's content words the question holds, when that share is at least
    ``MIN_OVERLAP``, and 0 below it.
    """
    if _contains(words, phrase):
        return 1.0
    wanted = _content(phrase)
    if not wanted:
        return 0.0
    overlap = len(wanted & set(words)) / len(wanted)
    return overlap if overlap >= MIN_OVERLAP else 0.0


def id_prefixes(text: str) -> set[str]:
    """The upper-case prefixes of the ids in the text: ``RM`` for ``RM-221``."""
    return {m.group(1).upper() for m in ID_PATTERN.finditer(text)}


def rank_concepts(text: str, terms: list[Row]) -> list[str]:
    """The concepts a question is about, best first, at most ``CONTEXT_LIMIT``.

    A concept scores ``NAME_SCORE`` times its best name or synonym match, and
    ``NAME_SCORE`` again when the question holds an id with one of its prefixes,
    such as ``RM-221``. Each metric, table, data product or report name that
    matches adds its match score. Ties go to the concept name.
    """
    words = _words(text)
    prefixes = id_prefixes(text)
    scored = []
    for row in terms:
        best = max(
            [phrase_score(words, _phrase(row["concept"]))]
            + [phrase_score(words, _words(s)) for s in row["synonyms"]]
        )
        score = NAME_SCORE * best
        if prefixes & {p.upper() for p in row["id_prefixes"]}:
            score += NAME_SCORE
        for name in (
            *row["metrics"],
            *row["tables"],
            *row["products"],
            *row["reports"],
        ):
            score += phrase_score(words, _phrase(name))
        if score:
            scored.append((-score, row["concept"]))
    return [name for _, name in sorted(scored)[:CONTEXT_LIMIT]]


def concept_terms_of(rows: list[Row]) -> list[ConceptTerms]:
    """The shared matcher's input from the graph's ``context_terms`` rows."""
    fields = ("synonyms", "id_prefixes", "metrics", "tables", "products", "reports")
    return [ConceptTerms(r["concept"], *(tuple(r[f]) for f in fields)) for r in rows]
