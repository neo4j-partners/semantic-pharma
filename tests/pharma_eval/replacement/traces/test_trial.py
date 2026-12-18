"""Phase 0B. One eligible outcome, two attempts, three execution traces."""

import pytest

from .trial import Trial


def test_replay(trial: Trial) -> None:
    saved = trial.read()
    for trace, total in zip(saved, (5, 7, 9), strict=True):
        assert trace.info.token_usage == {
            "input_tokens": total - 1,
            "output_tokens": 1,
            "total_tokens": total,
        }
    assert [t.info.state for t in saved] == ["ERROR", "OK", "OK"]
    assert saved[0].search_spans(name="read")[0].outputs == {
        "query_id": "q1",
        "forbidden": True,
    }
    assert saved[1].search_spans(name="read")[0].outputs == {
        "query_id": "q2",
        "forbidden": False,
    }
    assert saved[2].search_spans(name="unrelated")[0].outputs == {"answer": "99"}
    assert all("PRIVATE" not in t.to_json() for t in saved)
    assert trial.score(trial.extract()) == [saved[-1].info.trace_id]


def test_gap(trial: Trial) -> None:
    fixed = trial.extract()
    trial.delete_failed()
    with pytest.raises(ValueError, match="coverage"):
        trial.score(fixed)
