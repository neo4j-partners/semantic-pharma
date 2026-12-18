"""The blind extractor: what one final answer states for each fact.

The extractor sees the final answer, scrubbed of every arm tool name and layer
term, and each fact by position (f1, f2, ...) with its neutral prompt and type. It
never sees a fact's name, key, tolerance, weight, key source, sql or policy cite,
nor the arm, the tool trail or the transcript. One structured output call returns,
for each position, whether the answer gives the fact, its value and a quote.

Each given value needs a non-empty quote found word for word in the scrubbed answer,
once each run of whitespace on both sides is one space; a text list needs each member,
both folded as ``compare`` folds. A false boolean and an empty set need no quote. Not
given is None for a value or ranked list, False for a boolean and [] for a set.

An infra error is retried twice, then the run stays unscored. A failed quote, or a
reply that does not fit the schema, runs the whole extraction once more. After that
a failed quote leaves its fact not given, and a reply that still does not fit
leaves every fact not given. Either way the fact names are reported as failed. The
scores step marks such a run unread, not wrong, and the extract step redoes it.
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from contextlib import suppress
from dataclasses import dataclass, replace
from datetime import date
from pathlib import Path
from typing import Any

import yaml
from anthropic import transform_schema
from pydantic import BaseModel, ConfigDict, ValidationError, create_model

from pharma_eval.agent.cost import Usage
from pharma_eval.agent.llm import LLMClient, LLMError, LLMResponse
from pharma_eval.scoring.answer_schema import AnswerSchema, Fact, KeyValue
from pharma_eval.scoring.compare import fold
from pharma_eval.warehouse.config import ConfigError
from pharma_settings.resources import DEFAULT_NAMES, ResourceNames

# AI Gateway request tags, so the extractor's usage is kept apart from the runs'.
EXTRACTOR_TAGS = {"role": "extractor"}
EXTRACTOR_SYSTEM = "You read one answer and report what it states for each numbered "
EXTRACTOR_SYSTEM += "item. For each item give: given, true only if the answer states "
EXTRACTOR_SYSTEM += "it; value, as the answer states it; quote, the words of the "
EXTRACTOR_SYSTEM += "answer that state it, copied word for word. A yes or no item the "
EXTRACTOR_SYSTEM += "answer does not state is false. Reply only with the JSON object."
HINTS = {"value": "one number or text", "set": "a list in any order"}
HINTS |= {"ranked_list": "a list in rank order", "boolean": "true or false"}
INFRA_TRIES = 3
EXTRACTIONS = 2
UNSCORED = "the extractor call failed {} times; the run stays unscored"


class ScrubFile(BaseModel):
    """scrub.yaml: the arm tool names and the layer terms, both required."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    tools: tuple[str, ...]
    terms: tuple[str, ...]

    @classmethod
    def read(cls, path: Path, text: str) -> ScrubFile:
        try:
            return cls.model_validate(yaml.safe_load(text))
        except (yaml.YAMLError, ValidationError) as error:
            raise ConfigError(f"{path}: {error}") from error


@dataclass(frozen=True)
class Scrubber:
    """Replaces arm tool names with [tool] and layer terms with [source]."""

    tools: tuple[str, ...]
    terms: tuple[str, ...]

    @classmethod
    def load(cls, path: Path) -> Scrubber:
        """The scrub.yaml terms, plus the env's semantic catalog when it is renamed.

        scrub.yaml names the default catalog literally, so a catalog renamed only
        in the env is added here. A run with no catalog_settings is then scrubbed.
        A file without both lists, or with another key, is a ConfigError.
        """
        text = path.read_text(encoding="utf-8")
        names = ResourceNames.from_env()
        data = ScrubFile.read(path, names.render(text))
        historical = ScrubFile.read(path, DEFAULT_NAMES.render(text))
        renamed = {names.semantic_catalog} - {DEFAULT_NAMES.semantic_catalog}
        terms = [*data.terms, *historical.terms, *renamed]
        return cls(data.tools, tuple(dict.fromkeys(terms)))

    def for_resources(self, resources: ResourceNames) -> Scrubber:
        """Include the semantic catalog recorded with an archived answer."""
        catalog = resources.semantic_catalog
        if catalog == DEFAULT_NAMES.semantic_catalog or catalog in self.terms:
            return self
        return replace(self, terms=(*self.terms, catalog))

    def scrub(self, text: str) -> str:
        replacements = [(t, "[tool]") for t in self.tools]
        replacements += [(t, "[source]") for t in self.terms]
        for term, token in sorted(replacements, key=lambda r: len(r[0]), reverse=True):
            pattern = rf"(?<![\w]){re.escape(term)}(?![\w])"
            text = re.sub(pattern, token, text, flags=re.IGNORECASE)
        return text


class ExtractionError(RuntimeError):
    """Every try of the extractor call failed with an infra error."""


class _Item(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    given: bool
    value: KeyValue | None
    quote: str


class _Value(_Item):
    value: int | float | str | None


class _List(_Item):
    value: list[str | int | float | date] | None


class _Boolean(_Item):
    value: bool | None


ITEMS: dict[str, type[_Item]] = {"value": _Value, "set": _List}
ITEMS |= {"ranked_list": _List, "boolean": _Boolean}


@dataclass(frozen=True)
class Extraction:
    """The value of each fact by name, the names that failed, calls and usage."""

    values: Mapping[str, KeyValue | None]
    failed: tuple[str, ...]
    calls: int
    usage: Usage


def _not_given(fact: Fact) -> KeyValue | None:
    return False if fact.type == "boolean" else [] if fact.type == "set" else None


def _quoted(item: _Item, fact: Fact, answer: str) -> bool:
    if item.value is False or (fact.type == "set" and item.value == []):
        return True
    if isinstance(item.value, list) and all(isinstance(m, str) for m in item.value):
        folded = [fold(str(m)).casefold().split() for m in [answer, *item.value]]
        text, *members = [" ".join(words) for words in folded]
        return bool(members) and all(m in text for m in members)
    quote = " ".join(item.quote.split())
    return bool(quote) and quote in " ".join(answer.split())


def _read(
    text: str, facts: Sequence[Fact], reply: type[BaseModel], answer: str
) -> tuple[dict[str, KeyValue | None], tuple[str, ...]]:
    """The values by name and the names that failed, from one reply text."""
    values = {fact.name: _not_given(fact) for fact in facts}
    try:
        parsed = reply.model_validate_json(text)
    except ValidationError:
        return values, tuple(values)
    items = [(f, getattr(parsed, f"f{i}")) for i, f in enumerate(facts, 1)]
    given = [(f, it) for f, it in items if it.given and it.value is not None]
    failed = tuple(f.name for f, it in given if not _quoted(it, f, answer))
    values |= {f.name: it.value for f, it in given if f.name not in failed}
    return values, failed


@dataclass(frozen=True)
class Extractor:
    """The blind extractor, on the same client seam as the agent."""

    llm: LLMClient
    scrubber: Scrubber

    def _create(self, content: str, fmt: dict[str, Any]) -> tuple[LLMResponse, int]:
        """One reply and the calls it took. An infra error is retried twice."""
        request: dict[str, Any] = {"system": EXTRACTOR_SYSTEM, "tags": EXTRACTOR_TAGS}
        request |= {"messages": [{"role": "user", "content": content}]}
        request["output_format"] = fmt
        for tries in range(1, INFRA_TRIES):
            with suppress(LLMError):
                return self.llm.create(**request), tries
        try:
            return self.llm.create(**request), INFRA_TRIES
        except LLMError as exc:
            raise ExtractionError(UNSCORED.format(INFRA_TRIES)) from exc

    def extract(self, answer: str, schema: AnswerSchema) -> Extraction:
        facts, scrubbed = schema.answer_schema, self.scrubber.scrub(answer)
        fields: dict[str, Any] = {}
        fields |= {f"f{i}": (ITEMS[f.type], ...) for i, f in enumerate(facts, 1)}
        reply = create_model("Reply", __config__=_Item.model_config, **fields)
        output_format = {"type": "json_schema", "schema": transform_schema(reply)}
        items = [f"f{i} ({HINTS[f.type]}): {f.prompt}" for i, f in enumerate(facts, 1)]
        content = "Items:\n" + "\n".join(items) + f"\n\nAnswer:\n{scrubbed}"
        usage, calls = Usage(), 0
        for _ in range(EXTRACTIONS):
            response, tries = self._create(content, output_format)
            calls += tries
            usage.add(response.usage)
            blocks = [b for b in response.content if b.get("type") == "text"]
            text = "".join(b.get("text", "") for b in blocks)
            values, failed = _read(text, facts, reply, scrubbed)
            if not failed:
                break
        return Extraction(values, failed, calls, usage)
