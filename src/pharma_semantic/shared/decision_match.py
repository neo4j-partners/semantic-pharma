"""The shared prior-decision rule: a question to the prior decisions it relates to.

Both layers' P1 tools call it, so they serve the same ``prior_decisions`` keys
(brief p1-decisions, steps.md "Lane C round 3 merged", SHOULD 1). It is N's
``rank_decisions`` rule, moved unchanged; each layer shapes the entries from
its own store.
"""

from __future__ import annotations

from collections.abc import Sequence, Set
from dataclasses import dataclass

from pharma_semantic.shared.concept_match import ID_PATTERN, STOPWORDS, _words

DECISION_LIMIT = 3


@dataclass(frozen=True)
class PriorDecision:
    """What the rule reads of one prior decision."""

    id: str
    question: str
    used: tuple[str, ...]
    """The artifacts the decision used."""


@dataclass(frozen=True)
class RelatedDecision:
    """A related decision and the context artifacts it used, sorted."""

    id: str
    shared_artifacts: tuple[str, ...]


def _terms(text: str, prefixes: Set[str]) -> set[str]:
    """Content words, plus whole ids such as ``s-104`` whose prefix is known."""
    words = {w for w in _words(text) if len(w) > 1 and not w.isdigit()} - STOPWORDS
    ids = {
        m.group(0).lower()
        for m in ID_PATTERN.finditer(text)
        if m.group(1).upper() in prefixes
    }
    return words | ids


def related_decisions(
    question: str,
    prefixes: Set[str],
    artifacts: Set[str],
    decisions: Sequence[PriorDecision],
) -> tuple[RelatedDecision, ...]:
    """The prior decisions related to a question, best first, at most
    ``DECISION_LIMIT``.

    A decision is related when its question shares two terms with this one, or
    one term and an artifact it used with the context. Shared artifacts and
    shared terms each count one toward the rank; ties go to the id.
    """
    asked = _terms(question, prefixes)
    known = {p.upper() for p in prefixes}
    ranked = []
    for d in decisions:
        shared_terms = asked & _terms(d.question, known)
        shared = tuple(sorted(artifacts & set(d.used)))
        if len(shared_terms) < 2 and not (shared_terms and shared):
            continue
        ranked.append((-len(shared_terms) - len(shared), d.id, shared))
    best = sorted(ranked, key=lambda r: r[:2])[:DECISION_LIMIT]
    return tuple(RelatedDecision(i, s) for _, i, s in best)
