"""The B2 guard rules. guard_bash.py loads this module and fails closed.

The deny rules in .claude/settings.json are the hard block. They match only the
command text as written, so these rules also catch the same commands inside
`sh -c`, after `cd`, behind `git -C` or behind a wrapper such as `timeout`.
They also hold the rules a pattern cannot express:

- Git: no broad staging, no branch switch, stash or hard reset in the lead's
  worktree, and only two pushes. The lead pushes `b3` from its worktree, and a
  builder pushes its own `op/b3-<name>` branch from its own worktree. A lead
  commit on `b3` may hold only `docs/` and `eval/questions/` files. After the
  B2.a marker exists, no commit may change anything outside `docs/`.
- Main checkout: B1 runs there. When the working folder or `git -C` resolves
  there, only git reads run. `git worktree add` may not put a worktree there.
- Never list: no command that names warehouse 1ad956697a680c71, pauses Aura,
  deletes a cloud resource, names a secret file, or names the Databricks,
  Codex or ucode home folders or the main checkout's runs-local/. Each path
  word is also resolved against the working folder, with each `cd` in the
  command chain tracked, so a relative path into runs-local/ or a .env* file is
  blocked too. So is a recursive search, such as `grep -r` or `find`, whose
  root holds runs-local/.
- Pinned files: no Bash write to a pinned setup file through `sed -i`, a sed
  `w` command, `sort -o`, `find -fprint`, `tee`, a redirect, `git --output`,
  `git rm`, `git mv`, `git restore`, `git checkout -- <path>`, `ruff --fix` or
  `ruff format` without `--check`.
- Globs: a path word with a glob is expanded before the runs-local, secret and
  sealed checks, with `**` as `*` and at most 500 matches. A home folder word
  with a glob, such as `~/.d*`, is blocked, and so is a `**` glob over a
  hidden folder and any path under ~/.databricks, ~/.codex or ~/.ucode.
- uv: no uv command runs in the main checkout, either from a working folder
  there or through `--project`, `--directory` or `--cwd`.
- Merges: after the B2.a marker exists, `git merge <rev>` runs only when
  `git diff --name-only HEAD...<rev>` lists docs/ files alone.
- Environment: no command prints the environment, such as a bare `env`,
  `printenv`, `export -p`, a bare `set`, `declare -p`, jq with `env` or
  `$ENV`, or ps with `-E` or `e`. ~/.claude/ucode-settings.json holds secret
  env values, so no command or file tool names it, as a literal or a glob.
- Git failures: a rule that needs git output blocks when git fails or takes
  over 5 seconds.
- The reviewer is read-only: only git reads, and no `uv sync`, `uv lock`,
  `mkdir`, `ruff --fix` or `ruff format` without `--check`. The one git write
  it runs is `git switch --detach <sha>`, which moves its own worktree to the
  commit under review. It runs `git branch` only to list: with listing flags
  such as `-a`, `-r`, `-v` and `--show-current`, alone or grouped as `-av`,
  the rev filters `--contains`, `--no-contains`, `--merged`, `--no-merged` and
  `--points-at`, and names only as `--list` patterns, so it makes, moves and
  deletes no branch. It writes no file through git `--output`.
- git -C: the `git -C * log *` allow rules match any words between -C and the
  read, such as `-c core.pager=<cmd>` or `reset --hard`. So for every caller,
  git with -C runs only a read, a branch listing or `git worktree list`, with
  no option but -C before the subcommand and no `--ext-diff` or `--textconv`.
- git grep: no caller runs `git grep -O` or `--open-files-in-pager`, which run
  a command on the matched files.
- git env: no command sets a GIT_*, PAGER, EDITOR or VISUAL variable, such
  as `GIT_PAGER=<cmd>`, apart from GIT_EDITOR=true, GIT_PAGER=cat and
  PAGER=cat. This holds for a word before any command, not only git, since
  scripts and tests run git. It holds for a segment that only assigns, and
  for export, declare, typeset, readonly and local, since the launch exports
  some of these names and a plain assignment changes what git sees. No
  command unsets one of them, and env neither clears the environment nor
  unsets a variable.
- git branch: a group of short flags such as `-fd` counts letter by letter, so
  it meets the same force, move and delete rules as `-f -d`. A value given as
  its own word, as in `--sort -committerdate`, counts as flags too, so write
  `--sort=-committerdate`.
- Own worktree: a builder or reviewer call runs only when its working folder
  sits in WP/agent-<agent_id>, the worktree the WorktreeCreate hook made for
  that subagent. A call from the lead's worktree, another subagent's worktree
  or the author view is blocked. What it writes or moves to stays there too:
  Edit, Write and NotebookEdit paths, cd and pushd targets, `git -C` folders,
  redirects other than /dev/null, tee, sed, sort and find outputs, git
  `--output` and `format-patch -o` files, mkdir folders, ruff fix and format
  targets and uv folder options. `git --git-dir`
  and `--work-tree` are blocked, and so are every git worktree command but
  `list` and every branch delete or rename, because the hook makes the
  worktree and the lead removes it and the branch. Reads stay open, so a
  reviewer reads the builder's fast check file.
- rm: only a builder runs rm, and only to remove its own untracked files, such
  as a probe test. Each word after `rm` is a plain path with no flag, glob,
  `$`, `~` or brace. Each names a regular file, not a folder or a symlink,
  inside the builder's own worktree, with each part in its case on disk, so
  `SRC/x.py` cannot reach `src/x.py` on the macOS disk. `git ls-files --others
  --exclude-standard` lists it, so it is neither tracked, staged nor ignored,
  and no index entry matches it in any case.
  rm under xargs is blocked, because its files come from stdin.
- find: no caller runs find with -delete, -exec, -execdir, -ok or -okdir.
  The settings deny these too, but a deny rule that ends in ` *` may need a
  word after the action.
- File tools: a Grep or Glob root that holds runs-local/ is blocked, like a
  recursive Bash search.
- Codex does not run on b3. A command whose command word is `ug` or `codex`,
  after env assignments and wrappers such as `timeout`, is blocked, and so is
  a run of codex-run.sh or codex-readcheck.sh, by name, for every caller.
- Python runs only the fixed scripts under scripts/b2/ and scripts/live/ of
  the lead's worktree, a builder worktree or the author view. No `python -c`,
  `-m`, stdin or other files, because dontAsk lets some of those through.
- Live scripts and `pharma-bench run` never run on b3, whatever markers exist,
  except the steps open to the lead (lead_live_step): the W calibration steps
  the user opened on 2026-12-06, ready.py and bench.py over the plans b3-cal1
  and b3-cal2, and from task 4.3 the dry run plan b3-dry and the batch plan b3.
  Phase R4 adds the layer deploys, each with its own patch. Phase R6 adds the
  batch runs over b3 and b3-g, only at the b3-batch tag.
- The B2 fence: no caller, the lead included, may name or use the B2 tree or
  its -wp, -scratch and -sealed folders, by text, by path or with symlinks
  followed. Folder names compare whole, so semantic-pharma-b3 passes. A tmux
  command that names the b2-lead or b2-watcher session is blocked. The one
  opening is read-only: Read, Grep and Glob, for every caller but the two
  authors, may use a path that sits, with symlinks followed, under B2_READS in
  the B2 tree or in the B2 sealed folder, unless it names a .env, *.env,
  .claude/settings*.json or credentials file.
- The sealed question folder: the lead may use all of it. The question author
  and the key checker may use only their own subfolder. Every other subagent
  is blocked. The two authors also run no git.
- The two authors are confined: every path word in their commands, resolved
  against the working folder, must sit under the author view, their own sealed
  subfolder or the author venv, the same allow list the file tools use. A
  listing or recursive search with no path, such as `ls` or `grep -r x`, names
  the working folder. A command that will not parse is blocked.
- Agent identity: a call with no agent_id and no agent_type is the lead's. A
  call that has either must carry one of the four project agent types, or it
  is blocked. That blocks built-ins such as general-purpose and Explore. The
  session id is never used, because a subagent carries its parent's.

These rules stop honest mistakes. They read command text, so a command hidden
in a variable or an alias can get past them. They guard against accidents, not
intent. The live boundary is that no credentials are in reach of a session.

block() exits 2, and stderr is the reason Claude sees. Returning means no
decision, so the normal permission rules apply. Standard library only and
Python 3.9 safe, because /usr/bin/python3 runs it on every tool call.
"""

from __future__ import annotations

import fnmatch
import itertools
import json
import os
import re
import shlex
import subprocess
import sys
from pathlib import Path
from typing import NoReturn

BASE = Path.home() / "projects" / "neo4j-field"
MAIN_TREE = BASE / "semantic-pharma"
LEAD_TREE = BASE / "semantic-pharma-b3"
WP = BASE / "semantic-pharma-b3-wp"
SCRATCH = BASE / "semantic-pharma-b3-scratch"
SEALED_NAME = "semantic-pharma-b3-sealed"
SEALED = BASE / SEALED_NAME
B2_ROOTS = tuple(
    BASE / f"semantic-pharma-b2{n}" for n in ("", "-wp", "-scratch", "-sealed")
)
B2_REF = re.compile(
    r"(?<![\w.-])semantic-pharma-b2(-wp|-scratch|-sealed)?(?![\w.-])", re.I
)
B2_SESSION = re.compile(r"b2-(lead|watcher)(?![\w-])", re.I)
B2_WALK_CAP = 20000
B2_READS = (
    *("eval/results/b2", "eval/results/p0", "runs-local/b2", "eval/questions"),
    *("eval/golden", "docs/b2"),
)
B2_READ_TOOLS = {"Read", "Grep", "Glob"}
B2_SECRET = re.compile(
    r"(^|/)(\.env[^/]*|[^/]*\.env|[^/]*credentials[^/]*)(/|$)"
    r"|/\.claude/settings[^/]*\.json$",
    re.I,
)
TMUX_WORD = re.compile(r"(?<![\w.-])tmux(?![\w.-])", re.I)
CODEX_SCRIPTS = {"codex-run.sh", "codex-readcheck.sh"}
AUTHOR_VIEW = WP / "author-view"
AUTHOR_VENV = WP / "author-venv"
RUNS_LOCAL = MAIN_TREE / "runs-local"
B1_DONE = SCRATCH / "b1-done"
B2A_STARTED = SCRATCH / "b2a-started"
HOME = Path.home()
HOME_SECRET_DIRS = tuple(HOME / f".{n}" for n in ("databricks", "codex", "ucode"))
GIT_TIMEOUT = 5
GLOB_CAP = 500
UCODE_SETTINGS = HOME / ".claude" / "ucode-settings.json"
ENV_LISTERS = {"export", "declare", "typeset"}
JQ_ENV = re.compile(r"\$ENV|(?<![\w.$])env(?!\w)")
PS_OPTS_WITH_VALUE = {"-o", "-O", "-p", "-t", "-U", "-u", "-G", "-g", "-M", "-N"}

LEAD_BRANCH = "b3"
BUILDER_PREFIX = "op/b3-"
PUSH_REMOTE = "origin"
PUSH_FLAGS = {"-q", "--quiet", "-n", "--dry-run", "-u", "--set-upstream"}
LEAD_COMMIT_DIRS = ("docs", "eval/questions")
LATE_COMMIT_DIRS = ("docs",)
AUTHORS = {"question-author", "key-checker"}
ISOLATED = {"builder", "reviewer"}
# The calibration authors run too, by the user's BLK-6 go of 2026-11-30.
AGENT_TYPES = ISOLATED | AUTHORS
AGENT_ID = re.compile(r"[A-Za-z0-9]{1,64}")
SHA_ARG = re.compile(r"[0-9a-fA-F]{7,40}")
WRITE_TOOLS = {"Edit", "MultiEdit", "Write", "NotebookEdit"}
GIT_TREE_OPTS = ("--git-dir", "--work-tree")
BRANCH_DROP_FLAGS = {"-d", "-D", "--delete", "-m", "-M", "--move"}
BRANCH_LIST_FLAGS = {"-a", "--all", "-r", "--remotes", "-v", "-vv", "--verbose"}
BRANCH_LIST_FLAGS |= {"--show-current", "-l", "--list"}
BRANCH_REV_FLAGS = {"--contains", "--no-contains", "--merged", "--no-merged"}
BRANCH_REV_FLAGS |= {"--points-at"}
FIND_ACTIONS = {"-delete", "-exec", "-execdir", "-ok", "-okdir"}
RM_OPERAND = re.compile(r"[\w./@+,=-]+")
NO_FILE = Path("/dev/null")
# Commands that read the working folder when no path is named.
LISTERS = {"ls", "find", "tree", "du", "rg", "grep", "egrep", "fgrep"}
GREPS = {"grep", "egrep", "fgrep", "rg"}
GREP_OPTS_WITH_VALUE = {"-A", "-B", "-C", "-m", "-d", "-D", "-g", "--glob", "-t"}
GREP_PATTERN_OPTS = {"-e", "--regexp"}
GREP_FILE_OPTS = {"-f", "--file"}
GLOB_CHARS = set("*?[")
NEVER_TEXT = (
    "1ad956697a680c71",
    "PHARMA_SECRETS_DIR",
    ".config/semantic-pharma",
    "semantic-pharma/runs-local",
    "ucode-settings",
)
HOME_DIRS = re.compile(r"/\.(databricks|codex|ucode)(?![\w-])", re.I)
SECRET_NAME = re.compile(r"(^|/)(\.env[\w.-]*|\.databrickscfg)$", re.I)
PINNED = re.compile(
    r"(^|/)(\.claude/|\.github/|CLAUDE\.md$|docs/b[23]/approval\.md$"
    r"|scripts/live/guard\.py$|scripts/b2/codex-run\.sh$)",
    re.I,
)
CODEX_WORDS = {"ug", "codex"}
CLOUD_TOOLS = {"az", "databricks", "fab", "aura", "aura-cli", "neo4j-admin"}
CLOUD_DELETE_WORDS = {"delete", "destroy", "purge", "pause", "remove", "rm"}
LIVE_DIR = "scripts/live/"
# The batches the lead may run live on b3: W calibration rounds 1 and 2, the
# dry run, the scored batch and arm G's scored block. A plan and its results
# folder share the name.
LEAD_PLAN = re.compile(r"eval/plans/(b3-cal[12]|b3-dry|b3-g|b3)\.yaml")
LEAD_RESULTS = re.compile(r"eval/results/(b3-cal[12]|b3-dry|b3-g|b3)/?")
# The scored batch plans of step 5.1, which run only when the lead tree's HEAD
# carries BATCH_TAG and BATCH_INPUTS are as committed.
BATCH_PLANS = ("eval/plans/b3.yaml", "eval/plans/b3-g.yaml")
BATCH_TAG = "b3-batch"
# A rerun after a load stop, at the user's go, names one worker.
BATCH_RERUN = ["--workers", "1"]
# Every live step argument is plain text, so the shell cannot expand it into
# other options: no braces, `$`, globs, quotes, `~` or `=`.
LIVE_ARG = re.compile(r"[\w./-]+")
# A live step reads its plan and harness as committed.
LIVE_INPUTS = ("eval/plans", "eval/config")
# The inputs of a B3 phase R4 layer deploy, which must be as committed: the
# data pin in contracts, the layer sources, the code and the live scripts.
# data/ is git-ignored, so each script checks it against that pin.
LAYER_INPUTS = ("contracts", "semantic", "src", "scripts/live")
# The inputs of phase R5's one command, which must be as committed.
R5_INPUTS = (
    *LAYER_INPUTS,
    *LIVE_INPUTS,
    "scripts/b2/r5_calls.py",
    "pyproject.toml",
    "uv.lock",
)
# The inputs of a step 5.1 batch run, which must be as committed: the layer,
# the code, the plans, the harness and the project files uv run syncs from.
BATCH_INPUTS = (*LAYER_INPUTS, *LIVE_INPUTS, "pyproject.toml", "uv.lock")
# The layer steps open to the lead: each script, its only argument list and
# the inputs that must be as committed.
LAYER_STEPS: dict[str, tuple[tuple[str, ...], tuple[str, ...]]] = {
    "scripts/live/reset_aura.py": ((), LAYER_INPUTS),
    "scripts/live/deploy_layers.py": (("--databricks-only",), LAYER_INPUTS),
    "scripts/live/fresh_genie.py": ((), LAYER_INPUTS),
    # Phase R5's one command, with no arguments. Its dev pass reads the smoke
    # plan and the harness, it imports the R5 calls writer, and uv run syncs
    # from the project files first, so those must be as committed too.
    "scripts/live/r5.py": ((), R5_INPUTS),
    # Phase R6's read of G's live space hash, before G's block and at the batch
    # close, with no arguments. It writes nothing and calls no model.
    "scripts/live/genie_hash.py": ((), BATCH_INPUTS),
}
# The wrapper that runs a live step after asking this guard; the lead's only.
CAL_STEP = re.compile(r"(?<![\w.-])cal-step\.sh(?![\w.-])")
FIXED_PYTHON = (("scripts", "b2"), ("scripts", "live"))
GIT_OPTS_WITH_VALUE = {"-C", "-c", "--git-dir", "--work-tree"}
UV_DIR_OPTS = {"--project", "--directory", "--cwd"}
UV_OPTS_WITH_VALUE = UV_DIR_OPTS | {
    "--with",
    "--with-requirements",
    "--python",
    "-p",
    "--extra",
    "--group",
    "--package",
    "--env-file",
    "--index",
    "--index-url",
    "--config-file",
    "--cache-dir",
}
MERGE_OPTS_WITH_VALUE = {"-m", "-F", "--file", "-s", "--strategy", "-X"}
MERGE_OPTS_WITH_VALUE |= {"--strategy-option", "--cleanup", "--into-name"}
MERGE_STATE_FLAGS = {"--abort", "--continue", "--quit"}
# Docs a test reads, so b3 lacking a change to one is not docs-only drift.
TESTED_DOCS = ("docs/b2/approval.md", "docs/b3/approval.md")
WORKTREE_ADD_OPTS_WITH_VALUE = {"-b", "-B", "--reason", "--orphan"}
RESTORE_OPTS_WITH_VALUE = {"-s", "--source", "--pathspec-from-file"}
RUFF_CHECK_ONLY = {"--check", "--diff"}
RUFF_FIX = {"--fix", "--fix-only"}
WALK_SKIP = {".git", ".venv", "node_modules", "__pycache__", "runs-local"}
WALK_SKIP |= {".mypy_cache", ".ruff_cache", ".pytest_cache"}
GIT_READS = {
    "status",
    "diff",
    "log",
    "show",
    "rev-parse",
    "ls-files",
    "merge-base",
    "cat-file",
    "blame",
    "grep",
    "describe",
    "merge-tree",
}
# Options that make git run a command, each with the shortest abbreviation git
# takes for it. `--text` is its own option, so textconv needs `--textc`.
GIT_RUN_OPTS = (("--ext-diff", 3), ("--textconv", 7))
GREP_PAGER_OPT = ("--open-files-in-pager", 4)
SAFE_GIT_ENV = {"GIT_EDITOR=true", "GIT_PAGER=cat", "PAGER=cat"}
ASSIGNMENT = re.compile(r"([A-Za-z_][A-Za-z0-9_]*)(\[[^]]*\])?\+?=.*", re.DOTALL)
GUARDED_ENV = re.compile(r"GIT_[A-Za-z0-9_]*|PAGER|EDITOR|VISUAL")
ENV_SETTERS = {"export", "declare", "typeset", "readonly", "local"}
ENV_DROP_OPT = re.compile(r"-|--[iu].*|-[^-]*[iu].*")
SHORT_GROUP = re.compile(r"-[A-Za-z]{2,}")
COMMIT_OPTS_WITH_VALUE = {"-m", "--message", "-F", "--file", "-C", "-c", "--author"}
# The only options a lead commit may use. -i, --include and the rest can commit
# more than the named paths, so the folder check would not see every file.
LEAD_COMMIT_FLAGS = {"-m", "--message", "-q", "--quiet"}
BRANCH_CHANGE_FLAGS = {"-D", "-f", "--force", "-M", "-m", "--move", "-C", "-c"}
BROAD_ADD = {"-A", "--all", ".", "-u", "--update", ":/", "*"}
BROAD_ADD_FLAGS = re.compile(r"-[a-zA-Z]*[Au][a-zA-Z]*")
REMOTE_READ_ONLY = {"-v", "--verbose", "show", "get-url"}
OPERATOR_CHARS = "();<>|&\n"
CD_WORDS = {"cd", "pushd"}
SHELLS = {"sh", "bash", "zsh", "dash", "ksh"}
SHELL_C_FLAG = re.compile(r"-[A-Za-z]*c[A-Za-z]*")
SHELL_OPTS_WITH_VALUE = {"-o", "+o", "-O", "+O", "--rcfile", "--init-file"}
WRAPPER_OPTS_WITH_VALUE: dict[str, set[str]] = {
    "env": {"-u", "--unset", "-C", "--chdir"},
    "command": set(),
    "builtin": set(),
    "nohup": set(),
    "time": set(),
    "exec": {"-a"},
    "xargs": {"-I", "-n", "-L", "-P", "-s", "-d", "-E", "-a"},
    "timeout": {"-s", "--signal", "-k", "--kill-after"},
    "nice": {"-n", "--adjustment"},
    "stdbuf": {"-i", "-o", "-e"},
}
WRAPPERS_WITH_ARG = {"timeout"}
SHELL_KEYWORDS = {"if", "then", "elif", "else", "do", "while", "until", "!", "{"}
HEREDOC_START = re.compile(r"(?<!<)<<(?!<)-?[ \t]*(['\"]?)([A-Za-z_][A-Za-z0-9_]*)\1")
SEALED_REF = re.compile(re.escape(SEALED_NAME) + r"/?([^/\s'\"]*)", re.I)
SED_WRITE = re.compile(r"(^|[;\s}/\d$])[wW]\s*(\S+)")
PATH_KEYS = ("file_path", "path", "notebook_path")


def block(reason: str) -> NoReturn:
    print(f"Blocked by .claude/hooks/guard_bash.py: {reason}", file=sys.stderr)
    sys.exit(2)


def git_out(path: Path, *args: str) -> str | None:
    """Stdout of a git command run at path, or None when it fails or times out.

    Every caller treats None as a reason to block, never as "no files".
    """
    try:
        run = subprocess.run(
            ["git", "-C", str(path), *args],
            capture_output=True,
            text=True,
            check=False,
            timeout=GIT_TIMEOUT,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    return run.stdout.strip() if run.returncode == 0 else None


def git_must(path: Path, *args: str) -> str:
    """Stdout of a git command the decision needs, or a block when it fails."""
    out = git_out(path, *args)
    if out is None:
        block(f"git {args[0]} failed or timed out, so the guard cannot decide")
    return out


def current_branch(path: Path) -> str | None:
    return git_out(path, "symbolic-ref", "--quiet", "--short", "HEAD") or None


def in_tree(path: Path, root: Path) -> bool:
    return path == root or root in path.parents


def in_tree_ci(path: Path, root: Path) -> bool:
    """in_tree with case ignored, as APFS ignores it. For refusals only."""
    return in_tree(Path(str(path).casefold()), Path(str(root).casefold()))


def resolve(cwd: Path, value: str) -> Path:
    return (cwd / Path(value).expanduser()).resolve()


def command_words(tokens: list[str], keep_uv: bool = False) -> list[str]:
    """Drop leading VAR=value words, shell keywords and wrappers such as timeout.

    `uv run` and its options are dropped too, unless keep_uv is set.
    """
    i = 0
    while i < len(tokens):
        tok = tokens[i]
        if ASSIGNMENT.fullmatch(tok) or tok in SHELL_KEYWORDS:
            i += 1
        elif tok in WRAPPER_OPTS_WITH_VALUE:
            i += 1
            while i < len(tokens) and tokens[i].startswith("-"):
                i += 2 if tokens[i] in WRAPPER_OPTS_WITH_VALUE[tok] else 1
            if tok in WRAPPERS_WITH_ARG:
                i += 1
        elif tok == "uv" and not keep_uv and (j := uv_sub(tokens, i)) < len(tokens):
            if tokens[j] != "run":
                break
            i = skip_uv_opts(tokens, j + 1)
        else:
            break
    words = tokens[i:]
    if words:
        words = [Path(words[0]).name, *words[1:]]
    return words


def skip_uv_opts(tokens: list[str], i: int) -> int:
    """The index of the first word after uv options that start at i."""
    while i < len(tokens) and tokens[i].startswith("-"):
        i += 2 if tokens[i] in UV_OPTS_WITH_VALUE else 1
    return i


def uv_sub(tokens: list[str], i: int) -> int:
    """The index of the uv subcommand for the `uv` word at i."""
    return skip_uv_opts(tokens, i + 1)


def uv_dirs(args: list[str], cwd: Path) -> list[Path]:
    """The folders a uv command's --project, --directory or --cwd name."""
    out: list[Path] = []
    for i, arg in enumerate(args):
        name, _, value = arg.partition("=")
        if name in UV_DIR_OPTS:
            value = value or (args[i + 1] if i + 1 < len(args) else "")
            out.append(normal(cwd, value))
    return out


def drop_heredoc_bodies(command: str) -> str:
    """Drop each heredoc body, unless a shell reads it, so its text is not run."""
    out: list[str] = []
    end = None
    for line in command.split("\n"):
        if end is not None:
            if line.strip() == end:
                end = None
            continue
        out.append(line)
        start = HEREDOC_START.search(line)
        if start and not set(re.findall(r"[\w.-]+", line[: start.start()])) & SHELLS:
            end = start.group(2)
    return "\n".join(out)


def tokens_of(command: str) -> list[str] | None:
    """Shell tokens with each operator as its own token, or None if unparsable."""
    command = drop_heredoc_bodies(command)
    command = re.sub(r"(?m)^[ \t]*#.*$", "", command).replace("\\\n", "")
    lex = shlex.shlex(
        command.replace("\n", "\n\n"), posix=True, punctuation_chars=OPERATOR_CHARS
    )
    lex.whitespace = " \t\r"
    lex.whitespace_split = True
    try:
        return list(lex)
    except ValueError:
        return None


def is_operator(tok: str) -> bool:
    return bool(tok) and all(c in OPERATOR_CHARS for c in tok)


def segments(command: str, keep_targets: bool = True) -> list[list[str]]:
    """Split a shell command into simple commands, keeping quoted text whole.

    Operators end a segment. The body of `sh -c '...'` or `eval '...'` is split
    again. A command that will not parse is split on whitespace and operators.
    A redirect target is a segment of its own, unless keep_targets is false:
    then the word right after a pure redirect operator, `>|` included, is
    dropped and the command goes on, as the shell runs it. `<(` and `>(` start
    a new segment.
    """
    tokens = tokens_of(command)
    if tokens is None:
        return [piece.split() for piece in re.split(r"[;&|()<>\n]+", command)]
    out: list[list[str]] = [[]]
    skip = False
    for i, tok in enumerate(tokens):
        nxt = tokens[i + 1] if i + 1 < len(tokens) else ""
        if skip:
            skip = False
            continue
        if is_operator(tok):
            pure = bool(set(tok) & set("<>")) and (
                set(tok) <= set("<>&") or tok == ">|"
            )
            skip = not keep_targets and pure
            if not skip:
                out.append([])
            continue
        if tok.isdigit() and nxt[:1] in {">", "<"}:
            continue
        body_next = bool(nxt) and opens_body(command_words(out[-1]), tok)
        out[-1].append(tok)
        if body_next:
            out.extend(segments(nxt, keep_targets))
            out.append([])
    return [seg for seg in out if seg]


def opens_body(head: list[str], tok: str) -> bool:
    """Whether the word after tok is a command body: `eval X` or `sh -c X`."""
    if not head:
        return tok == "eval"
    return head[0] in SHELLS and bool(SHELL_C_FLAG.fullmatch(tok))


def redirect_paths(command: str, cwd: Path) -> list[Path]:
    """The file after each `>`, `>>` or `&>` operator, resolved twice.

    Once from the start folder, and once from the folder the earlier cd
    commands lead to, so `cd docs && cat a > b2/approval.md` is seen. The
    body of `sh -c '...'` or `eval '...'` is walked the same way, from both.
    """
    tokens = tokens_of(command) or command.split()
    here, skip = cwd, False
    words: list[str] = []
    out: list[Path] = []
    for i, tok in enumerate(tokens):
        nxt = tokens[i + 1] if i + 1 < len(tokens) else ""
        target = bool(nxt) and not is_operator(nxt)
        if skip:
            skip = False
        elif is_operator(tok) and (">" in tok or "<" in tok):
            if ">" in tok and target:
                out += [resolve(cwd, nxt), resolve(here, nxt)]
            skip = target
        elif is_operator(tok):
            cmd = command_words(words)
            if cmd[:1] and cmd[0] in CD_WORDS and len(cmd) > 1:
                here = resolve(here, cmd[1])
            words = []
        elif not (tok.isdigit() and nxt[:1] in {">", "<"}):
            if target and opens_body(command_words(words), tok):
                out += body_paths(nxt, (cwd, here))
            words.append(tok)
    return out


def body_paths(body: str, bases: tuple[Path, Path]) -> list[Path]:
    """The redirect targets in a sh -c or eval body, from each base folder."""
    if tokens_of(body) is None:
        block("a sh -c or eval body that will not parse is blocked")
    return [p for base in dict.fromkeys(bases) for p in redirect_paths(body, base)]


def write_targets(words: list[str]) -> list[str]:
    """Files a tee, sed, sort or find command writes."""
    name, args = words[0], words[1:]
    if name == "tee":
        return [a for a in args if not a.startswith("-")]
    if name == "sed":
        named = [a for a in args if not a.startswith("-")]
        scripts = [m.group(2) for a in named for m in SED_WRITE.finditer(a)]
        in_place = any(a.startswith(("-i", "--in-place")) for a in args)
        return named + scripts if in_place else scripts
    if name == "sort":
        return sort_outputs(args)
    if name == "find":
        return [args[i + 1] for i, a in enumerate(args[:-1]) if a.startswith("-fprint")]
    return []


def sort_outputs(args: list[str]) -> list[str]:
    """The files `sort -o F`, `-oF`, `-ro F`, `--output F` or `--output=F` name."""
    out: list[str] = []
    for i, arg in enumerate(args):
        nxt = args[i + 1] if i + 1 < len(args) else ""
        if arg == "--output":
            out.append(nxt)
        elif arg.startswith("--output="):
            out.append(arg.split("=", 1)[1])
        elif arg.startswith("-") and not arg.startswith("--"):
            short = re.match(r"-[bdfgiMhnRrucCmsz]*([koStT])(.*)", arg)
            if short and short.group(1) == "o":
                out.append(short.group(2) or nxt)
    return [o for o in out if o]


def ruff_targets(args: list[str], cwd: Path) -> list[str]:
    """Files a ruff command rewrites: --fix, or format without --check."""
    fixes = bool(set(args) & RUFF_FIX)
    formats = "format" in args and not set(args) & RUFF_CHECK_ONLY
    if not (fixes or formats):
        return []
    named = [
        a
        for a in args
        if not a.startswith("-") and a not in {"check", "format"} and path_like(a, cwd)
    ]
    out: list[str] = []
    for target in named or ["."]:
        path = resolve(cwd, target)
        out += python_files(path) if path.is_dir() else [str(path)]
    return out


def python_files(root: Path) -> list[str]:
    """The .py files under root, skipping the folders ruff skips."""
    out: list[str] = []
    for folder, dirs, files in os.walk(root):
        dirs[:] = [d for d in dirs if d not in WALK_SKIP]
        out += [str(Path(folder) / f) for f in files if f.endswith(".py")]
    return out


def check_pinned(targets: list[str], cwd: Path) -> None:
    for target in targets:
        if PINNED.search(str(resolve(cwd, target))):
            block(f"{target} is a pinned setup file, and Bash may not write it")


def checkouts_ci(path: Path) -> list[Path]:
    """The main checkout, lead tree or worktree that holds path, case ignored."""
    roots = [r for r in (MAIN_TREE, LEAD_TREE) if in_tree_ci(path, r)]
    if in_tree_ci(path, WP) and len(path.parts) > len(WP.parts):
        roots.append(WP / path.parts[len(WP.parts)])
    return roots


def check_pinned_edit(path: Path) -> None:
    """No file tool writes a user-only file in any checkout, as written or resolved.

    The user-only files are the ones PINNED names, matched on the path relative
    to its checkout, so the plan, launcher and watcher stay open to edits.
    """
    for p in (path, path.resolve()):
        rels = (Path(*p.parts[len(r.parts) :]).as_posix() for r in checkouts_ci(p))
        if any(PINNED.search(rel) for rel in rels):
            block(f"{path} is a pinned setup file, and no session may edit it")


def git_call(tokens: list[str], cwd: Path) -> tuple[str, list[str], Path] | None:
    """Split `git [opts] <sub> <args>` into the subcommand, its args and its dir."""
    if tokens[:1] != ["git"]:
        return None
    i = 1
    where = cwd
    while i < len(tokens) and tokens[i].startswith("-"):
        if tokens[i] == "-C" and i + 1 < len(tokens):
            where = resolve(cwd, tokens[i + 1])
        i += 2 if tokens[i] in GIT_OPTS_WITH_VALUE else 1
    if i >= len(tokens):
        return None
    return tokens[i], tokens[i + 1 :], where


def check_push(args: list[str], where: Path) -> None:
    """Allow `git push origin b3` from the lead tree and own op/b3-<name> elsewhere."""
    words = [a for a in args if not a.startswith("-")]
    if bad := [a for a in args if a.startswith("-") and a not in PUSH_FLAGS]:
        block(f"push takes no {', '.join(bad)}; force pushes and deletes are denied")
    if len(words) != 2 or words[0] != PUSH_REMOTE:
        block(f"name the remote and one branch: `git push {PUSH_REMOTE} <branch>`")
    branch = current_branch(where)
    if in_tree_ci(where, LEAD_TREE):
        # Only the lead tree as written pushes; a case variant is refused.
        exact = in_tree(where, LEAD_TREE)
        if not exact or words[1] != LEAD_BRANCH or branch != LEAD_BRANCH:
            block(f"the lead's worktree pushes only `{LEAD_BRANCH}`")
        return
    if not branch or not branch.startswith(BUILDER_PREFIX) or words[1] != branch:
        block(f"a worktree pushes only its own {BUILDER_PREFIX}<name> branch")


def commit_paths(args: list[str], where: Path) -> list[str]:
    """Files a `git commit` would record: the named paths, else the staged ones."""
    named = named_paths(args)
    if named:
        return named
    return git_must(where, "diff", "--cached", "--name-only").split()


def named_paths(args: list[str]) -> list[str]:
    """The paths a `git commit` names."""
    named: list[str] = []
    skip = False
    for tok in args:
        if skip:
            skip = False
        elif tok in COMMIT_OPTS_WITH_VALUE:
            skip = True
        elif not tok.startswith("-"):
            named.append(tok)
    return named


def lead_commit_args(args: list[str]) -> bool:
    """Only -m, -q and their long forms, then the named paths."""
    skip = False
    for i, tok in enumerate(args):
        if skip:
            skip = False
        elif tok == "--":
            return bool(args[i + 1 :])
        elif tok.startswith("-"):
            if tok not in LEAD_COMMIT_FLAGS:
                return False
            skip = tok in COMMIT_OPTS_WITH_VALUE
    return bool(named_paths(args))


def outside(paths: list[str], dirs: tuple[str, ...]) -> list[str]:
    norm = [os.path.normpath(p) for p in paths]
    return [p for p in norm if not any(p == d or p.startswith(f"{d}/") for d in dirs)]


def check_main_git(sub: str, args: list[str]) -> None:
    """In the main checkout only git reads run, because B1 runs there."""
    positional = [a for a in args if not a.startswith("-")]
    reads = sub in GIT_READS or (sub == "branch" and not positional)
    if not reads and not (sub == "worktree" and args[:1] == ["list"]):
        block("B1 runs in the main checkout, so only git reads run there")


def git_write_paths(sub: str, args: list[str]) -> list[str]:
    """Worktree files git rm, mv, restore, checkout -- or --output would write."""
    out = [a.split("=", 1)[1] for a in args if a.startswith("--output=")]
    out += [args[i + 1] for i, a in enumerate(args[:-1]) if a == "--output"]
    if sub == "format-patch":
        out += [args[i + 1] for i, a in enumerate(args[:-1]) if a == "-o"]
    if sub == "checkout" and "--" in args:
        out += args[args.index("--") + 1 :]
    if sub in {"rm", "mv", "restore"}:
        skip = False
        for arg in args:
            if skip:
                skip = False
            elif sub == "restore" and arg in RESTORE_OPTS_WITH_VALUE:
                skip = True
            elif not arg.startswith("-"):
                out.append(arg)
    return out


def positional(args: list[str], with_value: set[str]) -> list[str]:
    """Args that are not options or option values."""
    out: list[str] = []
    skip = False
    for arg in args:
        if skip:
            skip = False
        elif arg in with_value:
            skip = True
        elif not arg.startswith("-"):
            out.append(arg)
    return out


def check_merge(args: list[str], where: Path) -> None:
    """After B2.a starts, a merge may bring in docs/ files only."""
    if MERGE_STATE_FLAGS & set(args):
        return
    revs = positional(args, MERGE_OPTS_WITH_VALUE)
    if not revs:
        block("after B2.a starts, name the branch to merge")
    for rev in revs:
        paths = git_must(where, "diff", "--name-only", f"HEAD...{rev}").split()
        if bad := outside(paths, LATE_COMMIT_DIRS):
            block(f"after B2.a starts, merges hold only docs/, not {bad[0]}")


def check_up_to_date(args: list[str], where: Path) -> None:
    """In the lead's worktree, a merge brings in only a branch that holds the b3
    tip, or lacks only b3 commits that change docs/. The merged tree is then the
    tree CI tested on that branch, apart from docs, which run no tests. The
    TESTED_DOCS files are read by a test, so they count as code here."""
    if MERGE_STATE_FLAGS & set(args):
        return
    revs = positional(args, MERGE_OPTS_WITH_VALUE)
    if not revs:
        block("name the branch to merge")
    for rev in revs:
        # Exit 1 means rev lacks HEAD; a failure blocks the same way.
        if git_out(where, "merge-base", "--is-ancestor", "HEAD", rev) is not None:
            continue
        # The paths b3 changed since it and rev split.
        lacked = git_must(where, "diff", "--name-only", f"{rev}...HEAD").split()
        if not all(p.startswith("docs/") and p not in TESTED_DOCS for p in lacked):
            block(
                f"{rev} lacks b3 commits outside docs/, so its CI run did not "
                "test the merge; the builder merges b3, pushes and waits for CI"
            )


def check_worktree_add(args: list[str], where: Path) -> None:
    targets = positional(args[1:], WORKTREE_ADD_OPTS_WITH_VALUE)
    if not targets or in_tree_ci(resolve(where, targets[0]), MAIN_TREE):
        block("git worktree add needs a path outside the main checkout")


def check_reviewer(words: list[str], cwd: Path) -> None:
    """The reviewer reads only: git reads, and no sync, lock, mkdir or fixes."""
    raw_uv = words[0] == "uv" and uv_sub(words, 0) < len(words)
    if raw_uv and words[uv_sub(words, 0)] in {"sync", "lock"}:
        block("the reviewer is read-only, so no uv sync or uv lock")
    if words[0] == "mkdir":
        block("the reviewer is read-only, so no mkdir")
    if words[0] == "ruff" and (
        set(words) & RUFF_FIX
        or ("format" in words and not set(words) & RUFF_CHECK_ONLY)
    ):
        block("the reviewer is read-only, so ruff runs with --check and no --fix")
    call = git_call(words, cwd)
    if (
        call
        and call[0] not in GIT_READS
        and not detach_to_sha(*call[:2])
        and not lists_branches(*call[:2])
    ):
        block(f"the reviewer is read-only, so no git {call[0]}")
    if call and git_write_paths(*call[:2]):
        block("the reviewer is read-only, so git writes no --output file")


def lists_branches(sub: str, args: list[str]) -> bool:
    """`git branch` that only lists, with names only as `--list` patterns."""
    if sub != "branch":
        return False
    names = []
    i = 0
    while i < len(args):
        arg = args[i]
        if arg in BRANCH_REV_FLAGS:
            has_rev = i + 1 < len(args) and not args[i + 1].startswith("-")
            i += 2 if has_rev else 1
            continue
        if arg.split("=", 1)[0] in BRANCH_REV_FLAGS and "=" in arg:
            i += 1
            continue
        if arg.startswith("-") and not branch_list_flag(arg):
            return False
        if not arg.startswith("-"):
            names.append(arg)
        i += 1
    return not names or bool(set(args) & {"-l", "--list"})


def branch_list_flag(arg: str) -> bool:
    """A `git branch` listing flag, or a group of short ones such as `-av`."""
    if arg in BRANCH_LIST_FLAGS:
        return True
    grouped = arg[:1] == "-" and arg[1:2] not in {"", "-"}
    return grouped and all(f"-{letter}" in BRANCH_LIST_FLAGS for letter in arg[1:])


def names_option(arg: str, option: str, shortest: int) -> bool:
    """Whether arg is the long option, or an abbreviation of it git takes."""
    name = arg.split("=", 1)[0]
    return len(name) >= shortest and option.startswith(name)


def git_globals(tokens: list[str]) -> list[str]:
    """The options between `git` and its subcommand, without their values."""
    opts: list[str] = []
    i = 1
    while i < len(tokens) and tokens[i].startswith("-"):
        opts.append(tokens[i])
        i += 2 if tokens[i] in GIT_OPTS_WITH_VALUE else 1
    return opts


def check_git_c(words: list[str], sub: str, args: list[str]) -> None:
    """With -C, git runs only a read, and -C is its only option before it."""
    opts = git_globals(words)
    if "-C" not in opts:
        return
    if opts != ["-C"]:
        block("git -C takes no other option, and no second -C, before the subcommand")
    reads = sub in GIT_READS or lists_branches(sub, args)
    if not reads and not (sub == "worktree" and args[:1] == ["list"]):
        block(f"git -C runs only reads, not git {sub}")
    if any(names_option(a, opt, n) for a in args for opt, n in GIT_RUN_OPTS):
        block("git -C runs no --ext-diff or --textconv command")


def check_git_grep(sub: str, args: list[str]) -> None:
    """No `git grep -O` or `--open-files-in-pager`, which run a command on matches."""
    if sub != "grep":
        return
    for arg in args:
        if arg == "--":
            return
        grouped_o = arg[:1] == "-" and arg[1:2] != "-" and "O" in arg
        if grouped_o or names_option(arg, *GREP_PAGER_OPT):
            block("git grep runs no -O or --open-files-in-pager command")


def short_flags(args: list[str]) -> set[str]:
    """The args, with each letter of a short flag group such as `-fd` added."""
    flags = set(args)
    for arg in args:
        if SHORT_GROUP.fullmatch(arg):
            flags |= {f"-{letter}" for letter in arg[1:]}
    return flags


def env_options(prefix: list[str]) -> list[str]:
    """The options given to each env wrapper in a segment's prefix."""
    opts: list[str] = []
    for i, tok in enumerate(prefix):
        j = i + 1
        while Path(tok).name == "env" and j < len(prefix) and prefix[j][:1] == "-":
            opts.append(prefix[j])
            j += 2 if prefix[j] in WRAPPER_OPTS_WITH_VALUE["env"] else 1
    return opts


def check_git_env(raw: list[str], words: list[str]) -> None:
    """No segment sets, unsets or clears a variable git uses, such as GIT_PAGER."""
    prefix = raw[: len(raw) - len(words)]
    if any(ENV_DROP_OPT.fullmatch(opt) for opt in env_options(prefix)):
        block("env may not clear the environment or unset a variable")
    head, args = (words[0], words[1:]) if words else ("", [])
    if head == "unset" and any(GUARDED_ENV.fullmatch(a) for a in args):
        block("no command unsets a GIT_*, PAGER, EDITOR or VISUAL variable")
    for tok in prefix + (args if head in ENV_SETTERS else []):
        name = m.group(1) if (m := ASSIGNMENT.fullmatch(tok)) else ""
        if GUARDED_ENV.fullmatch(name) and tok not in SAFE_GIT_ENV:
            safe = ", ".join(sorted(SAFE_GIT_ENV))
            block(f"no command sets {name}, apart from {safe}")


def detach_to_sha(sub: str, args: list[str]) -> bool:
    """`git switch --detach <sha>`, the reviewer's move to the commit it reviews."""
    return (
        sub == "switch"
        and len(args) == 2
        and args[0] == "--detach"
        and bool(SHA_ARG.fullmatch(args[1]))
    )


def check_git_writes(sub: str, args: list[str], where: Path) -> None:
    """Pinned files, worktree targets, lead merges and late merges."""
    check_pinned(git_write_paths(sub, args), where)
    if sub == "worktree" and args[:1] == ["add"]:
        check_worktree_add(args, where)
    if sub == "merge" and in_tree_ci(where, LEAD_TREE):
        check_up_to_date(args, where)
    if sub == "merge" and B2A_STARTED.exists():
        check_merge(args, where)


def check_git(sub: str, args: list[str], where: Path) -> None:
    flags = set(args)
    if in_tree_ci(where, MAIN_TREE):
        check_main_git(sub, args)
    check_git_writes(sub, args, where)
    check_git_grep(sub, args)
    if sub == "push":
        check_push(args, where)
    elif sub == "remote" and args and args[0] not in REMOTE_READ_ONLY:
        block("remotes are the operator's; `git remote -v` is fine")
    elif sub == "add" and any(
        a in BROAD_ADD or BROAD_ADD_FLAGS.fullmatch(a) for a in args
    ):
        block("stage by path, never git add -A, -u, ., :/ or *")
    elif sub == "tag" and flags & {"-d", "--delete"}:
        block("tag deletes are denied")
    elif sub == "tag" and flags & {"-f", "--force"} and B2A_STARTED.exists():
        block("the tag never moves once B2.a starts")
    elif sub == "branch" and short_flags(args) & BRANCH_CHANGE_FLAGS:
        block("only `git branch -d` and new branches; no force, move or copy")
    elif sub == "commit":
        check_commit(args, where)
    if in_tree_ci(where, LEAD_TREE):
        check_lead_tree(sub, flags)


def check_commit(args: list[str], where: Path) -> None:
    if {"-a", "--all"} & set(args) or any(re.fullmatch(r"-a\w+", a) for a in args):
        block("stage by path, never git commit -a")
    paths = commit_paths(args, where)
    # The staged list is read before an earlier `git add` in the same command
    # runs, so a lead commit names its paths for the folder check to see them.
    if in_tree_ci(where, LEAD_TREE) and not lead_commit_args(args):
        block("lead commits name their paths: git commit -m <message> -- <paths>")
    if B2A_STARTED.exists() and (bad := outside(paths, LATE_COMMIT_DIRS)):
        block(f"after B2.a starts, commits hold only docs/, not {bad[0]}")
    if in_tree_ci(where, LEAD_TREE) and (bad := outside(paths, LEAD_COMMIT_DIRS)):
        block(f"lead commits hold only docs/ and eval/questions/, not {bad[0]}")


def check_lead_tree(sub: str, flags: set[str]) -> None:
    """The lead's worktree stays on b3 and never loses work."""
    if sub == "switch" or (sub == "checkout" and flags & {"-b", "-B", "--orphan"}):
        block("the lead's worktree stays on b3; use a builder worktree")
    if sub == "stash":
        block("the stash is shared with every worktree; commit WIP on a branch")
    if sub in {"reset", "clean"} and flags & {"--hard", "-f", "-fd", "-fdx", "--force"}:
        block("this would discard work in the lead's worktree")


def tree_root(path: Path) -> Path | None:
    """The lead tree, or the builder worktree or author view, that holds path."""
    if in_tree(path, LEAD_TREE):
        return LEAD_TREE
    if in_tree(path, WP) and path != WP:
        return WP / path.relative_to(WP).parts[0]
    return None


def check_python(words: list[str], cwd: Path) -> None:
    """Python runs only the fixed scripts, never -c, -m, stdin or other files."""
    if not re.fullmatch(r"python(3(\.\d+)?)?", words[0]):
        return
    script = words[1] if len(words) > 1 else "-"
    path = resolve(cwd, script)
    root = None if script.startswith("-") else tree_root(path)
    if root is None or path.relative_to(root).parts[:2] not in FIXED_PYTHON:
        block("python runs only the fixed scripts in scripts/b2/ and scripts/live/")


SCORE_OPTS = {"--results-dir", "--schemas", "--manifest", "--max-calls", "--plan"}
SCORE_OPTS |= {"--config-dir"}
CAL_CONFIG = "eval/config/sonnet"


def score_options(args: list[str]) -> dict[str, str] | None:
    """The options of a pharma-score step, or None if any is not exact.

    argparse takes abbreviations, and the last of a repeated option wins, so
    every option must be a whole known name, given once, with a plain value.
    """
    if len(args) % 2:
        return None
    opts: dict[str, str] = {}
    # zip(strict=) is 3.10+, and the hook runs on the system python3, 3.9.
    for i in range(0, len(args), 2):
        opt, value = args[i], args[i + 1]
        if opt not in SCORE_OPTS or opt in opts or value.startswith("-"):
            return None
        opts[opt] = value
    return opts


def lead_live_step(raw: list[str], cwd: Path, agent: str | None) -> bool:
    """A B3 live step, which only the lead may run.

    The user opened the W calibration steps on 2026-12-06: ready.py, and
    bench.py over the plans b3-cal1 and b3-cal2 and their results folders, with
    the Sonnet extractor. Task 4.3 adds the dry run plan b3-dry, the manifest of
    the batch plan b3 and both results folders. The batch run itself, step 5.1,
    opens with the R6 patch below. The segment is exactly
    `[timeout N] uv run python scripts/live/<script>` in the lead tree: no
    assignment, uv option, other wrapper, --resume, report, `--opt=value` form
    or shell expansion. eval/plans and eval/config must be as committed.
    Arm N's rebuild adds reset_aura.py, with no arguments, when LAYER_INPUTS
    are as committed (phase R4; pre-registration 2.3 needed only
    semantic/neo4j and the knowledge folder).
    Phase R4 adds the Databricks layer redeploy, deploy_layers.py with only
    --databricks-only, when LAYER_INPUTS are as committed. Arm G's fresh Genie
    space adds fresh_genie.py, with no arguments, on the same condition.
    Phase R5 adds r5.py, with no arguments, when R5_INPUTS are as committed.
    Phase R6 opens the batch runs of step 5.1 over BATCH_PLANS, with no
    argument or with only `--workers 1`, when the lead tree's HEAD carries
    BATCH_TAG and BATCH_INPUTS are as committed (batch_run), and genie_hash.py,
    with no arguments, when BATCH_INPUTS are as committed.
    """
    if agent is not None or cwd != LEAD_TREE:
        return False
    if raw[:1] == ["timeout"] and len(raw) > 1 and raw[1].isdigit():
        raw = raw[2:]
    if raw[:3] != ["uv", "run", "python"] or len(raw) < 4:
        return False
    script, args = raw[3], raw[4:]
    if script == "scripts/live/ready.py":
        return not args
    if step := LAYER_STEPS.get(script):
        want, inputs = step
        dirty = git_must(LEAD_TREE, "status", "--porcelain", "--", *inputs)
        return tuple(args) == want and not dirty
    if script != "scripts/live/bench.py" or not lead_bench(args):
        return False
    return not git_must(LEAD_TREE, "status", "--porcelain", "--", *LIVE_INPUTS)


def lead_bench(args: list[str]) -> bool:
    if not all(LIVE_ARG.fullmatch(a) for a in args):
        return False
    # The hook runs on the system python3, 3.9, so no match statement here.
    if args[:1] == ["pharma-bench"] and args[2:3] == ["--plan"] and len(args) >= 4:
        verb, plan, extra = args[1], args[3], args[4:]
        if verb not in ("manifest", "run") or not LEAD_PLAN.fullmatch(plan):
            return False
        if verb == "run" and plan in BATCH_PLANS:
            return extra in ([], BATCH_RERUN) and batch_run()
        return not extra
    steps = (["extract"], ["audit"], ["scores"])
    return args[:1] == ["pharma-score"] and args[1:2] in steps and lead_score(args)


def batch_run() -> bool:
    """A step 5.1 batch run: HEAD carries BATCH_TAG, BATCH_INPUTS as committed."""
    tags = git_must(LEAD_TREE, "tag", "--points-at", "HEAD").split()
    if BATCH_TAG not in tags:
        return False
    return not git_must(LEAD_TREE, "status", "--porcelain", "--", *BATCH_INPUTS)


def lead_score(args: list[str]) -> bool:
    """A score step over a lead batch's results folder, with its own plan."""
    opts = score_options(args[2:])
    if opts is None:
        return False
    results = LEAD_RESULTS.fullmatch(opts.get("--results-dir", ""))
    if results is None:
        return False
    if "--plan" in opts:
        plan = LEAD_PLAN.fullmatch(opts["--plan"])
        if plan is None or plan.group(1) != results.group(1):
            return False
    if args[1] == "extract" and "--config-dir" not in opts:
        return False
    return opts.get("--config-dir", CAL_CONFIG) == CAL_CONFIG


def is_live(words: list[str], cwd: Path) -> bool:
    """pharma-bench run, or any python run of a file in a scripts/live folder.

    The script path is normalised, so `..`, a doubled slash or a cd into the
    folder still counts, with case ignored as APFS ignores it.
    """
    if words[:2] == ["pharma-bench", "run"]:
        return True
    if re.fullmatch(r"python(3(\.\d+)?)?", words[0]) and len(words) > 1:
        words = words[1:]
    if not words:
        return False
    named = [normal(cwd, words[0]), resolve(cwd, words[0])]
    return LIVE_DIR in words[0] or any(
        "/scripts/live/" in path.as_posix().casefold() for path in named
    )


def normal(cwd: Path, value: str) -> Path:
    """The absolute path a word names, with no symlink followed."""
    return Path(os.path.normpath(cwd / Path(value).expanduser()))


def path_like(word: str, cwd: Path, strong_only: bool = False) -> bool:
    """A word that names a path: a slash, ~, . or .., else a glob or a file."""
    if "/" in word or word.startswith("~") or word in {".", ".."}:
        return True
    if strong_only or not word:
        return False
    try:
        return bool(GLOB_CHARS & set(word)) or (cwd / word).exists()
    except (OSError, ValueError):
        return True


def operand_words(name: str, args: list[str], cwd: Path) -> list[str]:
    """The path words in a command's arguments.

    A flag's `=value` counts when it holds a slash or ~. A grep pattern counts
    only then too, so `.*` or `[a-z]` is not a path. find's operands end at its
    first expression word.
    """
    out: list[str] = []
    pattern_due = name in GREPS
    i = 0
    while i < len(args):
        word = args[i]
        value = args[i + 1] if i + 1 < len(args) else ""
        if word.startswith("-") and len(word) > 1 and word != "--":
            if name == "find":
                break
            if name in GREPS and word in GREP_PATTERN_OPTS | GREP_FILE_OPTS:
                pattern_due = False
                strong = word in GREP_PATTERN_OPTS
                out += [value] if path_like(value, cwd, strong) else []
                i += 2
                continue
            if name in GREPS and word in GREP_OPTS_WITH_VALUE:
                i += 2
                continue
            if "=" in word and path_like(word.split("=", 1)[1], cwd, True):
                out.append(word.split("=", 1)[1])
        elif word != "--" and path_like(word, cwd, pattern_due):
            out.append(word)
        if word != "--" and not word.startswith("-"):
            pattern_due = False
        i += 1
    return out


def recursive(name: str, args: list[str]) -> bool:
    if name in {"find", "tree", "du", "rg"}:
        return True
    flags = [a for a in args if a.startswith("-") and not a.startswith("--")]
    if name == "ls":
        return any("R" in a for a in flags)
    return name in GREPS and (
        "--recursive" in args or any(set(a) & {"r", "R"} for a in flags)
    )


def simple_paths(raw: list[str], cwd: Path) -> tuple[list[Path], Path, str | None]:
    """Paths one simple command names, its new working folder and any body.

    The body is the text of `sh -c '...'` or `eval ...`, which is walked again.
    """
    words = command_words(raw)
    if not words:
        values = [t.split("=", 1)[1] for t in raw if "=" in t]
        return [normal(cwd, v) for v in values if path_like(v, cwd, True)], cwd, None
    prefix, head = raw[: len(raw) - len(words)], raw[len(raw) - len(words)]
    name, args = words[0], words[1:]
    found = [t.split("=", 1)[1] for t in prefix if "=" in t]
    found = [v for v in found if path_like(v, cwd, True)]
    if "/" in head:
        found.append(head)
    if name in CD_WORDS:
        target = normal(cwd, args[0] if args else str(Path.home()))
        return [normal(cwd, w) for w in found] + [target], target, None
    if name == "eval":
        return [normal(cwd, w) for w in found], cwd, " ".join(args)
    flag = next((a for a in args if SHELL_C_FLAG.fullmatch(a)), None)
    if name in SHELLS and flag is not None:
        rest = args[args.index(flag) + 1 :]
        return [normal(cwd, w) for w in found], cwd, rest[0] if rest else ""
    named = operand_words(name, args, cwd)
    paths = [normal(cwd, w) for w in found + named]
    deep = recursive(name, args)
    if name in LISTERS and not named and (name not in GREPS or deep):
        paths.append(cwd)
    for hidden in (*B2_ROOTS, RUNS_LOCAL, UCODE_SETTINGS):
        if deep and any(in_tree_ci(hidden, p) for p in paths):
            paths.append(hidden)
    return paths, cwd, None


def command_paths(command: str, cwd: Path) -> list[Path] | None:
    """Every path a command names, with each `cd` in the chain tracked.

    Redirect targets count. A heredoc delimiter, a here-string and the fd after
    `>&` do not. None means the command will not parse.
    """
    tokens = tokens_of(command)
    if tokens is None:
        return None
    paths: list[Path] = []
    raw: list[str] = []

    def flush() -> bool:
        nonlocal cwd
        found, cwd, body = simple_paths(raw, cwd)
        paths.extend(found)
        raw.clear()
        if body is None:
            return True
        inner = command_paths(body, cwd)
        paths.extend(inner or [])
        return inner is not None

    i = 0
    while i < len(tokens):
        tok = tokens[i]
        nxt = tokens[i + 1] if i + 1 < len(tokens) else ""
        if not is_operator(tok):
            if not (tok.isdigit() and nxt[:1] in {">", "<"}):
                raw.append(tok)
            i += 1
            continue
        if (set(tok) & set(";|()\n") or tok in {"&", "&&"}) and not flush():
            return None
        if ">" in tok or "<" in tok:
            skip = tok.startswith("<<") or (
                tok.endswith("&") and (nxt.isdigit() or nxt == "-")
            )
            if nxt and not is_operator(nxt) and not skip:
                paths.append(normal(cwd, nxt))
            i += 1 if is_operator(nxt) else 2
            continue
        i += 1
    return paths if flush() else None


def secret_path(path: Path) -> bool:
    """A .env* or .databrickscfg name in any case, or a dot glob that matches one."""
    name = path.name.casefold()
    if name.startswith(".") and set(name) & GLOB_CHARS:
        return any(fnmatch.fnmatch(n, name) for n in (".env", ".databrickscfg"))
    return name.startswith(".env") or name == ".databrickscfg"


def confined(agent: str) -> str:
    return f"{agent} works only in {AUTHOR_VIEW}, {SEALED}/{agent}/ and {AUTHOR_VENV}"


def author_allowed(path: Path, agent: str) -> bool:
    """Under the author view, the agent's sealed folder or the author venv.

    The path must sit there both as written and with symlinks followed. Only
    the venv may link out, because its python links to uv's python.
    """
    roots = (AUTHOR_VIEW, SEALED / agent, AUTHOR_VENV)
    if path == NO_FILE:
        return True
    if not any(in_tree(path, r) for r in roots):
        return False
    real = path.resolve()
    return in_tree(path, AUTHOR_VENV) or any(in_tree(real, r) for r in roots)


def fixed_prefix(path: Path) -> Path:
    """The part of a path before its first glob word."""
    parts = path.parts
    cut = next((i for i, p in enumerate(parts) if set(p) & GLOB_CHARS), len(parts))
    return Path(*parts[:cut]) if cut else Path(path.anchor or ".")


def expanded(path: Path) -> list[Path]:
    """The path, plus its first matches when it holds a glob.

    `**` expands as `*`, so a glob never walks a whole tree inside the hook.
    """
    if not set(str(path)) & GLOB_CHARS:
        return [path]
    try:
        rest = str(path.relative_to(path.anchor)).replace("**", "*")
        return [path, *itertools.islice(Path(path.anchor).glob(rest), GLOB_CAP)]
    except (OSError, ValueError, re.error):
        return [path]


def deep_glob(path: Path) -> bool:
    """A `**` glob whose fixed part holds a hidden or secret folder."""
    if "**" not in str(path):
        return False
    root = fixed_prefix(path)
    hidden = (*B2_ROOTS, RUNS_LOCAL, UCODE_SETTINGS, SEALED, *HOME_SECRET_DIRS)
    return any(in_tree_ci(h, root) for h in hidden)


def home_glob(path: Path) -> bool:
    """A home folder word that holds a glob, such as ~/.d*/x or ~/*/x."""
    if not in_tree(path, HOME) or path == HOME:
        return False
    first = path.relative_to(HOME).parts[0]
    return bool(set(first) & GLOB_CHARS)


def b2_read(path: Path) -> bool:
    """A path under the B2 read allow-list, with symlinks followed, and no secret."""
    real = path.resolve()
    allowed = (*(B2_ROOTS[0] / d for d in B2_READS), B2_ROOTS[3])
    return any(in_tree(real, r) for r in allowed) and not any(
        B2_SECRET.search(str(p)) or secret_path(p) for p in (path, real)
    )


def b2_reads(
    tool: str, tool_input: dict[str, object], cwd: Path, agent: str | None
) -> bool:
    """A Read, Grep or Glob call by a non-author whose every path is a B2 read."""
    if tool not in B2_READ_TOOLS or agent in AUTHORS:
        return False
    paths = [normal(cwd, str(tool_input[k])) for k in PATH_KEYS if tool_input.get(k)]
    if tool != "Read":
        paths.append(search_root(tool, tool_input, cwd))
    if not (paths and all(b2_read(p) for p in paths)):
        return False
    return tool == "Read" or b2_walk_clean(paths[-1])


def b2_walk_clean(root: Path) -> bool:
    """Every entry under a B2 search root is a B2 read: no secret, no link out.

    The walk follows no symlink and stops, refusing, past B2_WALK_CAP entries.
    """
    seen = 0
    for top, dirs, files in os.walk(root, followlinks=False):
        for name in dirs + files:
            seen += 1
            if seen > B2_WALK_CAP or not b2_read(Path(top) / name):
                return False
    return True


def check_path(path: Path, agent: str | None, fence: bool = True) -> None:
    """The B2, runs-local, secret, home and sealed rules on one path."""
    if fence and any(
        in_tree_ci(p, r) for p in (path, path.resolve()) for r in B2_ROOTS
    ):
        block("B3 sessions may not use the B2 folders")
    if any(in_tree_ci(p, RUNS_LOCAL) for p in (path, path.resolve())):
        block("commands may not use the main checkout's runs-local/")
    if secret_path(path):
        block("commands may not name .env, .envrc or .databrickscfg files")
    if deep_glob(path):
        block("a ** glob may not reach a hidden or secret folder")
    if home_glob(path) or any(in_tree_ci(path, d) for d in HOME_SECRET_DIRS):
        block("commands may not name ~/.databricks, ~/.codex or ~/.ucode")
    if any(in_tree_ci(p, UCODE_SETTINGS) for p in (path, path.resolve())):
        block("commands may not name ~/.claude/ucode-settings.json")
    if agent is not None and in_tree_ci(path, SEALED):
        if agent not in AUTHORS:
            block("the sealed question folder is for the lead and the two authors")
        if path != SEALED and not in_tree(path, SEALED / agent):
            block(f"{agent} may use only {SEALED}/{agent}/")


def check_named_paths(command: str, cwd: Path, agent: str | None) -> None:
    """No path into runs-local/ or a .env* file; authors stay in their roots."""
    paths = command_paths(command, cwd)
    if paths is None:
        if agent in AUTHORS:
            block(f"{agent} commands must parse, so this one is blocked")
        return
    for path in paths:
        for one in expanded(path):
            check_path(one, agent)
    for path in paths:
        if agent in AUTHORS and not author_allowed(path, agent):
            block(confined(agent))


def check_text(text: str, agent: str | None, fence: bool = True) -> None:
    """Rules on raw text: the B2 fence, never-list names and the sealed folder."""
    if fence and B2_REF.search(text):
        block("B3 sessions may not use the B2 folders")
    if TMUX_WORD.search(text) and B2_SESSION.search(text):
        block("tmux may not name the b2-lead or b2-watcher session")
    for name in NEVER_TEXT:
        if name.casefold() in text.casefold():
            block(f"commands may not name {name}")
    if HOME_DIRS.search(text):
        block("commands may not name ~/.databricks, ~/.codex or ~/.ucode")
    refs = SEALED_REF.findall(text)
    if refs and agent is not None:
        if agent not in AUTHORS:
            block("the sealed question folder is for the lead and the two authors")
        if any(ref != agent for ref in refs):
            block(f"{agent} may use only {SEALED}/{agent}/")


def ps_shows_env(args: list[str]) -> bool:
    """ps with -E, or a BSD-style word holding e or E, such as `axE`, shows env."""
    skip = False
    for arg in args:
        if skip:
            skip = False
        elif arg in PS_OPTS_WITH_VALUE:
            skip = True
        elif arg.startswith("-"):
            letters = re.match(r"-[A-Za-z]*?(?=[oOptUuGgMN]|$)", arg)
            if "E" in (letters.group(0) if letters else arg):
                return True
            # A grouped flag such as -axo takes the next arg as its value.
            skip = len(arg) > 2 and f"-{arg[-1]}" in PS_OPTS_WITH_VALUE
        elif "e" in arg.lower():
            return True
    return False


def check_env_dump(raw: list[str], words: list[str]) -> None:
    """No command that prints the whole environment or a process's env."""
    if not words:
        if any(Path(t).name == "env" for t in raw):
            block("a bare env prints the environment")
        return
    name, args = words[0], words[1:]
    names = [a for a in args if not a.startswith(("-", "+"))]
    if name == "printenv" or (name == "env" and not names):
        block("printenv and a bare env print the environment")
    if name in ENV_LISTERS and not names:
        block(f"{name} with no names prints the environment")
    if name == "set" and not args:
        block("a bare set prints the environment")
    if name == "jq" and any(JQ_ENV.search(a) for a in args):
        block("jq may not read env or $ENV")
    if name == "ps" and ps_shows_env(args):
        block("ps may not print process environments")


def check_uv(raw: list[str], cwd: Path) -> None:
    """No uv command in the main checkout, by working folder or by option."""
    tokens = command_words(raw, keep_uv=True)
    if tokens[:1] != ["uv"]:
        return
    if any(in_tree_ci(d, MAIN_TREE) for d in [cwd, *uv_dirs(tokens[1:], cwd)]):
        block("B1 runs in the main checkout, so no uv command runs there")


def check_segment(
    words: list[str], cwd: Path, agent: str | None, raw: list[str]
) -> None:
    if words[0] == "find" and set(words) & FIND_ACTIONS:
        block("find runs no -delete, -exec, -execdir, -ok or -okdir")
    if words[0] in CODEX_WORDS:
        block("Codex does not run on b3")
    if words[0] in CLOUD_TOOLS and set(words) & CLOUD_DELETE_WORDS:
        block("no resource delete or Aura pause; the never list holds")
    if agent in AUTHORS and words[0] == "git":
        block(f"{agent} runs no git")
    if agent == "reviewer":
        check_reviewer(words, cwd)
    check_pinned(write_targets(words), cwd)
    if words[0] == "ruff":
        check_pinned(ruff_targets(words[1:], cwd), cwd)
    check_python(words, cwd)
    if is_live(words, cwd) and not lead_live_step(raw, cwd, agent):
        block("live scripts and pharma-bench run do not run on b3")
    if call := git_call(words, cwd):
        check_git_c(words, *call[:2])
        check_git(*call)


def check_inside(paths: list[Path], home: Path, what: str) -> None:
    """Each path, as named and with symlinks followed, sits in home."""
    for path in paths:
        if path == NO_FILE:
            continue
        if not (in_tree(path, home) and in_tree(path.resolve(), home.resolve())):
            block(f"{what} {path} is outside this subagent's own worktree {home}")


def check_rm(
    raw: list[str], words: list[str], cwd: Path, agent: str | None, home: Path | None
) -> None:
    """A builder removes only its own untracked files, each named plainly."""
    if agent != "builder" or home is None:
        block("only a builder runs rm, and only on its own untracked files")
    if any(Path(t).name == "xargs" for t in raw[: len(raw) - len(words)]):
        block("rm names its files and runs under no xargs")
    names = words[1:]
    if not names:
        block("rm names at least one file")
    for name in names:
        if name.startswith("-") or not RM_OPERAND.fullmatch(name):
            block(f"rm takes plain file paths, with no flag or glob, not {name!r}")
    paths = [normal(cwd, n) for n in names]
    check_inside(paths, home, "rm of")
    check_pinned(names, cwd)
    for path in paths:
        if not exact_case(path, home):
            block(f"rm names each path in its case on disk, and {path} does not")
        if path.is_symlink() or not path.is_file():
            block(f"rm removes only a regular file, and {path} is not one")
    check_untracked(paths, home)


def check_untracked(paths: list[Path], home: Path) -> None:
    """Git lists each path as untracked, and no index entry matches it in any case."""
    rel = sorted({str(p.relative_to(home)) for p in paths})
    listed = git_must(home, "ls-files", "--others", "--exclude-standard", "--", *rel)
    if sorted(set(listed.splitlines())) != rel:
        block("rm removes only files git lists as untracked and not ignored")
    icase = [f":(icase){r}" for r in rel]
    if git_must(home, "ls-files", "--cached", "--", *icase):
        block("rm removes no file the index holds, in any case")


def exact_case(path: Path, home: Path) -> bool:
    """Whether each part of path below home is listed, in that case, in its folder.

    A macOS disk ignores case, so `SRC/x.py` opens the tracked `src/x.py`
    while git and the pin rules read it as another, untracked path.
    """
    folder = home
    for part in path.relative_to(home).parts:
        try:
            if part not in {child.name for child in folder.iterdir()}:
                return False
        except OSError:
            return False
        folder = folder / part
    return True


def check_home_segment(raw: list[str], words: list[str], cwd: Path, home: Path) -> None:
    """A builder's or reviewer's writes, folders and git targets stay in home."""
    targets = [resolve(cwd, t) for t in write_targets(words)]
    if words[0] == "mkdir":
        targets += [resolve(cwd, a) for a in words[1:] if not a.startswith("-")]
    tokens = command_words(raw, keep_uv=True)
    if tokens[:1] == ["uv"]:
        targets += uv_dirs(tokens[1:], cwd)
    if words[0] == "ruff":
        targets += [resolve(cwd, t) for t in ruff_targets(words[1:], cwd)]
    check_inside(targets, home, "a write or folder")
    if words[0] != "git":
        return
    if any(w.startswith(GIT_TREE_OPTS) for w in words):
        block("a builder or reviewer runs no git --git-dir or --work-tree")
    if not (call := git_call(words, cwd)):
        return
    sub, args, where = call
    check_inside([where], home, "git in")
    outputs = [resolve(where, p) for p in git_write_paths(sub, args)]
    check_inside(outputs, home, "git output")
    if sub == "worktree" and args[:1] != ["list"]:
        block("a builder or reviewer runs only git worktree list")
    if sub == "branch" and short_flags(args) & BRANCH_DROP_FLAGS:
        block("a builder or reviewer deletes or renames no branch; the lead does that")


def check_codex_script(raw: list[str]) -> None:
    """No run of codex-run.sh or codex-readcheck.sh, direct or through a shell.

    env and wrappers such as timeout are dropped, and so are a shell's options,
    so `env x.sh` and `bash -x x.sh` are seen. The body of `bash -c '...'` is a
    segment of its own. raw comes from segments with no redirect targets, so
    only the word right after a redirect operator counts as a write, never a run.
    """
    words = command_words(raw)
    args = raw[len(raw) - len(words) :]
    if words and words[0] in SHELLS:
        args = args[1:]
        while args and args[0][:1] in {"-", "+"}:
            args = args[2:] if args[0] in SHELL_OPTS_WITH_VALUE else args[1:]
    script = args[0] if args else ""
    if Path(script).name in CODEX_SCRIPTS:
        block("Codex does not run on b3, so the Codex scripts are refused")


def check_whole(command: str, cwd: Path, agent: str | None, home: Path | None) -> None:
    """The rules on the whole command: text, redirects, paths and Codex runs."""
    check_text(command, agent)
    if agent is not None and CAL_STEP.search(command):
        block("only the lead runs cal-step.sh")
    redirects = redirect_paths(command, cwd)
    check_pinned([str(p) for p in redirects], cwd)
    if home is not None:
        check_inside(redirects, home, "a redirect to")
    check_named_paths(command, cwd, agent)
    for raw in segments(command, keep_targets=False):
        check_codex_script(raw)


def check_bash(
    command: str, cwd: Path, agent: str | None, home: Path | None = None
) -> None:
    check_whole(command, cwd, agent, home)
    for raw in segments(command):
        if any(SECRET_NAME.search(tok) for tok in raw):
            block("commands may not name .env, .envrc or .databrickscfg files")
        words = command_words(raw)
        check_env_dump(raw, words)
        check_git_env(raw, words)
        if not words:
            continue
        if words[0] in CD_WORDS and len(words) > 1:
            cwd = resolve(cwd, words[1])
            if home is not None:
                check_inside([cwd], home, "cd to")
            continue
        check_uv(raw, cwd)
        if words[0] == "rm":
            check_rm(raw, words, cwd, agent, home)
        if home is not None:
            check_home_segment(raw, words, cwd, home)
        if agent == "reviewer":
            check_reviewer(command_words(raw, keep_uv=True), cwd)
        check_segment(words, cwd, agent, raw)


def check_paths(
    tool: str,
    tool_input: dict[str, object],
    cwd: Path,
    agent: str | None,
    home: Path | None = None,
) -> None:
    """File tools: the text rules, the author roots and a subagent's home."""
    paths = [str(tool_input[k]) for k in PATH_KEYS if tool_input.get(k)]
    pattern = [str(tool_input.get("pattern", ""))] if tool == "Glob" else []
    fence = not b2_reads(tool, tool_input, cwd, agent)
    check_text(" ".join(paths + pattern), agent, fence)
    if tool in {"Grep", "Glob"}:
        root = search_root(tool, tool_input, cwd)
        if fence and any(in_tree_ci(r, root) or in_tree_ci(root, r) for r in B2_ROOTS):
            block("B3 sessions may not use the B2 folders")
        if in_tree_ci(RUNS_LOCAL, root) or in_tree_ci(root, RUNS_LOCAL):
            block("searches may not reach the main checkout's runs-local/")
    for value in paths:
        check_path(normal(cwd, value), agent, fence)
    if tool in WRITE_TOOLS:
        check_file_writes(tool, [normal(cwd, v) for v in paths], home)
    if agent not in AUTHORS:
        return
    for value in paths or [str(cwd)]:
        if not author_allowed(normal(cwd, value), agent):
            block(confined(agent))


def check_file_writes(tool: str, paths: list[Path], home: Path | None) -> None:
    """A file tool write: no pinned file, and a subagent stays in its home."""
    for path in paths:
        check_pinned_edit(path)
    if home is not None:
        check_inside(paths, home, f"{tool} of")


def search_root(tool: str, tool_input: dict[str, object], cwd: Path) -> Path:
    """The folder a Grep or Glob call searches: its path, else the cwd.

    A Glob searches from its pattern's part before the first glob, joined to
    the path, so an absolute pattern or a `..` in it moves the root.
    """
    base = normal(cwd, str(tool_input.get("path") or cwd))
    pattern = str(tool_input.get("pattern", ""))
    if tool == "Glob":
        base = fixed_prefix(normal(base, pattern))
    return base


def agent_of(data: dict[str, object]) -> str | None:
    """None for the lead, else the agent type, which must be a project type."""
    agent_id, agent = data.get("agent_id"), data.get("agent_type")
    if agent_id is None and agent is None:
        return None
    if not isinstance(agent, str) or agent not in AGENT_TYPES:
        block(f"agent type {agent!r} is not one of {', '.join(sorted(AGENT_TYPES))}")
    return agent


def check_own_tree(agent: str | None, agent_id: object, cwd: Path) -> Path | None:
    """A builder's or reviewer's own worktree, which must hold its cwd.

    None for every other caller, whose calls have no home to stay in.
    """
    if agent not in ISOLATED:
        return None
    if not isinstance(agent_id, str) or not AGENT_ID.fullmatch(agent_id):
        block(f"{agent} needs an agent id that matches {AGENT_ID.pattern}")
    if not in_tree(Path(os.path.normpath(cwd)), WP / f"agent-{agent_id}"):
        block(
            f"a {agent} works only in its own worktree {WP}/agent-{agent_id}, "
            "which `isolation: worktree` makes"
        )
    return WP / f"agent-{agent_id}"


def main() -> None:
    data = json.load(sys.stdin)
    if not isinstance(data, dict):
        block("the hook input is not a JSON object")
    agent = agent_of(data)
    tool_input = data.get("tool_input") or {}
    cwd = Path(data.get("cwd") or ".")
    home = check_own_tree(agent, data.get("agent_id"), cwd)
    if data.get("tool_name") == "Bash":
        check_bash(str(tool_input.get("command", "")), cwd, agent, home)
    else:
        check_paths(str(data.get("tool_name")), tool_input, cwd, agent, home)
