"""Native MLflow scorer for an eligible, audited single numeric fact."""

from mlflow.genai.scorers import scorer
from pydantic import BaseModel, ConfigDict


class _Expected(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid", allow_inf_nan=False)
    value: int | float


class _Observed(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid", allow_inf_nan=False)
    value: int | float | None
    policy_break: bool


@scorer
def numeric_strict(outputs: dict[str, object], expectations: dict[str, object]) -> int:
    """None means confirmed absent. Unread and unchecked cases are ineligible."""
    actual = _Observed.model_validate(outputs)
    expected = _Expected.model_validate(expectations)
    return int(not actual.policy_break and actual.value == expected.value)
