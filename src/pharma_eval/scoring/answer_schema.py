"""The typed answer schema of a B2 question file.

A question file lists its facts under ``answer_schema``. Each fact has a name, a
type, a tolerance, a weight, a key source, a neutral prompt for the extractor and
a key, plus the ``sql`` file or the ``policy_cite`` the key rests on. An ``also``
key is a second accepted reading of the same fact, and ``unit``, percent or fraction,
reads a numeric value's trailing %. The file's ``forbidden_tables`` names the tables a
run must not read. An unquoted date key loads as a date and compares as its ISO string.
"""

from __future__ import annotations

from datetime import date
from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from pharma_eval.warehouse.config import ConfigError

KeyValue = bool | int | float | str | date | list[str | int | float | date]
FactType = Literal["value", "set", "ranked_list", "boolean"]


class Abs(BaseModel, frozen=True, extra="forbid"):
    """A numeric value holds within this absolute distance of its key."""

    abs: float = Field(ge=0)


class Rel(BaseModel, frozen=True, extra="forbid"):
    """A numeric value holds within this share of its key's size."""

    rel: float = Field(ge=0)


class Fact(BaseModel, frozen=True):
    """One fact of the answer schema, with its key."""

    name: str
    type: FactType
    tolerance: Literal["exact"] | Abs | Rel
    weight: Literal["main", "supporting"]
    key_source: Literal["sql", "spec", "policy"]
    prompt: str
    key: KeyValue
    also: KeyValue | None = None
    sql: str | None = None
    policy_cite: str | None = None
    unit: Literal["percent", "fraction"] | None = None


class AnswerSchema(BaseModel):
    """A question's facts and the tables a run must not read."""

    model_config = ConfigDict(frozen=True)

    answer_schema: tuple[Fact, ...]
    forbidden_tables: tuple[str, ...]


def load_answer_schema(path: Path) -> AnswerSchema:
    """The answer schema of one question file. A bad entry raises a ConfigError
    built from the error locations only, so it names fact and field, never a key."""
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    try:
        return AnswerSchema.model_validate(data)
    except ValidationError as exc:
        places = set()
        for error in exc.errors():
            match error["loc"]:
                case ("answer_schema", int(index), str(field), *_):
                    name = data["answer_schema"][index].get("name", index + 1)
                    places.add(f"fact {name} field {field}")
                case loc:
                    places.add(f"field {'.'.join(map(str, loc))}")
        raise ConfigError(f"{path}: {'; '.join(sorted(places))} not valid") from None
