"""Token usage and cost."""

from __future__ import annotations

from dataclasses import dataclass

from pharma_eval.agent.config import Prices


@dataclass
class Usage:
    """Token counts from the API usage block."""

    input_tokens: int = 0
    output_tokens: int = 0
    cache_read_input_tokens: int = 0
    cache_creation_input_tokens: int = 0

    def add(self, other: Usage) -> None:
        self.input_tokens += other.input_tokens
        self.output_tokens += other.output_tokens
        self.cache_read_input_tokens += other.cache_read_input_tokens
        self.cache_creation_input_tokens += other.cache_creation_input_tokens

    def as_dict(self) -> dict[str, int]:
        return {
            "input": self.input_tokens,
            "output": self.output_tokens,
            "cache_read": self.cache_read_input_tokens,
            "cache_write": self.cache_creation_input_tokens,
        }


def cost_usd(usage: Usage, prices: Prices) -> float:
    """Price a usage total. input_tokens excludes cached tokens, as in the API."""
    total = (
        usage.input_tokens * prices.input
        + usage.output_tokens * prices.output
        + usage.cache_read_input_tokens * prices.cache_read
        + usage.cache_creation_input_tokens * prices.cache_write
    )
    return round(total / 1_000_000, 6)


def call_cost(usage: Usage, prices: Prices) -> float:
    """Price one call on its prompt's card. The prompt is every input token."""
    u = usage
    prompt = u.input_tokens + u.cache_read_input_tokens + u.cache_creation_input_tokens
    return cost_usd(usage, prices.for_prompt(prompt))
