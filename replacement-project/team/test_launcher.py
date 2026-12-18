"""Offline CLI tests. The only executable on the test PATH is a fake Codex."""

import re
import shutil
import subprocess  # noqa: TID251 - standalone CLI test
import sys
import tempfile
import tomllib
import unittest
from pathlib import Path
from uuid import uuid4

PLAN = Path(__file__).resolve().parent.parent
STUB = """
import json, os, sys, time, uuid
from pathlib import Path

if sys.argv[1] == 'queue':
    if os.environ.get('QUEUE_FAIL'):
        sys.exit(2)
    with Path('queued').open('a') as out:
        out.write(json.dumps(sys.argv[2:]) + '\\n')
    sys.exit(0)
if 'exec' not in sys.argv:
    Path('lead').write_text(sys.argv[-1])
    sys.exit(0)
report = Path(sys.argv[sys.argv.index('--output-last-message') + 1])
task = report.stem
if '--json' in sys.argv:
    print(json.dumps(dict(type='thread.started', thread_id=str(uuid.uuid4()))),
          flush=True)
Path(task + '.started').write_text(repr(sys.argv) + '\\n' + sys.stdin.read())
deadline = time.monotonic() + 6
while len(list(Path.cwd().glob('*.started'))) < int(os.environ.get('BARRIER', 1)):
    if time.monotonic() > deadline:
        sys.exit(8)
    time.sleep(0.03)
if task == os.environ.get('FAIL_TASK'):
    sys.exit(9)
if task != os.environ.get('EMPTY_TASK'):
    report.write_text(os.environ.get('RESULT', 'READY_FOR_REVIEW') +
                      '\\nfake evidence')
"""


class LauncherTest(unittest.TestCase):
    def setUp(self) -> None:
        temp = tempfile.TemporaryDirectory(prefix="team test ")
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.plan = self.root / PLAN.name
        self.plan.mkdir()
        (self.root / "src/pharma_eval").mkdir(parents=True)
        (self.root / "pyproject.toml").touch()
        shutil.copytree(
            PLAN / "team",
            self.plan / "team",
            ignore=shutil.ignore_patterns("threads.local.toml"),
        )
        self.contacts = self.plan / "team/threads.local.toml"
        self.threads = {name: str(uuid4()) for name in ("opopo", "dbx", "snow", "xol")}
        self.contacts.write_text(
            "[threads]\n"
            + "".join(f'{name} = "{thread}"\n' for name, thread in self.threads.items())
        )
        self.script = self.plan / "start-agent-team"
        shutil.copy(PLAN / self.script.name, self.script)
        self.tracker = self.plan / "03-delivery-plan.md"
        shutil.copy(PLAN / self.tracker.name, self.tracker)
        # Simulate a fresh project regardless of real delivery progress.
        self.tracker.write_text(
            re.sub(r"\d+% \|$", "0% |", self.tracker.read_text(), flags=re.M)
        )
        fake = self.root / "codex"
        fake.write_text(f"#!{sys.executable}\n{STUB}")
        fake.chmod(0o700)

    def launch(self, *args: str, ok: bool = True, **env: str) -> str:
        result = subprocess.run(  # noqa: S603 - local copy and stub only
            [sys.executable, str(self.script), *args],
            cwd=self.plan,
            env={"PATH": str(self.root), "TMPDIR": str(self.root), **env},
            capture_output=True,
            text=True,
            timeout=15,
            check=False,
        )
        output = result.stdout + result.stderr
        self.assertEqual(result.returncode == 0, ok, output)
        return output

    def test_preview_covers_entire_plan(self) -> None:
        roster = tomllib.loads((self.plan / "team/roster.toml").read_text())
        tasks = []
        for phase, waves in roster["waves"].items():
            for wave, expected in enumerate(waves, 1):
                result = self.launch("--phase", phase, "--wave", str(wave), "--dry-run")
                self.assertEqual(re.findall(r"Assignment (\d[A-Z]),", result), expected)
                self.assertIn("--sandbox read-only", result)
                for task in expected:
                    lane = roster["assignments"][task][0]
                    self.assertIn(f"{task}  {lane}  gpt-6.2-sol  ", result)
                tasks.extend(expected)
            self.assertIn(
                f"{phase}R  reviewer  gpt-6.2-sol  ",
                self.launch("--review", "--phase", phase, "--dry-run"),
            )
        self.assertCountEqual(tasks, roster["assignments"].keys())
        self.assertFalse(list(self.root.glob("*.started")))
        self.assertFalse((self.root / "queued").exists())

    def test_opopo_and_peer_routing(self) -> None:
        self.launch("--work", BARRIER="3", CODEX_THREAD_ID="unrelated")
        (folder,) = self.root.glob("pharma-team-*")
        for task in ("0A", "0B", "0C"):
            prompt = (self.root / f"{task}.started").read_text()
            for name, thread in self.threads.items():
                self.assertIn(f"{name} = {thread}", prompt)
            self.assertIn("Ask the affected peer first", prompt)
            self.assertIn("You are a batch worker", prompt)
            self.assertIn("Do not run codex queue", prompt)
            self.assertIn("notify opopo immediately", prompt)
            self.assertIn(str(folder), prompt)
            self.assertTrue((folder / f"{task}.thread").read_text().strip())
        queued = (self.root / "queued").read_text()
        self.assertEqual(queued.count(self.threads["opopo"]), 4)
        self.assertEqual(queued.count("Launched 0A, 0B, 0C"), 1)
        self.assertIn("0B READY_FOR_REVIEW", queued)
        self.assertNotIn("fake evidence", queued)
        self.assertNotIn("unrelated", queued)

    def test_queue_failure_preserves_local_handoff(self) -> None:
        output = self.launch("--sdk", QUEUE_FAIL="1", RESULT="BLOCKED")
        self.assertIn("could not queue", output)
        (folder,) = self.root.glob("pharma-team-*")
        self.assertIn("BLOCKED", (folder / "SDK.md").read_text())
        self.assertIn("SDK BLOCKED", (folder / "undelivered.txt").read_text())

    def test_invalid_thread_fails_before_running(self) -> None:
        content = self.contacts.read_text()
        for bad in ("opopo", self.threads["dbx"]):
            self.contacts.write_text(content.replace(self.threads["opopo"], bad))
            self.assertIn("thread", self.launch(ok=False))
        self.assertFalse(list(self.root.glob("*.started")))
        self.assertFalse((self.root / "queued").exists())

    def test_clean_checkout_can_only_preview(self) -> None:
        self.contacts.unlink()
        roster = tomllib.loads((self.plan / "team/roster.toml").read_text())
        self.assertNotIn("threads", roster)
        for args in ((), ("--work",), ("--lead",), ("--sdk",), ("--review",)):
            self.assertIn("opopo = <opopo-thread-id>", self.launch(*args, "--dry-run"))
            self.assertIn("threads.local.toml", self.launch(*args, ok=False))
        self.assertFalse((self.root / "lead").exists())
        self.assertFalse(list(self.root.glob("*.started")))
        self.assertFalse((self.root / "queued").exists())

    def test_concurrent_builders_and_model_flags(self) -> None:
        tracker = self.tracker.read_text()
        self.tracker.write_text(
            re.sub(r"^(\| 0[ABC] · .*?) 0% \|$", r"\1 50% |", tracker, flags=re.M)
        )
        result = self.launch(
            "--work",
            "--wave",
            "2",
            "--model",
            "gpt-6.2-sol",
            "--agent-model",
            "B=gpt-6.3-astra",
            BARRIER="2",
        )
        for task in ("0D", "0E"):
            command = (self.root / (task + ".started")).read_text()
            model = "gpt-6.3-astra" if task == "0E" else "gpt-6.2-sol"
            self.assertIn(f"'--model', '{model}'", command)
            self.assertIn("'--sandbox', 'workspace-write'", command)
            self.assertIn("pharma-parallel-delivery", command)
            self.assertIn(task + " exit 0", result)

    def test_models_reject_ineligible_overrides(self) -> None:
        for args in (
            ("--model", "gpt-6-luna"),
            ("--review", "--model", "gpt-6.3-astra"),
            ("--lead", "--model", "gpt-6.3-astra"),
            ("--sdk", "--model", "gpt-6.3-astra"),
            ("--agent-model", "C=gpt-6.3-astra"),
            ("--wave", "2", "--lane", "B", "--model", "gpt-6.3-astra"),
        ):
            with self.subTest(args=args):
                self.assertIn(
                    "is not eligible", self.launch(*args, "--dry-run", ok=False)
                )
        for mode, lane in (("--lead", "lead"), ("--sdk", "SDK")):
            self.assertIn(f"  {lane}  gpt-6.2-sol  ", self.launch(mode, "--dry-run"))

    def test_reserve_specialist_tasks_for_existing_threads(self) -> None:
        self.tracker.write_text(
            re.sub(
                r"^(\| [01][A-Z] · .*?) 0% \|$",
                r"\1 100% |",
                self.tracker.read_text(),
                flags=re.M,
            )
        )
        result = self.launch("--phase", "2", "--work", "--dry-run")
        self.assertIn("Assignment 2B,", result)
        self.assertNotIn("Assignment 2A,", result)
        self.assertNotIn("Assignment 2C,", result)
        self.assertIn("2A reserved for snow", result)
        self.assertIn("2C reserved for dbx", result)
        self.launch("--phase", "2", "--work", "--lane", "A", ok=False)

    def test_select_only_unassigned_lanes(self) -> None:
        self.launch("--phase", "2", "--lane", "B")
        self.assertEqual([p.stem for p in self.root.glob("*.started")], ["2B"])
        self.launch("--wave", "2", "--lane", "C", ok=False)
        self.launch("--review", "--lane", "B", ok=False)
        self.launch("--work", "--phase", "2", "--lane", "B", ok=False)
        self.launch("--lane", "A", "--lane", "B", "--work", BARRIER="3")
        self.assertTrue((self.root / "0A.started").exists())
        self.assertTrue((self.root / "0B.started").exists())
        self.assertFalse((self.root / "0C.started").exists())

    def test_gates_and_skips(self) -> None:
        self.assertIn("Predecessor", self.launch("--work", "--phase", "1", ok=False))
        self.assertIn("Earlier wave", self.launch("--work", "--wave", "2", ok=False))
        self.tracker.write_text(self.tracker.read_text().replace("0% |", "50% |", 1))
        self.assertNotIn("0A  A", self.launch("--work", "--dry-run"))
        self.tracker.write_text(
            self.tracker.read_text().replace("| 0% |", "| 50% |", 2)
        )
        self.assertIn("0E  B", self.launch("--work", "--wave", "2", "--dry-run"))

    def test_read_only_roles(self) -> None:
        self.launch("--sdk")
        self.launch("--review")
        self.launch("--lead")
        for task, skill in (("SDK", "sdk-audit"), ("0R", "benchmark-review")):
            prompt = (self.root / (task + ".started")).read_text()
            self.assertIn("pharma-" + skill, prompt)
            self.assertIn("'--sandbox', 'read-only'", prompt)
        lead = (self.root / "lead").read_text()
        self.assertIn("wait for explicit", lead)
        self.assertIn("acknowledge assignments directly", lead)
        self.assertNotIn("You are a batch worker", lead)

    def test_bad_arguments_and_tracker(self) -> None:
        for args in (
            ("--work", "--phase", "6"),
            ("--work", "--review"),
            ("--work", "--sdk"),
            ("--agent-model", "A=bad id"),
            ("--agent-model", "Z=no"),
            ("--agent-model", "B=x", "--agent-model", "B=y"),
            ("--phase", "2", "--wave", "2"),
        ):
            self.launch(*args, ok=False)
        self.tracker.write_text(self.tracker.read_text().replace("0A ·", "0Z ·"))
        self.assertIn("disagree", self.launch(ok=False))
        self.assertFalse(list(self.root.glob("*.started")))

    def test_failure_and_missing_report(self) -> None:
        output = self.launch(ok=False, FAIL_TASK="0A", EMPTY_TASK="0B")
        self.assertIn("0A exit 9", output)
        self.assertIn("0B: missing final report", output)
        self.assertIn("0C exit 0", output)
        queued = (self.root / "queued").read_text()
        self.assertIn("0A FAILED", queued)
        self.assertIn("0B FAILED", queued)
