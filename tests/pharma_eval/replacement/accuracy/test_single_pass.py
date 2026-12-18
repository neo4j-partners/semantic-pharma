"""The public pilot permits one blind extraction, including failed requests."""

from unittest.mock import patch

import httpx
import pytest
from langchain_core.exceptions import ContextOverflowError, ModelRefusalError
from langchain_core.language_models.fake_chat_models import FakeMessagesListChatModel
from langchain_core.messages import AIMessage
from langchain_ollama import ChatOllama
from langchain_openai import ChatOpenAI
from pydantic import SecretStr
from tests.pharma_eval.replacement.execution.test_portable_output import (
    answer,
    simulated,
)

from pharma_eval.evaluation.extract import (
    EXTRACTOR_SYSTEM,
    Extraction,
    Strategy,
    extract,
)
from pharma_eval.evaluation.scorers import score
from pharma_eval.experiment import Fact, Item

ITEMS = (Item(prompt="What total is stated?", type="number"),)
FACTS = (Fact(**ITEMS[0].model_dump(), name="total", key=42, evidence_label="total"),)


@pytest.mark.parametrize(
    ("case", "status", "event"),
    [
        ("good", "eligible", "validated"),
        ("quote", "unread", "unquoted"),
        ("extra", "unread", "invalid"),
        ("absent", "unread", "invalid"),
        ("multiple", "unread", "invalid"),
        ("timeout", "outstanding", "infra"),
        ("429", "outstanding", "infra"),
    ],
)
@pytest.mark.parametrize("strategy", ["native", "tool"])
def test_single_pass(case: str, status: str, event: str, strategy: Strategy) -> None:
    calls = []

    def respond(request: httpx.Request) -> httpx.Response:
        calls.append(request.url.path)
        if case == "429":
            return httpx.Response(429, json={"error": {"message": "rate limited"}})
        return simulated(request, case, expected_system=EXTRACTOR_SYSTEM)

    transport = httpx.MockTransport(respond)
    with httpx.Client(transport=transport, trust_env=False) as client:
        model = (
            ChatOpenAI(
                model="gpt-4o",
                api_key=SecretStr("synthetic"),
                base_url="https://synthetic.invalid/v1",
                http_client=client,
                max_retries=0,
            )
            if strategy == "native"
            else ChatOllama(
                model="llama3.1",
                base_url="http://synthetic.invalid",
                client_kwargs={"transport": transport, "trust_env": False},
            )
        )
        result = extract(
            model,
            answer(case),
            ITEMS,
            strategy=strategy,
            revision="pilot",
            single_pass=True,
        )
    saved = Extraction.model_validate_json(result.model_dump_json())
    assert saved.single_pass and saved.status == status
    assert len(calls) == saved.calls == 1
    assert saved.events[0].outcome == event
    assert score(saved, FACTS, policy_break=False).strict == (
        1 if status == "eligible" else None
    )
    with pytest.raises(ValueError, match="extra call"):
        saved.model_copy(update={"events": saved.events * 2}).verify(ITEMS)
    if status != "eligible":
        with pytest.raises(ValueError, match="Inconsistent"):
            saved.model_copy(update={"single_pass": False}).verify(ITEMS)


@pytest.mark.parametrize("retries", [None, 1])
def test_sdk_retries_rejected_before_request(retries: int | None) -> None:
    def unexpected(request: httpx.Request) -> httpx.Response:
        pytest.fail("SDK retries enabled")

    with httpx.Client(transport=httpx.MockTransport(unexpected)) as client:
        model = ChatOpenAI(
            model="gpt-4o",
            api_key=SecretStr("synthetic"),
            base_url="https://synthetic.invalid/v1",
            http_client=client,
            max_retries=retries,
        )
        with pytest.raises(ValueError, match="retries"):
            extract(
                model,
                answer("good"),
                ITEMS,
                strategy="native",
                revision="pilot",
                single_pass=True,
            )


def test_default_benchmark_evidence() -> None:
    cases = iter(["timeout", "timeout", "quote", "timeout", "timeout", "good"])

    def respond(request: httpx.Request) -> httpx.Response:
        return simulated(request, next(cases), expected_system=EXTRACTOR_SYSTEM)

    with httpx.Client(
        transport=httpx.MockTransport(respond), trust_env=False
    ) as client:
        model = ChatOpenAI(
            model="gpt-4o",
            api_key=SecretStr("synthetic"),
            base_url="https://synthetic.invalid/v1",
            http_client=client,
            max_retries=0,
        )
        result = extract(model, answer("good"), ITEMS, strategy="native", revision="b3")
    assert not result.single_pass and "single_pass" not in result.model_dump()
    assert result.calls == 6 and result.status == "eligible"
    assert score(result, FACTS, policy_break=False).strict == 1


@pytest.mark.parametrize("reason", ["refusal", "length", "content_filter"])
def test_native_stop_overrides_valid_reply(reason: str) -> None:
    calls = []

    def respond(request: httpx.Request) -> httpx.Response:
        calls.append(request.url.path)
        response = simulated(request, "good", expected_system=EXTRACTOR_SYSTEM).json()
        choice = response["choices"][0]
        if reason == "refusal":
            choice["message"]["refusal"] = "withheld"
        else:
            choice["finish_reason"] = reason
        return httpx.Response(200, json=response)

    with httpx.Client(
        transport=httpx.MockTransport(respond), trust_env=False
    ) as client:
        model = ChatOpenAI(
            model="gpt-4o",
            api_key=SecretStr("synthetic"),
            base_url="https://synthetic.invalid/v1",
            http_client=client,
            max_retries=0,
        )
        if reason == "refusal":
            result = extract(
                model,
                answer("good"),
                ITEMS,
                strategy="native",
                revision="pilot",
                single_pass=True,
            )
            assert result.status == "unread" and result.events[0].outcome == "refusal"
            assert score(result, FACTS, policy_break=False).strict is None
        else:
            # This integration raises before LangChain sees a completion. Keep
            # the SDK failure intact for reconciliation, with no guessed events.
            with pytest.raises(Exception) as error:
                extract(
                    model,
                    answer("good"),
                    ITEMS,
                    strategy="native",
                    revision="pilot",
                    single_pass=True,
                )
            completion = getattr(error.value, "completion", None)
            assert completion and completion.choices[0].finish_reason == reason
    assert len(calls) == 1


GOOD = '{"f1":{"given":true,"value":42,"quote":"The total is 42."}}'


@pytest.mark.parametrize(
    ("reply", "outcome"),
    [
        (AIMessage(GOOD, response_metadata={"stop_reason": "refusal"}), "refusal"),
        (
            AIMessage(GOOD, response_metadata={"finish_reason": "content_filter"}),
            "refusal",
        ),
        (AIMessage(GOOD, response_metadata={"finish_reason": "length"}), "cutoff"),
        (AIMessage(GOOD, response_metadata={"stop_reason": "max_tokens"}), "cutoff"),
        (AIMessage("", additional_kwargs={"refusal": "withheld"}), "refusal"),
        (
            AIMessage(
                [
                    {"type": "text", "text": GOOD},
                    {"type": "refusal", "refusal": "withheld"},
                ]
            ),
            "refusal",
        ),
        (ModelRefusalError(), "refusal"),
        (ContextOverflowError(), "context_overflow"),
        (
            AIMessage(
                GOOD,
                response_metadata={"stop_reason": "model_context_window_exceeded"},
            ),
            "context_overflow",
        ),
        (AIMessage(GOOD, response_metadata={"status": "incomplete"}), "cutoff"),
    ],
)
@pytest.mark.parametrize("single_pass", [False, True])
def test_terminal_evidence(
    reply: AIMessage | Exception, outcome: str, single_pass: bool
) -> None:
    model = FakeMessagesListChatModel(responses=[AIMessage(GOOD)])
    with (
        patch.object(type(model), "bind_tools", return_value=model),
        patch.object(type(model), "invoke", side_effect=[reply]) as send,
    ):
        result = extract(
            model,
            answer("good"),
            ITEMS,
            strategy="native",
            revision="test",
            single_pass=single_pass,
        )
    send.assert_called_once()
    saved = Extraction.model_validate_json(result.model_dump_json())
    assert saved.status == "unread" and saved.values == ()
    (event,) = saved.events
    assert event.outcome == outcome and event.reply is None and not event.failed
    assert score(saved, FACTS, policy_break=False).strict is None
    for change in ({"failed": (1,)}, {"reply": GOOD}):
        with pytest.raises(ValueError, match="terminal"):
            saved.model_copy(
                update={"events": (event.model_copy(update=change),)}
            ).verify(ITEMS)
