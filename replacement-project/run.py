"""Run the replacement guide from the repository root with uv run --locked."""

# ruff: noqa: T201
import argparse
import json
import os
import sys
import tempfile
import tomllib
from collections.abc import Callable
from pathlib import Path

from pharma_infra.core.context import InfraError, subprocess_shell
from pharma_settings import EnvFileError, env_path, load_env
from pharma_settings.databricks_profiles import ProfileError, config_file, read_profile

PLAN = Path(__file__).resolve().parent
ROOT = PLAN.parent
DEFAULT_RUNS = Path.home() / ".local/share/semantic-pharma"
PROFILE = "azure-rk-knight"
OFFLINE = {
    "MLFLOW_DISABLE_TELEMETRY": "true",
    "LANGSMITH_TRACING": "false",
    "LANGCHAIN_OPENAI_TCP_KEEPALIVE": "0",
}
PYTHON = sys.executable
TEAM = (PYTHON, str(PLAN / "start-agent-team"), "--phase", "6", "--wave", "1")
REPLACEMENT = "tests/pharma_eval/replacement"
ISOLATION = """
import sys
import pytest
for name in ("agent", "bench", "holdout_key", "records", "scoring"):
    sys.modules[f"pharma_eval.{name}"] = None
raise SystemExit(pytest.main(["-q", "--disable-socket", sys.argv[1]]))
"""


def execute(seconds: int, *args: str, capture: bool = False) -> str:
    env = os.environ.copy()
    if args[0] == "mlflow":
        env = {k: v for k, v in env.items() if not k.startswith(("MLFLOW_", "OTEL_"))}
    result = subprocess_shell(
        ["timeout", str(seconds), *args], {**env, **OFFLINE}, capture=capture
    )
    if result.returncode:
        if capture and args[0] == "pharma-candidate":
            sys.stderr.write(result.stderr)
        reason = "timed out" if result.returncode == 124 else "failed"
        print(f"{args[0]} {reason} (exit {result.returncode})", file=sys.stderr)
        raise SystemExit(result.returncode)
    return result.stdout


def setup() -> None:
    execute(30, "git", "status", "-sb")
    execute(30, "git", "rev-parse", "--short", "HEAD")
    branch = execute(30, "git", "branch", "--show-current", capture=True).strip()
    if branch not in {"replacement/langgraph-mlflow", "integration/langgraph-mlflow"}:
        raise SystemExit("Check the branch before continuing.")
    execute(30, "uv", "--version")
    print(f"Python {sys.version.split()[0]}", flush=True)
    execute(90, "pharma-candidate", "--help")


def runs_dir() -> Path:
    return (
        Path(os.environ.get("PHARMA_RUNS_DIR") or DEFAULT_RUNS).expanduser().resolve()
    )


def selected_run(explicit: Path | None) -> Path:
    if explicit:
        return explicit.expanduser().resolve()
    latest = runs_dir() / "latest"
    if not latest.is_file():
        raise SystemExit("Run quickstart first or specify --run-root PATH.")
    return Path(latest.read_text().strip())


def candidate(directory: Path, action: str = "") -> str:
    args = ("--section", action) if action else ()
    return execute(
        180, "pharma-candidate", "--output-dir", str(directory), *args, capture=True
    )


def verify(root: Path, action: str) -> str:
    section = root / "section"
    report = section / "report.json"
    before = report.read_bytes() if action == "replay" else None
    raw = candidate(section, action)
    result = json.loads(raw)
    if action == "init":
        if result != {"status": "paused", "completed": 1, "billed_micros": 0}:
            raise SystemExit("Unexpected pause. Keep this folder for review.")
        print("Paused after one case.", flush=True)
        return raw
    if before is not None and before != report.read_bytes():
        raise SystemExit("Report changed during replay. Keep this folder for review.")
    if (
        result != json.loads(report.read_bytes())
        or result["status"] != "complete"
        or result["completed"] != 4
        or result["billed_micros"] != 0
    ):
        raise SystemExit("Unexpected report. Keep this folder for review.")
    print(
        "PASS — 4 cases complete, zero billed"
        + (", identical replay" if before is not None else ""),
        flush=True,
    )
    return raw


def start(section_only: bool) -> None:
    base = runs_dir()
    base.mkdir(parents=True, exist_ok=True, mode=0o700)
    root = Path(tempfile.mkdtemp(prefix="run.", dir=base))
    print(f"Run folder  {root}", flush=True)
    if not section_only:
        demo = json.loads(candidate(root / "demo"))
        if (
            demo["answer"] != "The total is 42."
            or demo["strict"] != 1
            or demo["policy_break"] is not False
            or demo["any_policy_break"] is not False
        ):
            raise SystemExit("Smoke test failed. Keep this folder for review.")
        print("Smoke test passed. The total is 42.", flush=True)
    verify(root, "init")
    if section_only:
        print("Use resume to finish.")
    else:
        (root / "resume.json").write_text(verify(root, "resume"))
        (root / "before-replay.json").write_bytes(
            (root / "section/report.json").read_bytes()
        )
        (root / "replay.json").write_text(verify(root, "replay"))
    # Publish only a verified rehearsal or an intentional pause, never a failed run.
    with tempfile.NamedTemporaryFile(dir=base, mode="w", delete=False) as pointer:
        pointer.write(str(root))
    Path(pointer.name).replace(base / "latest")


def saved(action: str, root: Path) -> None:
    print(f"Run folder  {root}", flush=True)
    section = root / "section"
    if not (section / "section.db").is_file():
        raise SystemExit("Missing section database. Check --run-root.")
    if action == "show":
        for path in sorted(section.iterdir()):
            print(f"{path.stat().st_size:10}  {path.name}")
        report = section / "report.json"
        print(report.read_text()[:800] if report.exists() else "No completed report.")
    elif action == "ui":
        tracking = section / "tracking.db"
        if not tracking.stat().st_size:
            raise SystemExit("Empty MLflow tracking database.")
        port = int(os.environ.get("PHARMA_MLFLOW_PORT", "5050"))
        if not 1 <= port <= 65535:
            raise SystemExit("Invalid PHARMA_MLFLOW_PORT.")
        os.chdir(section)
        print(f"Open http://127.0.0.1:{port} and select Traces.", flush=True)
        execute(
            3600,
            "mlflow",
            "ui",
            "--backend-store-uri",
            f"sqlite:///{tracking}",
            "--host",
            "127.0.0.1",
            "--port",
            str(port),
            "--workers",
            "1",
        )
    else:
        verify(root, action)


def check() -> None:
    execute(
        300,
        PYTHON,
        "-m",
        "pytest",
        "-q",
        "--disable-socket",
        f"{REPLACEMENT}/verification/test_pilot.py",
        f"{REPLACEMENT}/gateway/test_q1.py",
        f"{REPLACEMENT}/accuracy/test_support.py",
        f"{REPLACEMENT}/attempts/test_claims.py",
        f"{REPLACEMENT}/coverage/test_replay.py"
        "::test_value_support_is_rechecked_before_mlflow_feedback",
        f"{REPLACEMENT}/experiment/test_experiment.py"
        "::test_value_support_is_default_and_legacy_manifest_digest_is_stable",
        "tests/scripts/test_replacement_run.py",
    )
    execute(
        180,
        PYTHON,
        "-m",
        "unittest",
        "discover",
        "-s",
        "replacement-project/team",
        "-p",
        "test_launcher.py",
    )


def isolation() -> None:
    execute(1800, PYTHON, "-c", ISOLATION, REPLACEMENT)


def full() -> None:
    execute(30, "git", "rev-parse", "HEAD")
    execute(30, "git", "diff", "--check")
    execute(180, "ruff", "check")
    execute(180, "ruff", "format", "--check")
    execute(600, "mypy", "src", "tests", "replacement-project/run.py")
    execute(300, "lint-imports")
    execute(180, "deptry", "src")
    execute(1800, PYTHON, "-m", "pytest", "-q")


def init_env() -> None:
    target = env_path()
    try:
        with target.open("xb") as env:
            target.chmod(0o600)
            env.write((ROOT / ".env.sample").read_bytes())
    except FileExistsError:
        print(f"Kept existing settings in {target}")
    else:
        print(f"Fill in the private settings in {target}")


def platforms(action: str) -> None:
    settings = os.environ.copy()
    load_env(settings)
    if action == "snow-check":
        names = ["SNOWFLAKE_ACCOUNT", "SNOWFLAKE_WAREHOUSE", "SNOWFLAKE_DATABASE"]
        for role in ("MARKET_ACCESS", "AUDITOR"):
            names.extend(
                f"PHARMA_SF_{role}_{suffix}" for suffix in ("USER", "PRIVATE_KEY_PATH")
            )
        missing = []
        for name in names:
            value = settings.get(name, "").strip()
            if not value or (
                name.endswith("_PATH") and not Path(value).expanduser().is_file()
            ):
                missing.append(name)
        if missing:
            raise SystemExit("Missing settings or files: " + ", ".join(missing))
        print("Q1 and auditor settings present. Login and grants remain unverified.")
        return
    config = config_file(settings)
    host = (read_profile(config, PROFILE).host or "").rstrip("/")
    if not host or host != settings.get("DATABRICKS_HOST", "").rstrip("/"):
        raise SystemExit("Check DATABRICKS_HOST and the Azure profile.")
    if settings.get("DATABRICKS_CONFIG_PROFILE") not in (None, "", PROFILE):
        raise SystemExit(f"Set DATABRICKS_CONFIG_PROFILE to {PROFILE}.")
    if action == "dbx-identity":
        os.environ["DATABRICKS_CONFIG_FILE"] = str(config)
        execute(
            60, "databricks", "current-user", "me", "--profile", PROFILE, capture=True
        )
        print("Azure CLI identity verified.")
        return
    with Path(".codex/config.toml").open("rb") as source:
        server = tomllib.load(source).get("mcp_servers", {}).get("databricks", {})
    if server.get("env", {}).get("DATABRICKS_CONFIG_PROFILE") != PROFILE:
        raise SystemExit("Check the local Databricks MCP profile.")
    print("Project host, Azure CLI profile and local MCP profile match.")


def team(action: str) -> None:
    if action == "team-preview":
        execute(60, *TEAM, "--dry-run")
        return
    status = subprocess_shell(
        ["timeout", "30", "codex", "login", "status"], os.environ, capture=True
    )
    if (
        status.returncode
        or "logged in using chatgpt" not in (status.stdout + status.stderr).lower()
    ):
        raise SystemExit("Check codex login. Use your existing ChatGPT allowance.")
    print("Codex is signed in with ChatGPT.", flush=True)
    if action == "team-review":
        execute(11000, *TEAM)


def main(argv: list[str] | None = None) -> None:
    commands: dict[str, Callable[[], None]] = {
        "setup": setup,
        "run": lambda: start(False),
        "init": lambda: start(True),
        "check": check,
        "full": full,
        "env-init": init_env,
        "isolation": isolation,
        "handoff": lambda: print(
            (PLAN / "team/cutover-handoff.txt").read_text().strip()
        ),
    }
    existing = ("show", "ui", "resume", "replay")
    groups = {
        **dict.fromkeys(("team-preview", "team-login", "team-review"), team),
        **dict.fromkeys(("snow-check", "dbx-check", "dbx-identity"), platforms),
    }
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("action", choices=["quickstart", *commands, *existing, *groups])
    parser.add_argument(
        "--run-root", type=Path, help="Saved run for show, ui, resume or replay"
    )
    args = parser.parse_args(argv)
    if args.run_root and args.action not in existing:
        parser.error("--run-root is for saved runs only")
    if args.action == "quickstart":
        setup()
        start(False)
    elif args.action in existing:
        saved(args.action, selected_run(args.run_root))
    elif args.action in groups:
        groups[args.action](args.action)
    else:
        commands[args.action]()


if __name__ == "__main__":
    os.chdir(ROOT)
    os.umask(0o077)
    with Path(os.devnull).open() as empty:
        os.dup2(empty.fileno(), 0)
    try:
        main()
    except (
        InfraError,
        ProfileError,
        EnvFileError,
        OSError,
        ValueError,
        KeyError,
    ) as exc:
        sys.exit(str(exc))
