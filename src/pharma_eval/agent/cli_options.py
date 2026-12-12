"""Command-line options for pharma-eval."""

from __future__ import annotations

import argparse
from collections.abc import Callable
from pathlib import Path

from pharma_eval.records import B2_ARMS, Arm
from pharma_semantic.shared.cli_common import DEFAULT_CONFIG, DEFAULT_DEV_QUESTIONS


def _build_parser(
    cmd_dry_run: Callable[[argparse.Namespace], int],
    cmd_gateway_check: Callable[[argparse.Namespace], int],
    cmd_snowflake_preflight: Callable[[argparse.Namespace], int],
) -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="pharma-eval", description="pharma-eval: run the agent harness."
    )
    sub = parser.add_subparsers(dest="command", required=True)
    dry = sub.add_parser("dry-run", help="every arm on one dev question with fakes")
    dry.add_argument("--config-dir", type=Path, default=DEFAULT_CONFIG)
    dry.add_argument("--harness", type=Path, help="default: <config-dir>/harness.yaml")
    dry.add_argument("--arms", nargs="+", default=list(B2_ARMS), choices=list(Arm))
    dry.add_argument("--questions", type=Path, default=DEFAULT_DEV_QUESTIONS)
    dry.add_argument("--question-id", default="DEV01")
    dry.add_argument("--results-dir", type=Path, required=True)
    dry.set_defaults(func=cmd_dry_run)

    check = sub.add_parser(
        "gateway-check", help="send one short message through the AI Gateway"
    )
    check.add_argument("--config-dir", type=Path, default=DEFAULT_CONFIG)
    check.add_argument(
        "--dry-run",
        action="store_true",
        help="print the request with the token redacted, and send nothing",
    )
    check.set_defaults(func=cmd_gateway_check)

    preflight = sub.add_parser(
        "snowflake-preflight",
        help="sign in as each Snowflake role and check its data, policies and catalog",
    )
    preflight.add_argument("--config-dir", type=Path, default=DEFAULT_CONFIG)
    preflight.add_argument("--manifest", type=Path, default=Path("data/manifest.json"))
    preflight.add_argument(
        "--plan-dir", type=Path, help="also check the layer deployed from this plan"
    )
    preflight.set_defaults(func=cmd_snowflake_preflight)
    return parser
