"""Configure Databricks MCP servers in this project's Codex settings."""

# This command writes its proposed configuration and next steps to the terminal.
# ruff: noqa: T201

import argparse
import json
import shlex
import shutil
import sys
import tempfile
import tomllib
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

PROJECT = Path(__file__).resolve().parents[1]
PROFILE = "aws-partner-rk"
DOCS_URL = "https://developers.databricks.com/api/mcp"
GENIE_NAME = "databricks-genie-one"
GENIE_SERVICE = "/ai-gateway/mcp-services/system.ai.genie_one_mcp"
CODEX_CLIENT_ID = "https://chatgpt.com/oauth/codex/client.json"


def workspace_block(dev_kit_dir: Path | None) -> str:
    runner = Path("databricks-mcp-server/run_server.py")
    installed = Path.home() / ".ai-dev-kit"
    if dev_kit_dir is None and (installed / "repo" / runner).is_file():
        python = installed / ".venv/bin/python"
        if python.is_file():
            command = str(python)
            args = [str(installed / "repo" / runner)]
        else:
            raise ValueError(
                "AI Dev Kit is missing its Python runtime. Pass --dev-kit-dir."
            )
    else:
        checkout = dev_kit_dir or Path.home() / "projects/databricks/ai-dev-kit"
        checkout = checkout.expanduser().resolve()
        if not (checkout / runner).is_file():
            raise ValueError("AI Dev Kit checkout not found. Pass --dev-kit-dir PATH.")
        if shutil.which("uv") is None:
            raise ValueError("Install uv to run the AI Dev Kit checkout.")
        command = "uv"
        args = ["run", "--directory", str(checkout), "python", str(runner)]

    return (
        "[mcp_servers.databricks]\n"
        f"command = {json.dumps(command, ensure_ascii=False)}\n"
        f"args = {json.dumps(args, ensure_ascii=False)}\n"
        "[mcp_servers.databricks.env]\n"
        f'DATABRICKS_CONFIG_PROFILE = "{PROFILE}"'
    )


def genie_block(workspace_url: str | None) -> str:
    if workspace_url is None:
        try:
            from databricks.sdk import WorkspaceClient  # noqa: PLC0415
            from databricks.sdk.config import Config  # noqa: PLC0415

            from pharma_settings.databricks_profiles import (  # noqa: PLC0415
                config_file,
                read_profile,
            )

            profile_path = config_file()
            profile = read_profile(profile_path, PROFILE)
            config = Config(
                host=profile.host,
                profile=PROFILE,
                config_file=str(profile_path),
                http_timeout_seconds=5,
                retry_timeout_seconds=5,
            )
            workspace = WorkspaceClient(config=config)
            workspace_url = (
                f"{workspace.config.host.rstrip('/')}?o={workspace.get_workspace_id()}"
            )
        except Exception as exc:
            raise ValueError(
                f"Workspace discovery via {PROFILE} failed ({type(exc).__name__}). "
                "Pass --workspace-url with the HTTPS workspace URL "
                "containing ?o=<workspace-id>."
            ) from exc

    parsed = urlsplit(workspace_url)
    workspace_ids = parse_qs(parsed.query).get("o", [])
    if (
        parsed.scheme != "https"
        or not parsed.hostname
        or parsed.username is not None
        or any(char.isspace() for char in parsed.netloc)
        or len(workspace_ids) != 1
        or not workspace_ids[0].isascii()
        or not workspace_ids[0].isdecimal()
    ):
        raise ValueError(
            "Use an HTTPS Databricks workspace URL containing ?o=<workspace-id>."
        )
    url = f"https://{parsed.netloc}{GENIE_SERVICE}?o={workspace_ids[0]}"
    return (
        f"[mcp_servers.{GENIE_NAME}]\n"
        f"url = {json.dumps(url)}\n"
        'scopes = ["ai-gateway", "offline_access"]\n'
        f"[mcp_servers.{GENIE_NAME}.oauth]\n"
        f'client_id = "{CODEX_CLIENT_ID}"'
    )


def print_genie_login(url: str) -> None:
    # The standalone MCP subcommand can use explicit config overrides even
    # when it does not load the project config. OAuth is cached by server and URL.
    key = f"mcp_servers.{GENIE_NAME}"
    login = [
        "codex",
        "mcp",
        "login",
        GENIE_NAME,
        "-c",
        f"{key}.url={json.dumps(url)}",
        "-c",
        f'{key}.oauth.client_id="{CODEX_CLIENT_ID}"',
        "--scopes",
        "ai-gateway,offline_access",
    ]
    print(f"Sign in to Genie One with:\n{shlex.join(login)}")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--workspace", action="store_true", help="Add the AI Dev Kit workspace MCP."
    )
    parser.add_argument(
        "--dev-kit-dir", type=Path, help="AI Dev Kit checkout for --workspace."
    )
    parser.add_argument(
        "--genie", action="store_true", help="Add the Unity Gateway Genie One MCP."
    )
    parser.add_argument(
        "--workspace-url",
        help="For --genie, use this URL with ?o= instead of discovery.",
    )
    parser.add_argument(
        "--dry-run", action="store_true", help="Print the proposed TOML additions."
    )
    args = parser.parse_args()
    if args.workspace_url and not args.genie:
        parser.error("--workspace-url requires --genie")
    if args.dev_kit_dir and not args.workspace:
        parser.error("--dev-kit-dir requires --workspace")

    path = PROJECT / ".codex/config.toml"
    try:
        original = path.read_text() if path.exists() else ""
        existing = tomllib.loads(original).get("mcp_servers", {})
        blocks = {"devhub-docs": f'[mcp_servers.devhub-docs]\nurl = "{DOCS_URL}"'}
        if args.workspace and "databricks" not in existing:
            blocks["databricks"] = workspace_block(args.dev_kit_dir)
        if args.genie and GENIE_NAME not in existing:
            blocks[GENIE_NAME] = genie_block(args.workspace_url)
        additions = "\n\n".join(
            block for name, block in blocks.items() if name not in existing
        )
        if additions:
            separator = "\n" if original.endswith("\n") else "\n\n"
            updated = f"{original}{separator if original else ''}{additions}\n"
            tomllib.loads(updated)
            if args.dry_run:
                print(additions)
            else:
                path.parent.mkdir(exist_ok=True)
                with tempfile.NamedTemporaryFile(
                    mode="w", encoding="utf-8", dir=path.parent, delete=False
                ) as output:
                    temporary = Path(output.name)
                    try:
                        output.write(updated)
                        output.close()
                        temporary.replace(path)
                    finally:
                        temporary.unlink(missing_ok=True)
                print(f"Updated {path.relative_to(PROJECT)}.")
        else:
            print("The requested project MCP entries already exist.")
    except (OSError, ValueError) as exc:
        print(f"Setup failed: {exc}", file=sys.stderr)
        return 1

    if args.workspace and "databricks" in existing:
        print("Reused the existing project databricks entry and its profile settings.")
    if GENIE_NAME in blocks:
        url = tomllib.loads(blocks[GENIE_NAME])["mcp_servers"][GENIE_NAME]["url"]
        print_genie_login(url)
    print("Reopen Codex in the trusted project and use /mcp to check the connection.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
