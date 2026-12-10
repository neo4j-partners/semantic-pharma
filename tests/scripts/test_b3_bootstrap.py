"""The B3 bootstrap: the hooks, settings and agent files point at b3.

At tag b2-start these files named the B2 tree, its folders, its state and the
b2 branch. A session in the b3 tree would then have written into B2's watcher
log and made worktrees in B2's folder. These tests pin the b3 values and the
push rule, which allows only `b3` and `op/b3-*`.
"""

import importlib.util
import io
import json
import os
import re
import sys
from collections.abc import Callable
from functools import partial
from pathlib import Path
from types import ModuleType

import pytest

_ROOT = Path(__file__).resolve().parents[2]
_HOOKS = _ROOT / ".claude" / "hooks"
_BASE = Path.home() / "projects" / "neo4j-field"


def _load(name: str) -> ModuleType:
    spec = importlib.util.spec_from_file_location(name, _HOOKS / f"{name}.py")
    if spec is None or spec.loader is None:
        raise ImportError(name)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def _load_script(rel: str) -> ModuleType:
    """A script loaded by path, under a name no other test uses."""
    name = "b3_" + rel.replace("/", "_").removesuffix(".py")
    spec = importlib.util.spec_from_file_location(name, _ROOT / rel)
    if spec is None or spec.loader is None:
        raise ImportError(rel)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


rules = _load("guard_rules")
notify = _load("notify")
LEAD = str(rules.LEAD_TREE)
WPA = f"{rules.WP}/agent-a1"


def test_the_guard_names_the_b3_tree_folders_and_branch() -> None:
    assert rules.LEAD_TREE == _BASE / "semantic-pharma-b3"
    assert rules.WP == _BASE / "semantic-pharma-b3-wp"
    assert rules.SCRATCH == _BASE / "semantic-pharma-b3-scratch"
    assert rules.LEAD_BRANCH == "b3"
    assert rules.BUILDER_PREFIX == "op/b3-"
    assert rules.SEALED == _BASE / "semantic-pharma-b3-sealed"


def _blocked(command: str, cwd: str, agent: str | None) -> bool:
    try:
        rules.check_bash(command, Path(cwd), agent)
    except SystemExit as stop:
        assert stop.code == 2
        return True
    return False


def _reason(check: Callable[[], None], capsys: pytest.CaptureFixture[str]) -> str:
    """The block reason, or "" when the call passes."""
    capsys.readouterr()
    try:
        check()
    except SystemExit as stop:
        assert stop.code == 2
        return capsys.readouterr().err
    return ""


VIEW = str(rules.AUTHOR_VIEW)
# Each agent kind and the working folder it runs in.
AGENTS = {
    "lead": (LEAD, None),
    "builder": (WPA, "builder"),
    "reviewer": (WPA, "reviewer"),
    "question-author": (VIEW, "question-author"),
    "key-checker": (VIEW, "key-checker"),
}
B2_FOLDERS = ("b2", "b2-wp", "b2-scratch", "b2-sealed")


@pytest.fixture(autouse=True)
def _no_git_in_b2(monkeypatch: pytest.MonkeyPatch) -> None:
    """These tests name the B2 folders, so the guard must never run git there."""
    real = rules.git_out

    def git_out(path: Path, *args: str) -> str | None:
        assert "semantic-pharma-b2" not in str(path), path
        out: str | None = real(path, *args)
        return out

    monkeypatch.setattr(rules, "git_out", git_out)


def _uses(folder: str) -> list[tuple[str, str]]:
    """A file tool Read and three Bash commands that use one folder."""
    return [
        ("Read", f"{folder}/CLAUDE.md"),
        ("Bash", f"cat {folder}/CLAUDE.md"),
        ("Bash", f"grep -r x {folder}"),
        ("Bash", f"cd {folder}"),
    ]


def _check(tool: str, text: str, who: str) -> Callable[[], None]:
    cwd, agent = AGENTS[who]
    if tool == "Read":
        tool_input: dict[str, object] = {"file_path": text}
        return lambda: rules.check_paths("Read", tool_input, Path(cwd), agent)
    return lambda: rules.check_bash(text, Path(cwd), agent)


@pytest.mark.parametrize("folder", B2_FOLDERS)
@pytest.mark.parametrize("who", AGENTS)
def test_every_agent_is_fenced_off_the_b2_folders(
    who: str, folder: str, capsys: pytest.CaptureFixture[str]
) -> None:
    for tool, text in _uses(f"{_BASE}/semantic-pharma-{folder}"):
        # The B2 sealed folder is on the read allow-list for all but the authors.
        opened = tool == "Read" and folder == "b2-sealed" and who not in rules.AUTHORS
        reason = _reason(_check(tool, text, who), capsys)
        assert reason == "" if opened else "B2 folders" in reason, text
    for command in (
        f"cd ../semantic-pharma-{folder}",
        f"git -C {_BASE}/semantic-pharma-{folder} log",
    ):
        assert "B2 folders" in _reason(_check("Bash", command, who), capsys), command


def test_the_b2_fence_compares_whole_folder_names(
    capsys: pytest.CaptureFixture[str],
) -> None:
    for folder in B2_FOLDERS:
        path = _BASE / f"semantic-pharma-{folder}" / "x"
        assert "B2 folders" in _reason(partial(rules.check_path, path, None), capsys)
    for name in (
        "semantic-pharma-b20",
        "semantic-pharma-b2-notes",
        "semantic-pharma-b3",
    ):
        assert (
            _reason(partial(rules.check_path, _BASE / name / "x", None), capsys) == ""
        )
        assert not _blocked(f"cat {_BASE}/{name}/x", LEAD, None)


@pytest.fixture
def fake_b2(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Fake B2 folders in a temp tree, with data, secrets and a symlink."""
    base = tmp_path.resolve()
    roots = tuple(base / f"semantic-pharma-{f}" for f in B2_FOLDERS)
    monkeypatch.setattr(rules, "B2_ROOTS", roots)
    tree = roots[0]
    for rel in (
        "eval/results/b2/r.json",
        "eval/results/b2/b2-live.env",
        "eval/results/p0/r.json",
        "runs-local/b2/run.json",
        "runs-local/b2/aws-credentials.json",
        "eval/questions/dev.yaml",
        "eval/golden/golden_answers.json",
        "docs/b2/approval.md",
        "docs/b2/.claude/settings.local.json",
        "runs-local/b2/linked/plain.json",
        ".claude/settings.json",
        ".env",
        "CLAUDE.md",
    ):
        (tree / rel).parent.mkdir(parents=True, exist_ok=True)
        (tree / rel).write_text("x")
    for rel in (
        "semantic-pharma-b2-sealed/keys/k.yaml",
        "semantic-pharma-b2-scratch/n",
    ):
        (base / rel).parent.mkdir(parents=True, exist_ok=True)
        (base / rel).write_text("x")
    (base / "semantic-pharma-b2-scratch/b2-live.env").write_text("x")
    # Clean: eval/results/p0, eval/questions, eval/golden and the sealed folder.
    # eval/results/b2 holds an env file, docs/b2 a settings file, runs-local/b2
    # a credentials file and links, and runs-local/b2/linked only a link out.
    (tree / "runs-local/b2/link.md").symlink_to(tree / ".env")
    (tree / "runs-local/b2/linked/out.md").symlink_to(
        base / "semantic-pharma-b2-scratch/n"
    )
    (tree / "docs/b2/conf").symlink_to(tree / ".claude")
    return base


def _file_tool(
    tool: str, tool_input: dict[str, object], who: str
) -> Callable[[], None]:
    cwd, agent = AGENTS[who]
    return partial(rules.check_paths, tool, tool_input, Path(cwd), agent)


@pytest.mark.parametrize("who", ["lead", "builder", "reviewer"])
def test_allow_listed_b2_reads_pass_for_read_grep_and_glob(
    who: str, fake_b2: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    tree, sealed = fake_b2 / "semantic-pharma-b2", fake_b2 / "semantic-pharma-b2-sealed"
    reads: list[tuple[str, dict[str, object]]] = [
        ("Read", {"file_path": f"{tree}/{rel}"})
        for rel in (
            "eval/results/b2/r.json",
            "eval/results/p0/r.json",
            "runs-local/b2/run.json",
            "eval/questions/dev.yaml",
            "eval/golden/golden_answers.json",
            "docs/b2/approval.md",
        )
    ]
    reads += [
        ("Read", {"file_path": f"{sealed}/keys/k.yaml"}),
        ("Grep", {"pattern": "x", "path": f"{tree}/eval/results/p0"}),
        ("Grep", {"pattern": "x", "path": str(sealed)}),
        ("Grep", {"pattern": "x", "path": f"{tree}/eval/results/b2/r.json"}),
        ("Glob", {"pattern": f"{tree}/eval/golden/**/*.json"}),
        ("Glob", {"pattern": "**/*.yaml", "path": f"{tree}/eval/questions"}),
    ]
    for tool, tool_input in reads:
        assert _reason(_file_tool(tool, tool_input, who), capsys) == "", tool_input


@pytest.mark.parametrize("who", ["lead", "builder", "reviewer"])
def test_b2_searches_refuse_a_secret_or_link_out_below_the_root(
    who: str, fake_b2: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    tree = fake_b2 / "semantic-pharma-b2"
    refused: list[tuple[str, dict[str, object]]] = [
        ("Grep", {"pattern": "x", "path": f"{tree}/eval/results/b2"}),
        ("Grep", {"pattern": "x", "path": f"{tree}/docs/b2"}),
        ("Grep", {"pattern": "x", "path": f"{tree}/runs-local/b2/linked"}),
        ("Grep", {"pattern": "x", "path": f"{tree}/docs/b2/conf"}),
        ("Glob", {"pattern": "**/*", "path": f"{tree}/docs/b2"}),
        ("Glob", {"pattern": f"{tree}/eval/results/b2/*.json"}),
    ]
    for tool, tool_input in refused:
        assert _reason(_file_tool(tool, tool_input, who), capsys) != "", tool_input


def test_b2_searches_refuse_a_root_past_the_walk_cap(
    fake_b2: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    root = f"{fake_b2}/semantic-pharma-b2/eval/questions"
    grep = _file_tool("Grep", {"pattern": "x", "path": root}, "lead")
    assert _reason(grep, capsys) == ""
    monkeypatch.setattr(rules, "B2_WALK_CAP", 0)
    assert _reason(grep, capsys) != ""


@pytest.mark.parametrize("who", AGENTS)
def test_case_variants_of_the_b2_folders_are_refused(
    who: str, fake_b2: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """APFS ignores case, so a case variant names the same B2 file."""
    targets = (
        fake_b2 / "Semantic-Pharma-B2-Scratch" / "b2-live.env",
        fake_b2 / "Semantic-Pharma-B2" / ".claude" / "settings.json",
    )
    link = fake_b2 / "plain" / "link"
    link.parent.mkdir()
    link.symlink_to(targets[0])
    refused: list[tuple[str, dict[str, object]]] = [
        ("Read", {"file_path": f"{fake_b2}/semantic-pharma-B2/CLAUDE.md"}),
        ("Read", {"file_path": f"{fake_b2}/semantic-pharma-B2/docs/b2/approval.md"}),
        ("Read", {"file_path": str(link)}),
    ]
    for target in targets:
        refused += [
            ("Read", {"file_path": str(target)}),
            ("Grep", {"pattern": "x", "path": str(target.parent)}),
            ("Glob", {"pattern": f"{target.parent}/*"}),
        ]
    for tool, tool_input in refused:
        assert _reason(_file_tool(tool, tool_input, who), capsys) != "", tool_input
    for command in (
        *(f"cat {t}" for t in targets),
        f"cat {link}",
        "tmux send-keys -t B2-Lead x Enter",
    ):
        assert _reason(_check("Bash", command, who), capsys) != "", command
    for path in (
        fake_b2 / "SEMANTIC-PHARMA-B2-WP" / "x",
        Path(str(rules.RUNS_LOCAL).replace("runs-local", "Runs-Local")) / "x",
    ):
        assert _reason(partial(rules.check_path, path, None), capsys) != "", path
    sealed = Path(str(rules.SEALED).replace("b3-sealed", "B3-Sealed")) / "x"
    assert _reason(partial(rules.check_path, sealed, "builder"), capsys) != ""


def test_case_variants_of_secret_file_names_are_refused() -> None:
    for name in (".ENV", ".Env.local", ".DatabricksCfg", ".E*"):
        assert rules.secret_path(Path("/x") / name), name
    for word in (".ENVRC", "./.DATABRICKSCFG"):
        assert rules.SECRET_NAME.search(word), word
        assert _blocked(f"cat {word}", LEAD, None), word
    assert rules.B2_SECRET.flags & re.I


def test_case_variants_of_the_home_secret_folders_are_refused(
    capsys: pytest.CaptureFixture[str],
) -> None:
    for path in (
        rules.HOME / ".Databricks" / "x",
        rules.HOME / ".CODEX" / "auth.json",
        rules.HOME / ".claude" / "UCode-Settings.json",
    ):
        assert _reason(partial(rules.check_path, path, None), capsys) != "", path
    for text in ("ls ~/.Databricks/", "cat /Users/x/.UCODE/k"):
        assert _reason(partial(rules.check_text, text, None), capsys) != "", text


def test_case_variants_of_the_never_list_names_are_refused(
    capsys: pytest.CaptureFixture[str],
) -> None:
    for text in (
        "1AD956697A680C71",
        "echo $Pharma_Secrets_Dir",
        "cat ~/.Config/Semantic-Pharma/k",
        "ls Semantic-Pharma/Runs-Local",
        "UCode-Settings",
    ):
        assert _reason(partial(rules.check_text, text, None), capsys) != "", text


def test_case_variants_of_the_sealed_folder_text_are_refused(
    capsys: pytest.CaptureFixture[str],
) -> None:
    upper = rules.SEALED_NAME.upper()
    for agent in ("builder", "reviewer"):
        text = f"ls {upper}/keys"
        assert _reason(partial(rules.check_text, text, agent), capsys) != "", agent
    other = "cat Semantic-Pharma-B3-Sealed/key-checker/k"
    assert _reason(partial(rules.check_text, other, "question-author"), capsys) != ""
    # The allow side keeps its case: the author's own folder as written passes.
    own = f"cat {rules.SEALED_NAME}/question-author/q"
    assert _reason(partial(rules.check_text, own, "question-author"), capsys) == ""


def test_case_variants_of_the_main_and_lead_trees_are_refused(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    main, lead = rules.BASE / "Semantic-Pharma", rules.BASE / "SEMANTIC-PHARMA-B3"
    monkeypatch.setattr(rules, "current_branch", lambda _: rules.LEAD_BRANCH)
    for check in (
        partial(rules.check_git, "reset", ["--hard"], main),
        partial(rules.check_uv, ["uv", "run", "pytest"], main),
        partial(rules.check_worktree_add, ["add", f"{main}/x"], rules.WP),
        partial(rules.check_git, "stash", ["push"], lead),
        partial(rules.check_push, ["origin", "b3"], lead),
    ):
        assert _reason(check, capsys) != "", check
    # The lead tree as written still pushes b3.
    push = partial(rules.check_push, ["origin", "b3"], rules.LEAD_TREE)
    assert _reason(push, capsys) == ""


PINNED_VARIANTS = (
    "docs/B3/Approval.md",
    ".Claude/Settings.json",
    ".Claude/Hooks/guard_rules.py",
    "docs/b2/approval.md",
    ".github/Workflows/b3.yml",
    "Claude.md",
    "Scripts/B2/Codex-Run.sh",
    "scripts/live/GUARD.py",
)
WRITES = (
    ("Edit", "file_path"),
    ("Write", "file_path"),
    ("MultiEdit", "file_path"),
    ("NotebookEdit", "notebook_path"),
)


@pytest.mark.parametrize("who", ["lead", "builder", "reviewer"])
def test_file_tools_refuse_pinned_files_in_any_case(
    who: str, capsys: pytest.CaptureFixture[str]
) -> None:
    cwd = AGENTS[who][0]
    for rel in PINNED_VARIANTS:
        for tool, key in WRITES:
            reason = _reason(_file_tool(tool, {key: f"{cwd}/{rel}"}, who), capsys)
            assert "pinned setup file" in reason, (tool, rel)
    for rel in ("docs/b3/board.md", "scripts/b2/question_set.py"):
        for tool in ("Edit", "Write"):
            tool_input: dict[str, object] = {"file_path": f"{cwd}/{rel}"}
            assert _reason(_file_tool(tool, tool_input, who), capsys) == "", rel


@pytest.mark.parametrize("who", ["lead", "builder", "reviewer"])
def test_bash_refuses_writes_to_pinned_files_in_any_case(
    who: str, capsys: pytest.CaptureFixture[str]
) -> None:
    for command in ("cat a > .Claude/settings.json", "tee docs/B3/Approval.md"):
        reason = _reason(_check("Bash", command, who), capsys)
        assert "pinned setup file" in reason, command
    assert rules.PINNED.flags & re.I
    assert _reason(_check("Bash", "cat a > docs/b3/board.md", who), capsys) == ""


def test_the_pinned_file_rule_covers_every_checkout_and_links(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    main = f"{rules.MAIN_TREE}/.claude/settings.json"
    link = tmp_path / "link"
    link.symlink_to(Path(LEAD) / ".Claude" / "Settings.json")
    for path in (main, str(link)):
        reason = _reason(_file_tool("Write", {"file_path": path}, "lead"), capsys)
        assert "pinned setup file" in reason, path


def test_file_tools_edit_the_kit_files_only_the_user_does_not_hold(
    capsys: pytest.CaptureFixture[str],
) -> None:
    """The plan ticks and the launcher and watcher work stay open to file tools."""
    edits = [("lead", "docs/plans/b3-plan.md")]
    edits += [("builder", f"scripts/b2/{n}.py") for n in ("launch", "watcher")]
    for who, rel in edits:
        tool_input: dict[str, object] = {"file_path": f"{AGENTS[who][0]}/{rel}"}
        assert _reason(_file_tool("Edit", tool_input, who), capsys) == "", rel


@pytest.mark.parametrize("who", AGENTS)
def test_b2_secrets_and_paths_off_the_allow_list_stay_refused(
    who: str, fake_b2: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    tree, scratch = (
        fake_b2 / "semantic-pharma-b2",
        fake_b2 / "semantic-pharma-b2-scratch",
    )
    refused: list[tuple[str, dict[str, object]]] = [
        ("Read", {"file_path": f"{tree}/{rel}"})
        for rel in (
            ".env",
            "eval/results/b2/b2-live.env",
            "runs-local/b2/aws-credentials.json",
            "docs/b2/.claude/settings.local.json",
            "docs/b2/conf/settings.json",
            "runs-local/b2/link.md",
            "runs-local/b2/linked/out.md",
            "docs/b2/../../.env",
            "CLAUDE.md",
        )
    ]
    refused += [
        ("Read", {"file_path": f"{scratch}/b2-live.env"}),
        ("Read", {"file_path": f"{scratch}/n"}),
        ("Read", {"file_path": f"{fake_b2}/semantic-pharma-b2-wp/x"}),
        ("Grep", {"pattern": "x", "path": str(tree)}),
        ("Grep", {"pattern": "x", "path": str(fake_b2)}),
        ("Glob", {"pattern": "../../*", "path": f"{tree}/docs/b2"}),
        ("Glob", {"pattern": f"{tree}/**"}),
        ("Edit", {"file_path": f"{tree}/docs/b2/approval.md"}),
        ("Write", {"file_path": f"{tree}/eval/results/b2/new.json"}),
        ("NotebookEdit", {"notebook_path": f"{tree}/docs/b2/n.ipynb"}),
    ]
    if who in rules.AUTHORS:
        refused.append(("Read", {"file_path": f"{tree}/docs/b2/approval.md"}))
    for tool, tool_input in refused:
        assert _reason(_file_tool(tool, tool_input, who), capsys) != "", tool_input
    for command in (
        f"cat {tree}/docs/b2/approval.md",
        f"grep -r x {tree}/eval/results/b2",
        f"git -C {tree} log",
        f"cd {tree}/docs/b2 && git status",
        "tmux send-keys -t b2-lead x Enter",
    ):
        assert _reason(_check("Bash", command, who), capsys) != "", command


# Uses of the matching b3 folders that passed before the fence, by agent.
B3_CONTROLS = {
    "lead": [
        use
        for f in (LEAD, rules.WP, rules.SCRATCH, rules.SEALED)
        for use in _uses(str(f))
    ],
    "builder": [("Read", f"{LEAD}/CLAUDE.md"), ("Bash", f"cat {WPA}/CLAUDE.md")],
    "reviewer": [("Read", f"{LEAD}/CLAUDE.md"), ("Bash", f"cat {WPA}/CLAUDE.md")],
    "question-author": _uses(f"{rules.SEALED}/question-author"),
    "key-checker": _uses(f"{rules.SEALED}/key-checker"),
}


@pytest.mark.parametrize("who", AGENTS)
def test_the_matching_b3_folders_still_pass(who: str) -> None:
    for tool, text in B3_CONTROLS[who]:
        try:
            _check(tool, text, who)()
        except SystemExit:
            pytest.fail(f"{who}: {text}")


@pytest.mark.parametrize("who", AGENTS)
def test_tmux_may_not_name_the_b2_sessions(
    who: str, capsys: pytest.CaptureFixture[str]
) -> None:
    for command in (
        "tmux send-keys -t b2-lead x Enter",
        "tmux send-keys -t b2-watcher C-c",
        "tmux attach -t=b2-lead",
        "sh -c 'tmux kill-session -t b2-watcher'",
    ):
        assert "tmux" in _reason(_check("Bash", command, who), capsys), command
    assert not _blocked("tmux send-keys -t b3-lead x Enter", LEAD, None)


@pytest.mark.parametrize(
    "command",
    ["uv run python scripts/live/deploy_layers.py x", "uv run pharma-bench run x"],
)
def test_live_runs_are_refused_on_b3_even_with_the_b1_marker(
    command: str,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    marker = tmp_path / "b1-done"
    marker.touch()
    monkeypatch.setattr(rules, "B1_DONE", marker)
    monkeypatch.setattr(rules, "current_branch", lambda _: "b3")
    monkeypatch.setattr(rules, "git_out", lambda *_: "")
    assert "do not run on b3" in _reason(_check("Bash", command, "lead"), capsys)


_BENCH = "uv run python scripts/live/bench.py"
_SCORE_ARGS = "--schemas s --manifest m"
# The live steps open to the lead: the W calibration steps the user opened on
# 2026-12-06, and the dry run steps and the batch manifests of task 4.3. The
# batch runs of step 5.1 have their own tests below, because they need the tag.
LEAD_STEPS = (
    "uv run python scripts/live/ready.py",
    "timeout 900 uv run python scripts/live/reset_aura.py",
    "timeout 3600 uv run python scripts/live/deploy_layers.py --databricks-only",
    "timeout 900 uv run python scripts/live/fresh_genie.py",
    "timeout 5400 uv run python scripts/live/r5.py",
    "timeout 300 uv run python scripts/live/genie_hash.py",
    f"{_BENCH} pharma-bench manifest --plan eval/plans/b3-cal1.yaml",
    f"timeout 5400 {_BENCH} pharma-bench run --plan eval/plans/b3-cal2.yaml",
    f"{_BENCH} pharma-score extract --results-dir eval/results/b3-cal1 {_SCORE_ARGS}"
    " --max-calls 30 --plan eval/plans/b3-cal1.yaml --config-dir eval/config/sonnet",
    f"{_BENCH} pharma-score audit --results-dir eval/results/b3-cal1",
    f"{_BENCH} pharma-score scores --results-dir eval/results/b3-cal2 {_SCORE_ARGS}",
    f"{_BENCH} pharma-bench manifest --plan eval/plans/b3-dry.yaml",
    f"timeout 3600 {_BENCH} pharma-bench run --plan eval/plans/b3-dry.yaml",
    f"{_BENCH} pharma-bench manifest --plan eval/plans/b3.yaml",
    f"{_BENCH} pharma-score extract --results-dir eval/results/b3 {_SCORE_ARGS}"
    " --max-calls 400 --plan eval/plans/b3.yaml --config-dir eval/config/sonnet",
    f"{_BENCH} pharma-score audit --results-dir eval/results/b3",
    f"{_BENCH} pharma-score audit --results-dir eval/results/b3/",
    f"{_BENCH} pharma-score scores --results-dir eval/results/b3-dry {_SCORE_ARGS}"
    " --plan eval/plans/b3-dry.yaml",
    # Arm G's scored block, phase R6: its manifest and score steps.
    f"{_BENCH} pharma-bench manifest --plan eval/plans/b3-g.yaml",
    f"{_BENCH} pharma-score extract --results-dir eval/results/b3-g {_SCORE_ARGS}"
    " --max-calls 40 --plan eval/plans/b3-g.yaml --config-dir eval/config/sonnet",
    f"{_BENCH} pharma-score scores --results-dir eval/results/b3-g {_SCORE_ARGS}"
    " --plan eval/plans/b3-g.yaml",
)
NOT_LEAD_STEPS = (
    "uv run python scripts/live/ready.py x",
    "uv run python scripts/live/reset_aura.py --x",
    # The R4 redeploy runs the Databricks layer only, never the Genie section.
    "uv run python scripts/live/deploy_layers.py",
    "uv run python scripts/live/deploy_layers.py --key-check-only",
    "uv run python scripts/live/deploy_layers.py --databricks-only --key-check-only",
    "uv run python scripts/live/deploy_layers.py --databricks-only --databricks-only",
    # Arm G's fresh space takes no argument, and the old redeploy stays shut.
    "uv run python scripts/live/fresh_genie.py --x",
    "uv run python scripts/live/redeploy_genie.py",
    # R5 takes no argument.
    "uv run python scripts/live/r5.py --x",
    "uv run python scripts/live/r5.py --resume",
    "uv run python scripts/live/genie_hash.py --x",
    f"{_BENCH} pharma-bench run --plan eval/plans/b2.yaml",
    f"{_BENCH} pharma-bench run --plan eval/plans/b3-cal3.yaml",
    f"{_BENCH} pharma-bench run --plan eval/plans/b3x.yaml",
    f"{_BENCH} pharma-bench run --plan eval/plans/b3.yaml.bak",
    # Off the b3-batch tag, the batch runs stay refused.
    f"timeout 36000 {_BENCH} pharma-bench run --plan eval/plans/b3.yaml",
    f"{_BENCH} pharma-bench run --plan eval/plans/b3.yaml",
    f"{_BENCH} pharma-bench run --plan eval/plans/b3-g.yaml",
    f"{_BENCH} pharma-bench run --plan eval/plans/b3.yaml --workers 1",
    f"{_BENCH} pharma-bench run --plan eval/plans/../plans/b3.yaml",
    # Only the batch plans take --workers, and the smoke plan stays shut.
    f"{_BENCH} pharma-bench run --plan eval/plans/b3-dry.yaml --workers 1",
    f"{_BENCH} pharma-bench run --plan eval/plans/b3-cal2.yaml --workers 1",
    f"{_BENCH} pharma-bench manifest --plan eval/plans/b3-g.yaml --workers 1",
    f"{_BENCH} pharma-bench run --plan eval/plans/b3-smoke.yaml",
    # No resume: each resume needs the user's own go and its own opening.
    f"{_BENCH} pharma-bench run --plan eval/plans/b3.yaml --resume s1",
    f"{_BENCH} pharma-bench run --plan eval/plans/b3-dry.yaml --resume d1",
    f"{_BENCH} pharma-bench run --plan eval/plans/b3.yaml --resume s2",
    f"{_BENCH} pharma-bench run --resume s1 --plan eval/plans/b3.yaml",
    f"{_BENCH} pharma-bench run --plan eval/plans/b3.yaml --res s1",
    f"{_BENCH} pharma-bench run --plan eval/plans/b3.yaml --resume s1 --resume s1",
    f"{_BENCH} pharma-bench manifest --plan eval/plans/b3.yaml --resume s1",
    # A score step's plan and results folder name the same batch.
    f"{_BENCH} pharma-score extract --results-dir eval/results/b3 {_SCORE_ARGS}"
    " --plan eval/plans/b3-cal1.yaml",
    f"{_BENCH} pharma-score scores --results-dir eval/results/b3-dry {_SCORE_ARGS}"
    " --plan eval/plans/b3.yaml",
    f"{_BENCH} pharma-score audit --results-dir eval/results/b3/../b2",
    # The shell would expand these into other words than the guard reads.
    f"{_BENCH} pharma-score extract --results-dir eval/results/b3 {_SCORE_ARGS}"
    " --plan eval/plans/b3.yaml --config-dir {eval/config/sonnet,eval/config}",
    f"{_BENCH} pharma-score scores --results-dir eval/results/b3 {_SCORE_ARGS}"
    " --plan {eval/plans/b3.yaml,--config-dir,eval/config}",
    f"{_BENCH} pharma-score audit --results-dir $(echo eval/results/b3)",
    f"{_BENCH} pharma-score audit --results-dir eval/results/$X",
    f"{_BENCH} pharma-score audit --results-dir eval/results/b3*",
    f"{_BENCH} pharma-bench run --plan eval/plans/b3.ya?l",
    f"{_BENCH} pharma-bench run --plan ~/eval/plans/b3.yaml",
    # Extract names its config folder, since the CLI default is the Opus one.
    f"{_BENCH} pharma-score extract --results-dir eval/results/b3 {_SCORE_ARGS}"
    " --max-calls 400 --plan eval/plans/b3.yaml",
    f"{_BENCH} pharma-bench run --plan eval/plans/b3-cal1.yaml --resume",
    f"{_BENCH} pharma-bench run --plan=eval/plans/b3-cal1.yaml",
    f"{_BENCH} pharma-score report --results-dir eval/results/b3-cal1",
    f"{_BENCH} pharma-score scores --results-dir eval/results/b3-pilot {_SCORE_ARGS}",
    f"{_BENCH} pharma-score extract --results-dir eval/results/b3-cal1"
    " --plan eval/plans/b3.yaml",
    f"{_BENCH} pharma-score audit --results-dir eval/results/b3-cal1"
    " --results-dir eval/results/b3",
    "uv run pharma-bench run --plan eval/plans/b3-cal1.yaml",
    "uv run python scripts/live/deploy_layers.py x",
    # argparse takes abbreviations, and the last of a repeated option wins.
    f"{_BENCH} pharma-score extract --results-dir eval/results/b3-cal1 {_SCORE_ARGS}"
    " --plan eval/plans/b3-cal1.yaml --pl eval/plans/b3.yaml",
    f"{_BENCH} pharma-score scores --results-dir eval/results/b3-cal1"
    f" --results eval/results/b3 {_SCORE_ARGS}",
    f"{_BENCH} pharma-score scores --results-dir eval/results/b3-cal1"
    f" --schemas s --schemas t --manifest m",
    f"{_BENCH} pharma-score extract --results-dir eval/results/b3-cal1 {_SCORE_ARGS}"
    " --config-dir eval/config",
    # Only `uv run python` in the lead tree, with no assignment, uv option or
    # other wrapper, and no `..` or doubled slash in the script path.
    "python scripts/live/ready.py",
    "PYTHONPATH=/x uv run python scripts/live/ready.py",
    "uv run --env-file f python scripts/live/ready.py",
    "env -C . uv run python scripts/live/ready.py",
    "echo --resume | xargs uv run python scripts/live/bench.py pharma-bench run"
    " --plan eval/plans/b3-cal1.yaml",
    "uv run python scripts//live/ready.py",
    "uv run python scripts/b2/../live/ready.py",
)
# Live runs the old is_live missed: they are refused for every caller.
LIVE_IN_DISGUISE = (
    "uv run python scripts/b2/../live/bench.py pharma-bench run"
    " --plan eval/plans/b3.yaml",
    "cd /private/tmp && uv run python scripts/live/ready.py",
    "uv run python scripts/b2/../live/deploy_layers.py x",
    "uv run python scripts//live/deploy_layers.py x",
    "cd scripts/live && uv run python deploy_layers.py x",
    "uv run python3.13 scripts/live/deploy_layers.py x",
)


@pytest.fixture
def _b3_branch(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    marker = tmp_path / "b1-done"
    marker.touch()
    monkeypatch.setattr(rules, "B1_DONE", marker)
    monkeypatch.setattr(rules, "current_branch", lambda _: "b3")
    monkeypatch.setattr(rules, "git_out", lambda *_: "")


@pytest.mark.usefixtures("_b3_branch")
@pytest.mark.parametrize("command", LEAD_STEPS)
def test_the_lead_may_run_the_b3_live_steps(
    command: str, capsys: pytest.CaptureFixture[str]
) -> None:
    assert _reason(_check("Bash", command, "lead"), capsys) == ""


@pytest.mark.usefixtures("_b3_branch")
@pytest.mark.parametrize("who", [who for who in AGENTS if who != "lead"])
@pytest.mark.parametrize("command", LEAD_STEPS)
def test_no_subagent_may_run_the_b3_live_steps(
    command: str, who: str, capsys: pytest.CaptureFixture[str]
) -> None:
    assert _reason(_check("Bash", command, who), capsys) != ""


@pytest.mark.usefixtures("_b3_branch")
@pytest.mark.parametrize("command", NOT_LEAD_STEPS)
def test_other_live_steps_stay_refused_for_the_lead(
    command: str, capsys: pytest.CaptureFixture[str]
) -> None:
    assert "do not run on b3" in _reason(_check("Bash", command, "lead"), capsys)


@pytest.mark.usefixtures("_b3_branch")
@pytest.mark.parametrize("who", ["lead", "builder", "reviewer"])
@pytest.mark.parametrize("command", LIVE_IN_DISGUISE)
def test_live_runs_in_disguise_are_refused(
    command: str, who: str, capsys: pytest.CaptureFixture[str]
) -> None:
    assert _reason(_check("Bash", command, who), capsys) != ""


# The batch runs of step 5.1, phase R6. They run only when the lead tree's HEAD
# carries the b3-batch tag and the batch inputs are as committed.
BATCH_RUNS = (
    f"timeout 36000 {_BENCH} pharma-bench run --plan eval/plans/b3.yaml",
    f"{_BENCH} pharma-bench run --plan eval/plans/b3.yaml",
    f"{_BENCH} pharma-bench run --plan eval/plans/b3-g.yaml",
    # The rerun after a load stop, at the user's go.
    f"{_BENCH} pharma-bench run --plan eval/plans/b3.yaml --workers 1",
    f"timeout 36000 {_BENCH} pharma-bench run --plan eval/plans/b3-g.yaml --workers 1",
)
# Refused at the tag too: other worker counts, resumes and other plans.
NOT_BATCH_RUNS = (
    f"{_BENCH} pharma-bench run --plan eval/plans/b3.yaml --workers 3",
    f"{_BENCH} pharma-bench run --plan eval/plans/b3.yaml --workers 2",
    f"{_BENCH} pharma-bench run --plan eval/plans/b3.yaml --workers 1 --workers 3",
    f"{_BENCH} pharma-bench run --plan eval/plans/b3.yaml --workers=1",
    f"{_BENCH} pharma-bench run --plan eval/plans/b3.yaml --workers 01",
    f"{_BENCH} pharma-bench run --plan eval/plans/b3.yaml --resume s1",
    f"{_BENCH} pharma-bench run --plan eval/plans/b3-g.yaml --resume s1",
    f"{_BENCH} pharma-bench run --plan eval/plans/b3.yaml --workers 1 --resume s1",
    f"{_BENCH} pharma-bench run --workers 1 --plan eval/plans/b3.yaml",
    f"{_BENCH} pharma-bench run --plan eval/plans/b3-smoke.yaml",
    f"{_BENCH} pharma-bench run --plan eval/plans/b3-dry.yaml --workers 1",
    f"{_BENCH} pharma-bench run --plan eval/plans/b3-cal1.yaml --workers 1",
    f"{_BENCH} pharma-bench run --plan eval/plans/b3-gx.yaml",
    f"{_BENCH} pharma-bench run --plan eval/plans/b3-g.yaml.bak",
)
BATCH_INPUTS = (
    "contracts",
    "semantic",
    "src",
    "scripts/live",
    "eval/plans",
    "eval/config",
    "pyproject.toml",
    "uv.lock",
)


def _tags(
    monkeypatch: pytest.MonkeyPatch, tags: str, dirty: str = ""
) -> list[tuple[str, ...]]:
    """Stub git: `git tag --points-at HEAD` prints tags, status prints dirty."""
    seen: list[tuple[str, ...]] = []

    def git_out(_: Path, *args: str) -> str:
        seen.append(args)
        return tags if args[:1] == ("tag",) else dirty

    monkeypatch.setattr(rules, "git_out", git_out)
    return seen


@pytest.mark.usefixtures("_b3_branch")
@pytest.mark.parametrize("command", BATCH_RUNS)
def test_the_lead_may_run_the_batch_at_the_tag(
    command: str, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    seen = _tags(monkeypatch, "b3-cal\nb3-batch\n")
    assert _reason(_check("Bash", command, "lead"), capsys) == ""
    assert ("tag", "--points-at", "HEAD") in seen
    assert ("status", "--porcelain", "--", *BATCH_INPUTS) in seen


@pytest.mark.usefixtures("_b3_branch")
@pytest.mark.parametrize("tags", ["", "b3-batch-old\n", "b3-cal\n", "x-b3-batch\n"])
@pytest.mark.parametrize("command", BATCH_RUNS)
def test_the_batch_is_refused_off_the_tag(
    command: str,
    tags: str,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    _tags(monkeypatch, tags)
    assert "do not run on b3" in _reason(_check("Bash", command, "lead"), capsys)


@pytest.mark.usefixtures("_b3_branch")
@pytest.mark.parametrize(
    "dirty",
    [
        " M eval/plans/b3.yaml\n",
        " M eval/plans/b3-g.yaml\n",
        " M eval/config/sonnet/harness.yaml\n",
        " M src/pharma_eval/bench.py\n",
        "?? semantic/x.yaml\n",
        " M uv.lock\n",
    ],
)
@pytest.mark.parametrize("command", BATCH_RUNS)
def test_an_edited_batch_tree_is_refused_at_the_tag(
    command: str,
    dirty: str,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    _tags(monkeypatch, "b3-batch\n", dirty)
    assert "do not run on b3" in _reason(_check("Bash", command, "lead"), capsys)


@pytest.mark.usefixtures("_b3_branch")
@pytest.mark.parametrize("command", NOT_BATCH_RUNS)
def test_other_batch_forms_stay_refused_at_the_tag(
    command: str, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    _tags(monkeypatch, "b3-batch\n")
    assert "do not run on b3" in _reason(_check("Bash", command, "lead"), capsys)


@pytest.mark.usefixtures("_b3_branch")
@pytest.mark.parametrize("who", [who for who in AGENTS if who != "lead"])
@pytest.mark.parametrize("command", BATCH_RUNS)
def test_no_subagent_may_run_the_batch_at_the_tag(
    command: str,
    who: str,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    _tags(monkeypatch, "b3-batch\n")
    assert _reason(_check("Bash", command, who), capsys) != ""


CODEX_RUNS = (
    "scripts/b2/codex-readcheck.sh",
    "bash scripts/b2/codex-run.sh author x",
    "bash -x scripts/b2/codex-run.sh author x",
    "sh --norc scripts/b2/codex-readcheck.sh",
    "bash -c 'scripts/b2/codex-run.sh key x'",
    "sh -c 'cd scripts/b2 && ./codex-readcheck.sh'",
    "env scripts/b2/codex-run.sh key x",
    "env A=1 scripts/b2/codex-readcheck.sh",
    "scripts/b2/codex-run.sh key x > out.txt",
)


@pytest.mark.parametrize("who", AGENTS)
def test_the_codex_scripts_are_refused_for_every_agent(
    who: str, capsys: pytest.CaptureFixture[str]
) -> None:
    for command in CODEX_RUNS:
        reason = _reason(_check("Bash", command, who), capsys)
        assert "Codex scripts are refused" in reason, command


def test_writing_a_codex_script_meets_the_pin_rule_not_the_codex_rule(
    capsys: pytest.CaptureFixture[str],
) -> None:
    reason = _reason(_check("Bash", "echo x > scripts/b2/codex-run.sh", "lead"), capsys)
    assert "pinned setup file" in reason
    assert not _blocked("echo x > scripts/b2/codex-readcheck.sh", LEAD, None)
    assert not _blocked("echo x >| scripts/b2/codex-readcheck.sh", LEAD, None)


@pytest.mark.parametrize("op", [">", ">>"])
def test_a_codex_script_redirected_onto_itself_is_still_a_run(
    op: str, capsys: pytest.CaptureFixture[str]
) -> None:
    script = "scripts/b2/codex-readcheck.sh"
    reason = _reason(_check("Bash", f"{script} {op} {script}", "lead"), capsys)
    assert "Codex scripts are refused" in reason


@pytest.mark.parametrize(
    "command",
    [
        "cat <(scripts/b2/codex-run.sh author x)",
        "diff <(scripts/b2/codex-readcheck.sh) x",
        "echo x >(scripts/b2/codex-readcheck.sh)",
        "> out scripts/b2/codex-run.sh key x",
        ">| out scripts/b2/codex-readcheck.sh",
    ],
)
def test_a_codex_script_in_a_process_substitution_is_a_run(
    command: str, capsys: pytest.CaptureFixture[str]
) -> None:
    reason = _reason(_check("Bash", command, "lead"), capsys)
    assert "Codex scripts are refused" in reason


def test_the_worktree_script_and_live_guard_point_at_b3() -> None:
    worktree = _load_script("scripts/b2/worktree.py")
    live = _load_script("scripts/live/guard.py")
    assert worktree.LEAD_TREE == _BASE / "semantic-pharma-b3"
    assert worktree.WP == _BASE / "semantic-pharma-b3-wp"
    assert worktree.LEAD_BRANCH == "b3"
    assert "b2 branch" not in (worktree.__doc__ or "")
    assert (live.LEAD_NAME, live.BRANCH) == ("semantic-pharma-b3", "b3")


def _parent_searches(cwd: str) -> list[tuple[str, dict[str, object]]]:
    """Recursive reads rooted at BASE or above, as Bash and as file tools."""
    up = os.path.relpath(_BASE, cwd)
    return [
        ("Bash", {"command": f"grep -r x {_BASE}"}),
        ("Bash", {"command": f"find {up}"}),
        ("Bash", {"command": f"rg x {_BASE}/.."}),
        ("Bash", {"command": "ls -R ~/projects"}),
        ("Grep", {"pattern": "x", "path": str(_BASE)}),
        ("Glob", {"pattern": "*", "path": str(_BASE)}),
        ("Glob", {"pattern": f"{_BASE}/**/x"}),
    ]


@pytest.mark.parametrize("who", AGENTS)
def test_searches_from_a_parent_folder_do_not_reach_the_b2_folders(
    who: str, capsys: pytest.CaptureFixture[str]
) -> None:
    cwd, agent = AGENTS[who]
    for tool, tool_input in _parent_searches(cwd):
        if tool == "Bash":
            command = str(tool_input["command"])
            check = partial(rules.check_bash, command, Path(cwd), agent)
        else:
            check = partial(rules.check_paths, tool, tool_input, Path(cwd), agent)
        assert "B2 folders" in _reason(check, capsys), tool_input
    assert rules.deep_glob(_BASE / "**" / "x")
    for cwd in (LEAD, WPA):
        assert not _blocked("grep -r x .", cwd, None)


# (command, who pushes, current branch, blocked)
WHERE = {"lead": (LEAD, None), "builder": (WPA, "builder")}
PUSH_CASES = [
    ("git push origin b3", "lead", "b3", False),
    ("git push -u origin b3", "lead", "b3", False),
    ("git push origin b2", "lead", "b3", True),
    ("git push origin b2", "lead", "b2", True),
    ("git push origin b3", "lead", "b2", True),
    ("git push origin main", "lead", "b3", True),
    ("git push origin wp/x", "lead", "b3", True),
    ("git push origin op/b3-x", "lead", "b3", True),
    ("git push origin op/b3-x", "builder", "op/b3-x", False),
    ("git push -q origin op/b3-x", "builder", "op/b3-x", False),
    ("git push origin op/b3-y", "builder", "op/b3-x", True),
    ("git push origin wp/x", "builder", "wp/x", True),
    ("git push origin op/b2-x", "builder", "op/b2-x", True),
    ("git push origin b3", "builder", "op/b3-x", True),
    ("git push origin b3", "builder", "b3", True),
    ("git push origin b2", "builder", "b2", True),
    ("git push origin main", "builder", "main", True),
]


@pytest.mark.parametrize(("command", "who", "branch", "blocked"), PUSH_CASES)
def test_pushes_reach_only_b3_and_op_b3_branches(
    command: str, who: str, branch: str, blocked: bool, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(rules, "current_branch", lambda _: branch)
    assert _blocked(command, *WHERE[who]) is blocked


def test_notify_writes_to_the_b3_watcher_log_with_a_b3_title(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert _BASE / "semantic-pharma-b3" / "runs-local" / "b3" / "watcher.log" == (
        notify.LOG
    )
    log = tmp_path / "runs-local" / "b3" / "watcher.log"
    calls: list[list[str]] = []
    monkeypatch.setattr(notify, "LOG", log)
    monkeypatch.setattr(notify.subprocess, "run", lambda cmd, **_: calls.append(cmd))
    event = {"notification_type": "permission_prompt", "session_id": "s1"}
    monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps(event | {"message": "m"})))
    notify.main()
    assert log.read_text().endswith(" notification permission_prompt session s1: m\n")
    assert calls[0][-1].endswith('with title "B3 permission_prompt"')


def test_settings_deny_the_b2_folders_and_allow_no_tag_or_codex() -> None:
    text = (_ROOT / ".claude" / "settings.json").read_text()
    assert "b2-start" not in text
    permissions = json.loads(text)["permissions"]
    # The B2 tree and its sealed folder open read-only; the guard holds the
    # allow-list, and these rules keep B2's settings and every secret closed.
    b2 = "Read(~/projects/neo4j-field/semantic-pharma-"
    fence = [f"{b2}b2/.claude/**)", f"{b2}b2-wp/**)", f"{b2}b2-scratch/**)"]
    assert [r for r in permissions["deny"] if "semantic-pharma-b2" in r] == fence
    assert text.count("semantic-pharma-b2") == len(fence)
    for opened in (f"{b2}b2/**)", f"{b2}b2-sealed/**)"):
        assert opened not in permissions["deny"], opened
    secrets = {"Read(**/.env*)", "Read(**/*.env)", "Read(**/*credentials*)"}
    assert secrets <= set(permissions["deny"])
    assert not [r for r in permissions["allow"] if "git tag" in r or "codex-" in r]
    assert all("semantic-pharma-b3-" in d for d in permissions["additionalDirectories"])


STAGE_END_RUN = "gh workflow run b3.yml --ref b3"


def test_settings_allow_exactly_the_stage_end_workflow_run(
    capsys: pytest.CaptureFixture[str],
) -> None:
    allow = json.loads((_ROOT / ".claude" / "settings.json").read_text())
    gh = [r for r in allow["permissions"]["allow"] if r.startswith("Bash(gh ")]
    want = ["Bash(gh run list *)", "Bash(gh run view *)", f"Bash({STAGE_END_RUN})"]
    assert gh == want
    # The guard has no gh rule, so the lead's run passes it.
    assert _reason(_check("Bash", STAGE_END_RUN, "lead"), capsys) == ""


APPROVAL_REL = "docs/b3/approval.md"


@pytest.mark.parametrize("who", AGENTS)
def test_every_agent_is_refused_changes_to_the_b3_approval_record(
    who: str, capsys: pytest.CaptureFixture[str]
) -> None:
    deny = json.loads((_ROOT / ".claude" / "settings.json").read_text())
    rules_ = deny["permissions"]["deny"]
    assert {f"{t}(**/{APPROVAL_REL})" for t in ("Edit", "Write")} <= set(rules_)
    assert "Edit(**/docs/b2/approval.md)" in rules_
    record = f"{AGENTS[who][0]}/{APPROVAL_REL}"
    for command in (f"echo x > {record}", f"cat a >> {record}"):
        reason = _reason(_check("Bash", command, who), capsys)
        assert "pinned setup file" in reason, command
    assert rules.PINNED.search(APPROVAL_REL)
    assert rules.PINNED.search("docs/b2/approval.md")
    assert set(rules.TESTED_DOCS) == {"docs/b2/approval.md", APPROVAL_REL}


def test_the_b3_records_open_with_b3_headings() -> None:
    docs = _ROOT / "docs" / "b3"
    heads = {"board.md": "# B3 board", "audit-log.md": "# B3 audit log"}
    heads["blocked.md"] = "# B3 blocked"
    for name, head in heads.items():
        assert (docs / name).read_text().splitlines()[0] == head, name


def test_the_b3_approval_record_is_approved_and_pins_the_kit() -> None:
    launch = _load_script("scripts/b2/launch.py")
    assert _ROOT / APPROVAL_REL == launch.APPROVAL
    text = launch.APPROVAL.read_text()
    assert launch.APPROVED in text.splitlines()
    assert "**Status:** DRAFT" not in text.splitlines()
    assert launch.hash_failures() == []
    hooks = sorted(f".claude/hooks/{p.name}" for p in _HOOKS.glob("*.py"))
    kit = ["scripts/b2/launch.py", "scripts/b2/watcher.py", "scripts/b2/codex-run.sh"]
    # A classifier change must run in full, and launch catches drift in it.
    kit.append("scripts/b2/ci_mode.py")
    # launch reads its batch config, so the config and its loader are pinned too.
    kit += ["eval/config/batches/b3.yaml", "scripts/b2/batch_config.py"]
    # CI is both workflows: b2.yml must keep skipping op/b3-** branches.
    ci = [".github/workflows/b2.yml", ".github/workflows/b3.yml"]
    # The plan is not pinned: the user unpinned it on 2026-11-30.
    want = {*hooks, ".claude/settings.json", *kit, *ci}
    assert {path for _, path in launch.HASH_LINE.findall(text)} == want
    assert "CI is `.github/workflows/b2.yml` and `.github/workflows/b3.yml`." in text
    headings = [ln for ln in text.splitlines() if ln.startswith("## ")]
    assert headings == ["## Pinned files", "## User words", "## seq"]
    seq = (
        "## seq\n\nseq is the independent reviewer. Its brief gives it a read-only"
        " scope over the b3 tree, the allow-listed B2 data paths and the Phase 3"
        " and 4 files. seq keeps its own session settings, set by the user. It"
        " edits nothing in b3.\n"
    )
    assert text.endswith(seq)
    for words in (
        "have toq do one more review and then the plan is approved. also approved"
        " the b3 guard and settings diff",
        "Approval pin (olliz HIGH 2): pin both records.",
        '"Same modes on b3"',
        '"i want to make the whole process lighter what if we just do it on stage'
        ' end ?"',
        'On the stage-end run allow rule: "Add that one rule"',
        "relayed by daz, recorded on main ddda3916",
        "I want to change the plan for b3. drop making any of the langraph changes"
        " and focus only on benchmark improvements suggested above. allow b3"
        " session to access b2 data. approved to have b3 access b2. we can have an"
        " independent agent seq help and clear their history.",
        '"Open now, read-only"',
        "\"let's just do the four parts. can we be sure the work trees are checked"
        ' into git so they are not lost"',
        '"Approve rev 5"',
        "B approved by the user directly in toq's session, 2026-11-29 ~09:05Z:"
        " 'toq: B approved'",
        "pins only the guard, the settings, CI and the launcher.",
        "The plan, docs/plans/b3-plan.md, is not pinned.",
        "'change to stop pinning is approved.'",
        "'yes move 4.2 and 4.3 forward'",
    ):
        assert words in " ".join(text.split()), words
    assert '2  The "### daz" question in section 8  - yes' in text
    plan = text.split("Plan dialogs with olliz, relayed from olliz's dialog record")
    assert len(plan) == 2
    for label in (
        '"Approve rev 4" (rev 4, 1d0abac4)',
        '"Yes, light run"',
        '"Message first, send-keys fallback"',
        '"Approve after diff"',
        '"After toq\'s review"',
        '"daz pushes"',
    ):
        assert f"- {label}\n" in plan[1], label


def test_every_start_pointer_names_the_b3_plan() -> None:
    launch = _load_script("scripts/b2/launch.py")
    fast = _load_script("scripts/b2/fast_checks.py")
    plan = "docs/plans/b3-plan.md"
    kickoff = f"You are the B3 lead. Read CLAUDE.md and {plan}, then start Phase 2."
    assert kickoff == launch.KICKOFF
    claude = (_ROOT / "CLAUDE.md").read_text().splitlines()[2]
    assert claude.endswith(
        f" The plan is `{plan}`. The operator approved it once, with the setup"
        " files pinned in `docs/b3/approval.md`."
    )
    keep = f"- **Keep the plan current:** Only the lead edits the plan, `{plan}`."
    for agent in ("builder", "reviewer"):
        text = (_ROOT / f".claude/agents/{agent}.md").read_text()
        assert f"\n{keep} " in text, agent
    assert plan in fast.NEVER_FENCED
    files = [_ROOT / "CLAUDE.md"]
    for folder in (".claude", "scripts/b2"):
        files += [p for p in (_ROOT / folder).rglob("*") if p.is_file()]
    files = [p for p in files if "__pycache__" not in p.parts]
    assert len(files) > 20
    # B2's plan copy stays fenced off every builder; that entry is the one mention.
    b2_plan = '    "docs/plans/fix-benchmarking-plan.md",\n'
    for path in files:
        text = path.read_text(errors="replace")
        if path == _ROOT / "scripts/b2/fast_checks.py":
            assert text.count(b2_plan) == 1
            text = text.replace(b2_plan, "")
        for name in ("fix-benchmarking-plan.md", "fix-benchmarking.md"):
            assert name not in text, (path, name)


@pytest.mark.parametrize(
    "rel",
    [
        "CLAUDE.md",
        ".claude/personas/lead.md",
        ".claude/hooks/notify.py",
        ".claude/agents/builder.md",
        ".claude/agents/reviewer.md",
    ],
)
def test_the_lead_files_name_the_b3_records(rel: str) -> None:
    text = (_ROOT / rel).read_text()
    records = r"docs/b2/(?:board|audit-log|blocked|approval|briefs|stages)"
    assert re.findall(records, text) == []


# The user's limit of 2026-11-29 ~16:30Z, raised from three builders to speed B3 up.
LIGHT_LOAD = (
    "- **Builders at once:** At most five builders and two reviewer subagents at"
    " once, as the load limit in `docs/plans/b3-plan.md` says."
)


def _stage_bullets() -> dict[str, str]:
    """The Stages bullets of lead.md by name, in order, each on one line."""
    text = (_ROOT / ".claude/personas/lead.md").read_text()
    stages = text.split("## Stages", 1)[1].split("## Lead autonomy", 1)[0]
    bullets = [" ".join(b.split()) for b in stages.split("\n- **")[1:]]
    return {b.split(":**", 1)[0]: b for b in bullets}


def test_the_lead_runs_the_full_suite_only_at_stage_end() -> None:
    lines = (_ROOT / ".claude/personas/lead.md").read_text().splitlines()
    lead = " ".join(" ".join(lines).split())
    assert "backstop" not in lead
    bullets = _stage_bullets()
    assert next(iter(bullets)) == "Stage-end full run"
    full_run = (
        "Before each stage end, start one full run with `gh workflow run b3.yml"
        " --ref b3`, wait on it with `uv run python scripts/b2/ci_wait.py b3"
        " <b3 tip SHA> --dispatch < /dev/null` in the background, and fix any red"
        " before you write the stage end."
    )
    bullet = bullets["Stage-end full run"]
    assert full_run in bullet
    assert lead.count("gh workflow run") == 1
    red = (
        "A red stage-end run blocks only the stage end. Merges go on with their"
        " light or docs results. Brief a fix branch, merge it, then start a new"
        " run on the new tip."
    )
    assert red in bullet
    new_tip = (
        "Start a new run only on a new tip. A rerun of the same SHA is never"
        " needed, because every fix is a new commit."
    )
    assert new_tip in bullet
    merge = next(ln for ln in lines if ln.startswith("7. **Merge:**"))
    pointer = (
        "such as the pins in `docs/b3/approval.md`. A merge gets no full run of"
        " its own; see Stage-end full run under Stages. Otherwise send the builder"
    )
    assert pointer in merge
    assert "On a red push run on `b3`" in merge
    assert "On a red run" not in lead
    # The checkpoint and the stop both end a stage, so both wait for green.
    green = "the stage-end full run under Stages. When it is green, write"
    for name in ("Checkpoint", "Stop only to wait"):
        assert green in bullets[name], name
    assert "in step 7" not in " ".join(bullets.values()).replace("as in step 7", "")


def test_the_b3_persona_drops_the_b2_benchmark_duties() -> None:
    lead = (_ROOT / ".claude/personas/lead.md").read_text()
    for duty in (
        "Codex run",
        "Codex budget",
        "Codex exit codes",
        "Cross-keying",
        "Trap rerun",
        "C-5 import",
        "Live script bodies",
        "retry a failed live step",
        "in the pilot",
        "a failed P0",
        "spend against each cap",
        "arm runs",
        "A stage changes no cap",
        "fix-benchmarking-plan.md",
        "section 6 list",
        "docs/b2/inputs/",
        "while B1 runs",
        "after B1 ends",
        "B1 is done",
        "wait_b1.py",
        "start the live track",
        "question-author",
        "key-checker",
        "track L",
        "track Q",
        "track R",
        "regenerate_data.py",
        "L5",
    ):
        assert duty not in lead, duty
    data = "- **Data:** Builders never write under `data/`. Each new worktree's"
    assert f"\n{data} `data/manifest.json` links to this tree's.\n" in lead
    assert "with a name such as O2, and commit it on `b3`" in lead
    pointer = "B2 benchmark duty, not part of B3. See `docs/plans/b3-plan.md`."
    assert lead.count(pointer) == 3
    assert f"\n- **On B1:** {pointer}\n" in lead
    pool = (
        "\n- **Question authoring and keying:** Follow the frozen question pool"
        " rules in Phase 4 of `docs/plans/b3-plan.md`. Pool authors are subagents"
        " that never read B2's sealed folder, answer keys or question files. The"
        " pool lives in `semantic-pharma-b3-sealed`, and only its hash, question"
        " count and skill mix go on `b3`. The layer builders never see it.\n"
    )
    assert pool in lead
    assert f"\n{LIGHT_LOAD}\n" in lead
    builder = (_ROOT / ".claude/agents/builder.md").read_text()
    assert "docs/b2/inputs/" not in builder
    assert builder.count("`docs/b3/inputs/") == 2
    for kept in (
        "- **Takes work from:** the plan, `docs/plans/b3-plan.md`, and",
        "The plan, `docs/plans/b3-plan.md`, is the whole scope.",
        "Write it to `docs/b3/inputs/<name>/` in this tree",
        "- **Agent types:** Start only the two project agent types: `builder`"
        " and `reviewer`.",
        "Do not start a branch that would touch a path another open branch owns.\n",
        "- **Docker:** One container at a time, only when `docker ps` shows none.\n",
        "- **Data:** Builders never write under `data/`.",
        "It stops only for: spend over a cap;",
        "Codex login renewal; and editing pinned files.",
    ):
        assert kept in lead, kept
    for kept in (
        "## Your records",
        "1. **Brief:**",
        "5. **Review:**",
        "7. **Merge:**",
        "`git merge --no-ff <sha>` on `b3`, with the checked SHA",
        "**Stop only to wait:**",
        "Stop a track and write one `blocked.md` entry",
    ):
        assert kept in lead, kept


def test_the_agent_files_name_b3_and_run_no_codex_script() -> None:
    claude = (_ROOT / "CLAUDE.md").read_text()
    assert "codex-run.sh" not in claude
    assert "codex-readcheck.sh" not in claude
    assert "a `op/b3-" not in claude
    assert "Codex works in the sealed" not in claude
    lead = (_ROOT / ".claude/personas/lead.md").read_text()
    assert "B2 lead" not in lead
    assert "codex-run.sh" not in lead
    assert "codex-readcheck.sh" not in lead
    assert "Builds one B3 change" in (_ROOT / ".claude/agents/builder.md").read_text()
    for rel in ("CLAUDE.md", ".claude/personas/lead.md", ".claude/agents/reviewer.md"):
        text = (_ROOT / rel).read_text().replace(LIGHT_LOAD, "")
        assert not re.search(
            r"\bB2 (lead|worktree|work|runs|branch)\b|(in|for) B2\.?$", text, re.M
        )


@pytest.mark.parametrize(
    "rel",
    [
        "CLAUDE.md",
        ".claude/personas/lead.md",
        ".claude/agents/builder.md",
        ".claude/agents/reviewer.md",
        ".claude/agents/key-checker.md",
        ".claude/agents/question-author.md",
        ".claude/hooks/make_worktree.py",
        ".claude/hooks/notify.py",
    ],
)
def test_agent_files_name_no_b2_tree_or_state(rel: str) -> None:
    text = (_ROOT / rel).read_text()
    assert "semantic-pharma-b2" not in text
    assert "runs-local/b2" not in text
    assert "`b2`" not in text
    assert "origin/b2" not in text
    assert not re.search(r"(?<![-\w])wp/", text)


@pytest.mark.usefixtures("_b3_branch")
@pytest.mark.parametrize("who", sorted(rules.AUTHORS))
def test_the_sealed_authors_may_not_run_the_scored_batch(
    who: str, capsys: pytest.CaptureFixture[str]
) -> None:
    command = f"{_BENCH} pharma-bench run --plan eval/plans/b3.yaml"
    for cwd in (LEAD, AGENTS[who][0]):
        check = partial(rules.check_bash, command, Path(cwd), who)
        assert _reason(check, capsys) != "", (who, cwd)


@pytest.mark.usefixtures("_b3_branch")
def test_a_live_step_needs_committed_plans_and_config(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    command = f"{_BENCH} pharma-bench run --plan eval/plans/b3-dry.yaml"
    seen: list[tuple[str, ...]] = []

    def dirty(_: Path, *args: str) -> str:
        seen.append(args)
        return " M eval/plans/b3.yaml\n"

    monkeypatch.setattr(rules, "git_out", dirty)
    assert "do not run on b3" in _reason(_check("Bash", command, "lead"), capsys)
    assert ("status", "--porcelain", "--", "eval/plans", "eval/config") in seen


@pytest.mark.usefixtures("_b3_branch")
def test_the_aura_rebuild_needs_the_committed_layer(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    command = "uv run python scripts/live/reset_aura.py"
    seen: list[tuple[str, ...]] = []

    def dirty(_: Path, *args: str) -> str:
        seen.append(args)
        return " M semantic/neo4j/x.cypher\n"

    monkeypatch.setattr(rules, "git_out", dirty)
    assert "do not run on b3" in _reason(_check("Bash", command, "lead"), capsys)
    inputs = ("contracts", "semantic", "src", "scripts/live")
    assert ("status", "--porcelain", "--", *inputs) in seen


@pytest.mark.usefixtures("_b3_branch")
@pytest.mark.parametrize(
    "command",
    [
        "uv run python scripts/live/deploy_layers.py --databricks-only",
        "uv run python scripts/live/fresh_genie.py",
    ],
)
def test_the_databricks_redeploy_needs_the_committed_layer(
    command: str, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    seen: list[tuple[str, ...]] = []

    def dirty(_: Path, *args: str) -> str:
        seen.append(args)
        return " M semantic/databricks/x.sql\n"

    monkeypatch.setattr(rules, "git_out", dirty)
    assert "do not run on b3" in _reason(_check("Bash", command, "lead"), capsys)
    inputs = ("contracts", "semantic", "src", "scripts/live")
    assert ("status", "--porcelain", "--", *inputs) in seen


@pytest.mark.usefixtures("_b3_branch")
def test_r5_needs_the_committed_layer_plans_and_harness(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    command = "uv run python scripts/live/r5.py"
    seen: list[tuple[str, ...]] = []

    def dirty(_: Path, *args: str) -> str:
        seen.append(args)
        return " M eval/plans/b3-smoke.yaml\n"

    monkeypatch.setattr(rules, "git_out", dirty)
    assert "do not run on b3" in _reason(_check("Bash", command, "lead"), capsys)
    inputs = (
        "contracts",
        "semantic",
        "src",
        "scripts/live",
        "eval/plans",
        "eval/config",
        "scripts/b2/r5_calls.py",
        "pyproject.toml",
        "uv.lock",
    )
    assert ("status", "--porcelain", "--", *inputs) in seen


@pytest.mark.usefixtures("_b3_branch")
def test_the_genie_hash_check_needs_the_committed_batch_inputs(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    command = "uv run python scripts/live/genie_hash.py"
    seen: list[tuple[str, ...]] = []

    def dirty(_: Path, *args: str) -> str:
        seen.append(args)
        return " M src/x.py\n"

    monkeypatch.setattr(rules, "git_out", dirty)
    assert "do not run on b3" in _reason(_check("Bash", command, "lead"), capsys)
    assert ("status", "--porcelain", "--", *BATCH_INPUTS) in seen
    assert not any(args[:1] == ("tag",) for args in seen)


@pytest.mark.parametrize("who", [who for who in AGENTS if who != "lead"])
def test_only_the_lead_names_the_live_step_wrapper(
    who: str, capsys: pytest.CaptureFixture[str]
) -> None:
    step = f"uv run python scripts/live/bench.py pharma-bench run --plan {_B3_PLAN}"
    for command in (
        f"{rules.SCRATCH}/cal-step.sh run '{step}'",
        f"bash ../semantic-pharma-b3-scratch/cal-step.sh run '{step}'",
    ):
        reason = _reason(_check("Bash", command, who), capsys)
        assert "only the lead runs cal-step.sh" in reason, command


_B3_PLAN = "eval/plans/b3.yaml"


@pytest.mark.parametrize(
    ("command", "blocked"),
    [
        (f"git add {_B3_PLAN}; git commit -q -m x", True),
        (f"git add {_B3_PLAN} && git commit -m x", True),
        ("git commit -m x", True),
        (f"git commit -m x -- {_B3_PLAN}", True),
        ("git add docs/b3/steps.md; git commit -m x -- docs/b3/steps.md", False),
        ("git commit -q -m x docs/b3/steps.md", False),
        ("git commit --quiet --message x -- docs/b3/steps.md", False),
        # -i and --include also commit what is staged, so only -m, -q and --
        # are open to the lead.
        (f"git add {_B3_PLAN} && git commit -i -m x -- docs/b3/steps.md", True),
        ("git commit --include -m x -- docs/b3/steps.md", True),
        ("git commit --incl -m x -- docs/b3/steps.md", True),
        ("git commit -qi -m x -- docs/b3/steps.md", True),
        ("git commit -iqm x -- docs/b3/steps.md", True),
        ("git commit --amend -m x -- docs/b3/steps.md", True),
        ("git commit -m=x -- docs/b3/steps.md", True),
    ],
)
def test_a_lead_commit_names_its_paths(
    command: str, blocked: bool, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(rules, "current_branch", lambda _: "b3")
    monkeypatch.setattr(rules, "git_out", lambda *_: "")
    assert _blocked(command, LEAD, None) is blocked
