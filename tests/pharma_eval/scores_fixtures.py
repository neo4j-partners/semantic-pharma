from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from pharma_eval.records import Arm, RunRecord
from pharma_eval.scoring.report import SKILL_GROUPS, Tags
from pharma_settings.roles import Role

_GOLDEN_KEY = Path(__file__).resolve().parents[2] / "eval/golden/golden_answers.json"
_MANIFEST_HASH = json.loads(_GOLDEN_KEY.read_text())["manifest_hash"]
# A run records the SHA-256 of its run manifest file, as check_manifest returns it,
# not the dataset hash an answer key carries.
RUN_MANIFEST_HASH = hashlib.sha256(b'{"commit": "run manifest"}').hexdigest()
QIDS = [f"S{i:02d}" for i in range(1, 41)]
UNITS = {"name": "units", "type": "value", "tolerance": "exact", "key": 4217}
UNITS |= {"weight": "main", "key_source": "sql", "prompt": "How many?"}


def _tags(n: int) -> Tags:
    """S01-S20 are cross-source. S01-S10 are on both platforms and not tool_shaped
    tagged. GPT wrote S01-S10 and S21-S30. Hop counts by ten go 1, 2, 1, 2, S40 4.
    The skill groups take turns, from Graph at S01."""
    band = (n - 1) // 10
    doc: dict[str, Any] = {"w_answerable": True, "skill": "C1" if band < 2 else "S2"}
    doc |= {"skill_group": SKILL_GROUPS[n % 3]}
    doc |= {"platforms": ["fabric", "databricks"] if band == 0 else ["fabric"]}
    doc |= {"hop_count": 4 if n == 40 else band % 2 + 1}
    doc |= {"tool_shaped": (None, False, True, True)[band], "answer_schema": [UNITS]}
    return Tags.model_validate(doc | {"author": ("GPT", "Claude")[band % 2]})


TAGS = {q: _tags(n) for n, q in enumerate(QIDS, 1)}


def _record(
    run_id: str, *, arm: Arm = Arm.WAREHOUSE, qid: str = "Q1", infra: str | None = None
) -> RunRecord:
    doc: dict[str, Any] = {"run_id": run_id, "batch": "B1", "arm": arm}
    doc |= {"question_id": qid, "category": "commercial", "role": Role.FIELD_SALES}
    doc |= {"replicate": 1, "holdout": False, "model": "claude-opus-5-5"}
    doc |= {"manifest_hash": RUN_MANIFEST_HASH, "layer_snapshot": "none"}
    doc |= {"started_at": "2026-11-01T12:00:00+00:00", "latency_s": 10.0}
    doc |= {"model_turns": 3, "tool_calls": 2, "sql_queries": 1, "sql_errors": 0}
    doc |= {"genie_calls": 0, "genie_sql_statements": 0, "cost_usd": 0.1}
    doc |= {"compute_usd": None, "final_answer": "answer", "infra_error": infra}
    doc |= {"transcript_path": f"transcripts/{run_id}.json"}
    return RunRecord.from_dict(doc | {"raw_path": f"raw/{run_id}.jsonl"})


def _section(text: str, heading: str) -> str:
    """The body of one ``## heading`` section of a report."""
    body = text.split(f"## {heading}\n", 1)[1]
    return body.split("\n## ", 1)[0]


def _write_key(path: Path, answers: Mapping[str, object]) -> Path:
    """An answer key with the golden key's manifest_hash and these entries."""
    entries = {qid: {"answer": answer} for qid, answer in answers.items()}
    path.write_text(json.dumps({"manifest_hash": _MANIFEST_HASH, "answers": entries}))
    return path
