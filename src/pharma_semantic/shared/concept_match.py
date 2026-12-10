"""The shared question matcher: a question to the concepts it is about.

Both layers' P1 tools call it, so they pick the same concepts and each serves
those concepts' content from its own store (tool contract P1). It is N's
``context_terms`` rule, with its words read from the shared knowledge instead
of the graph.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass

from pharma_semantic.shared.knowledge_schema import KnowledgeBase

CONTEXT_LIMIT = 8
NAME_SCORE = 3.0
MIN_OVERLAP = 0.5
ID_PATTERN = re.compile(r"\b([A-Za-z]+)-[A-Za-z0-9]+\b")

_STOPWORDS_TEXT = """
a about after all an and any are as at be been before but by can could did do
doe does for from get got had ha has have how i if in into is it its last me my
next not now of on or our over same so than that the their them then there these
they thi this time to under up us use using wa was way we were what when where
which who whom why will with would you
"""
STOPWORDS = frozenset(_STOPWORDS_TEXT.split())
"""Words too common to tie a question to a concept. The list holds both
spellings of words ``_words`` strips an ``s`` from."""


@dataclass(frozen=True)
class ConceptTerms:
    """The words a question is matched against for one concept."""

    concept: str
    synonyms: tuple[str, ...]
    id_prefixes: tuple[str, ...]
    metrics: tuple[str, ...]
    """The metrics that measure the concept, ratified or not."""
    tables: tuple[str, ...]
    """The bare names of the tables the concept maps to, such as ``product``."""
    products: tuple[str, ...]
    """The names of the data products that realize the concept."""
    reports: tuple[str, ...]
    """The names of the reports that show one of the concept's metrics."""


def concept_terms(kb: KnowledgeBase) -> tuple[ConceptTerms, ...]:
    """One entry per concept in ``domain.yaml``, in its order."""
    terms = []
    for concept in kb.concepts:
        metrics = tuple(m.name for m in kb.metric_links if m.measures == concept.name)
        tables = dict.fromkeys(m.table.rsplit(".", 1)[-1] for m in concept.maps_to)
        products = (p.name for p in kb.data_products if concept.name in p.realizes)
        reports = (r.name for r in kb.reports if set(r.metrics) & set(metrics))
        terms.append(
            ConceptTerms(
                concept=concept.name,
                synonyms=concept.synonyms,
                id_prefixes=concept.id_prefixes,
                metrics=metrics,
                tables=tuple(tables),
                products=tuple(products),
                reports=tuple(reports),
            )
        )
    return tuple(terms)


def _words(text: str) -> list[str]:
    """Lower-case word tokens with a trailing plural ``s`` dropped."""
    return [
        w[:-1] if len(w) > 3 and w.endswith("s") and not w.endswith("ss") else w
        for w in re.findall(r"[a-z0-9]+", text.lower())
    ]


def _phrase(name: str) -> list[str]:
    """Words of a CamelCase, snake_case or spaced name."""
    spaced = re.sub(r"(?<=[a-z0-9])(?=[A-Z])", " ", name).replace("_", " ")
    return _words(spaced)


def _contains(words: list[str], phrase: list[str]) -> bool:
    n = len(phrase)
    return n > 0 and any(words[i : i + n] == phrase for i in range(len(words) - n + 1))


def phrase_score(words: list[str], phrase: list[str]) -> float:
    """1 for the whole phrase in order, else the share of its content words
    the question holds when that share is at least ``MIN_OVERLAP``, else 0."""
    if _contains(words, phrase):
        return 1.0
    wanted = {w for w in phrase if len(w) > 1 and not w.isdigit()} - STOPWORDS
    if not wanted:
        return 0.0
    overlap = len(wanted & set(words)) / len(wanted)
    return overlap if overlap >= MIN_OVERLAP else 0.0


def _score(words: list[str], prefixes: set[str], terms: ConceptTerms) -> float:
    names = [_phrase(terms.concept), *map(_words, terms.synonyms)]
    score = NAME_SCORE * max(phrase_score(words, n) for n in names)
    if prefixes & {p.upper() for p in terms.id_prefixes}:
        score += NAME_SCORE
    named = (*terms.metrics, *terms.tables, *terms.products, *terms.reports)
    return score + sum(phrase_score(words, _phrase(n)) for n in named)


def match_concepts(
    terms: Sequence[ConceptTerms],
    question: str,
    role: str,
    focus: Sequence[str] = (),
) -> tuple[str, ...]:
    """The concepts a question is about, at most ``CONTEXT_LIMIT``, by name.

    A concept scores ``NAME_SCORE`` times its best name or synonym match, and
    ``NAME_SCORE`` again when the question holds an id with one of its prefixes,
    such as ``RM-221``. Each metric, table, data product or report name that
    matches adds its match score. The best ``CONTEXT_LIMIT`` concepts are kept,
    ties to the concept name, and returned sorted by name. ``role`` is a P1
    input, but N's rule does not use it, so neither does this one.
    """
    text = f"{question} {' '.join(focus)}"
    words = _words(text)
    prefixes = {m.group(1).upper() for m in ID_PATTERN.finditer(text)}
    scored = sorted(
        (-score, t.concept) for t in terms if (score := _score(words, prefixes, t))
    )
    return tuple(sorted(name for _, name in scored[:CONTEXT_LIMIT]))
