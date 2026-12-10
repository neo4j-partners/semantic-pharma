"""The model client harness.yaml llm.route names, a credential-free Gateway preview
and an explicit live connectivity check."""

from __future__ import annotations

import argparse
import json
from typing import Any

from pharma_eval.agent.config import HarnessConfig, LLMRoute, load_harness_config
from pharma_eval.agent.cost import cost_usd
from pharma_eval.agent.llm import AnthropicMessagesClient, Gateway
from pharma_semantic.shared.cli_common import EXIT_OK

CHECK_SYSTEM = "You are a connectivity check. Answer in one word."
CHECK_MESSAGE = "Reply with the word OK."
CHECK_MAX_TOKENS = 2048
CHECK_TAGS = {"purpose": "gateway-check"}


def model_client(harness: HarnessConfig, *, max_tokens: int) -> AnthropicMessagesClient:
    """The client for harness.yaml llm.route. The gateway sends llm.endpoint and the
    Anthropic API sends harness.yaml model."""
    match harness.llm.route:
        case LLMRoute.GATEWAY:
            return AnthropicMessagesClient.for_gateway(
                Gateway.from_env(harness),
                model=harness.llm.endpoint,
                max_tokens=max_tokens,
                effort=harness.effort,
                thinking_display=harness.thinking_display,
            )
        case LLMRoute.ANTHROPIC:
            return AnthropicMessagesClient.for_anthropic(
                model=harness.model,
                max_tokens=max_tokens,
                effort=harness.effort,
                thinking_display=harness.thinking_display,
            )


def cmd_gateway_check(args: argparse.Namespace) -> int:
    """One short message on llm.route with the harness settings.

    It streams, with adaptive thinking, the effort and top-level prompt caching, so
    a route that refuses any of them fails here and not in the first run. On the
    anthropic route, a missing key fails here with the SDK's own error.
    """
    harness = load_harness_config(args.config_dir / "harness.yaml")
    messages: list[dict[str, Any]] = [{"role": "user", "content": CHECK_MESSAGE}]
    if args.dry_run:
        gateway = Gateway.from_env(harness)
        llm = AnthropicMessagesClient.for_preview(
            gateway,
            model=harness.llm.endpoint,
            max_tokens=CHECK_MAX_TOKENS,
            effort=harness.effort,
            thinking_display=harness.thinking_display,
        )
        preview = llm.preview(system=CHECK_SYSTEM, messages=messages, tags=CHECK_TAGS)
        print(f"{preview.method} {preview.url}")
        for name, value in sorted(preview.headers.items()):
            print(f"{name}: {value}")
        print(json.dumps(preview.body, indent=2))
        print(f"not sent. The token comes from Databricks profile {gateway.profile}.")
        return EXIT_OK
    llm = model_client(harness, max_tokens=CHECK_MAX_TOKENS)
    response = llm.create(system=CHECK_SYSTEM, messages=messages, tags=CHECK_TAGS)
    text = "".join(
        block.get("text", "")
        for block in response.content
        if block.get("type") == "text"
    )
    print(f"model: {response.model}")
    print(f"stop_reason: {response.stop_reason}")
    print(f"blocks: {[block.get('type') for block in response.content]}")
    print(f"text: {text!r}")
    print(f"usage: {response.usage.as_dict()}")
    print(f"cost_usd: {cost_usd(response.usage, harness.prices)}")
    return EXIT_OK
