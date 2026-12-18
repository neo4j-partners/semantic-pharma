"""Corrupt an unscored synthetic run before its first publication."""

import json
from pathlib import Path
from unittest.mock import patch

import mlflow
import pytest
from langchain_core.messages import AIMessage, ToolMessage
from langgraph.checkpoint.sqlite import SqliteSaver
from mlflow.genai.datasets.evaluation_dataset import EvaluationDataset
from tests.pharma_eval.replacement.replay.test_demo import local as local

from pharma_eval import candidate, rehearsal
from pharma_eval.evaluation.replay import replay as replay_saved
from pharma_eval.experiment import BenchmarkCase, Manifest


def test_one_writer_from_pause_read_through_publication(local: Path) -> None:
    """Force another caller into each window outside the scheduler's lock."""
    candidate._demo(local, "init")
    recover = rehearsal.recover_pause
    publish = rehearsal.publish
    collisions = []

    def compete(stage: str) -> None:
        # An independent open file description competes even in this process.
        for operation in ("resume", "replay"):
            with (
                patch.object(
                    candidate, "_prepare", side_effect=AssertionError("second reader")
                ),
                pytest.raises(BlockingIOError),
            ):
                candidate._demo(local, operation)
            collisions.append((stage, operation))

    def after_read(
        root: Path, manifest: Manifest, dataset: EvaluationDataset
    ) -> rehearsal.Evidence:
        saved = recover(root, manifest, dataset)
        compete("read")
        return saved

    def before_write(
        root: Path,
        manifest: Manifest,
        cases: tuple[BenchmarkCase, ...],
        dataset: EvaluationDataset,
    ) -> dict[str, object]:
        compete("publish")
        return publish(root, manifest, cases, dataset)

    with (
        patch.object(rehearsal, "recover_pause", side_effect=after_read),
        patch.object(rehearsal, "publish", side_effect=before_write),
    ):
        result = candidate._demo(local, "resume")
    assert len(collisions) == 4
    assert len(json.loads((local / "audits.json").read_bytes())) == 4
    assert result == candidate._demo(local, "replay")


def _change_checkpoint(path: Path, attempt_id: str, change: str) -> None:
    with SqliteSaver.from_conn_string(str(path)) as store:
        if change == "missing":
            store.delete_thread(attempt_id)
            return
        item = store.get_tuple({"configurable": {"thread_id": attempt_id}})
        assert item and item.parent_config
        values = item.checkpoint["channel_values"]
        messages = values["messages"]
        (tool,) = [m for m in messages if isinstance(m, ToolMessage)]
        if change == "newer":
            item.checkpoint["id"] = "z-newer-checkpoint"
        elif change == "missing-tool":
            messages.remove(tool)
        elif change == "duplicate-tool":
            messages.insert(-1, tool)
        elif change == "tool-id":
            tool.tool_call_id = "swapped"
        elif change == "tool-name":
            tool.name = "different_tool"
        elif change == "artifact":
            tool.artifact["statements"][0]["statement_id"] = "other-statement"
        elif change == "request":
            request = next(
                m for m in messages if isinstance(m, AIMessage) and m.tool_calls
            )
            request.tool_calls.clear()
        elif change == "answer":
            messages[-1].content = "A different answer"
        else:
            assert change == "stop"
            messages[1].response_metadata["finish_reason"] = "length"
        store.put(item.parent_config, item.checkpoint, item.metadata, {})


@pytest.mark.parametrize(
    ("change", "paired"),
    [
        ("missing", False),
        ("missing", True),
        ("newer", True),
        ("receipt-status", False),
        ("missing-tool", False),
        ("duplicate-tool", False),
        ("tool-id", False),
        ("tool-name", False),
        ("artifact", False),
        ("request", False),
        ("answer", False),
        ("stop", False),
        ("case", False),
        ("audit", False),
        ("scope", False),
    ],
)
def test_no_feedback_before_exact_checkpoint_join(
    local: Path, change: str, paired: bool
) -> None:
    if paired:
        candidate._demo(local, "init")
    with patch.object(rehearsal, "publish", return_value={}) as deferred:
        candidate._demo(local, "resume" if paired else None)
    root, manifest, cases, dataset = deferred.call_args.args
    section = rehearsal.checkpoint(root, manifest)
    last = section.finished[-1]
    for completion in section.finished:
        trace = mlflow.get_trace(completion.receipt.trace_id)
        assert trace and not trace.info.assessments
    if change == "case":
        (root / "attempts.json").write_text('{"untrusted-value":[]}')
    elif change == "audit":
        (root / "audits.json").write_text("[]")
    elif change == "scope":
        history = root / "history.json"
        payload = json.loads(history.read_bytes())
        payload["scopes"] = {}
        history.write_text(json.dumps(payload))
    elif change == "receipt-status":
        changed = last.receipt.model_copy(update={"status": "cutoff"})
        section = section.model_copy(
            update={
                "finished": (
                    *section.finished[:-1],
                    last.model_copy(update={"receipt": changed}),
                )
            }
        )
    else:
        _change_checkpoint(root / "checkpoints.db", last.receipt.attempt_id, change)
    with (
        patch.object(rehearsal, "checkpoint", return_value=section),
        patch.object(mlflow, "log_feedback", wraps=mlflow.log_feedback) as feedback,
        patch.object(rehearsal, "replay", wraps=replay_saved) as replay,
        pytest.raises(ValueError) as error,
    ):
        rehearsal.publish(root, manifest, cases, dataset)
    assert last.run_id in str(error.value)
    assert "untrusted-value" not in str(error.value)
    feedback.assert_not_called()
    replay.assert_not_called()
    assert not (root / "report.json").exists()
