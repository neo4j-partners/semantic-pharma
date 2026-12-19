"""Offline checks of the PHARMA_OPS_SVC key script and its two SQL files.

The key script runs for real against a temporary key directory. The SQL files
go through the connector's own statement splitter, the way snow sql splits a
file, after the template variables are filled in by plain text replacement.
Nothing here reaches Snowflake.
"""

from __future__ import annotations

import io
import os
import stat
import subprocess  # noqa: TID251 - the test runs the key script itself
from dataclasses import dataclass
from pathlib import Path

import pytest
from cryptography.hazmat.primitives.asymmetric.rsa import RSAPrivateKey
from cryptography.hazmat.primitives.serialization import load_pem_private_key
from snowflake.connector.util_text import split_statements

from pharma_eval.warehouse.stage_b_snowflake import PublicKey

REPO = Path(__file__).resolve().parents[2]
SCRIPT = REPO / "scripts" / "live" / "make_ops_key.sh"
SETUP_SQL = REPO / "infra" / "snowflake" / "ops_setup.sql"
VERIFY_SQL = REPO / "infra" / "snowflake" / "ops_verify.sql"


@dataclass(frozen=True)
class Run:
    code: int
    stdout: str
    stderr: str


def _run(key_dir: Path | str) -> Run:
    env = {**os.environ, "PHARMA_OPS_KEY_DIR": str(key_dir)}
    done = subprocess.run(  # noqa: S603
        ["bash", str(SCRIPT)],  # noqa: S607
        env=env,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    return Run(done.returncode, done.stdout, done.stderr)


def _mode(path: Path) -> int:
    return stat.S_IMODE(path.stat().st_mode)


def test_makes_the_key_pair_with_the_q1_layout(tmp_path: Path) -> None:
    key_dir = tmp_path / "keys" / "pharma_ops_svc"

    run = _run(key_dir)

    assert run.code == 0, run.stderr
    private, public = key_dir / "rsa_key.p8", key_dir / "rsa_key.pub"
    assert (_mode(key_dir), _mode(private), _mode(public)) == (0o700, 0o600, 0o644)
    assert sorted(p.name for p in key_dir.iterdir()) == ["rsa_key.p8", "rsa_key.pub"]
    pem = private.read_bytes()
    assert pem.startswith(b"-----BEGIN PRIVATE KEY-----")
    key = load_pem_private_key(pem, password=None)
    assert isinstance(key, RSAPrivateKey)
    assert key.key_size == 2048


def test_prints_only_the_fingerprint_snowflake_shows(tmp_path: Path) -> None:
    key_dir = tmp_path / "pharma_ops_svc"

    run = _run(key_dir)

    assert run.code == 0, run.stderr
    public = PublicKey.read(key_dir / "rsa_key.pub")
    assert run.stdout == f"{public.fingerprint}\n"
    assert run.stderr == ""
    for part in (public.body[:40], "PRIVATE KEY", "PUBLIC KEY"):
        assert part not in run.stdout


@pytest.mark.parametrize("existing", ["rsa_key.p8", "rsa_key.pub"])
def test_refuses_to_overwrite_a_key(tmp_path: Path, existing: str) -> None:
    key_dir = tmp_path / "pharma_ops_svc"
    key_dir.mkdir(mode=0o700)
    (key_dir / existing).write_text("kept\n", encoding="ascii")

    run = _run(key_dir)

    assert run.code == 3
    assert run.stdout == ""
    assert "already exists" in run.stderr
    assert sorted(p.name for p in key_dir.iterdir()) == [existing]
    assert (key_dir / existing).read_text(encoding="ascii") == "kept\n"


def test_second_run_keeps_the_first_key(tmp_path: Path) -> None:
    key_dir = tmp_path / "pharma_ops_svc"
    first = _run(key_dir)
    before = (key_dir / "rsa_key.p8").read_bytes()

    second = _run(key_dir)

    assert (first.code, second.code) == (0, 3)
    assert (key_dir / "rsa_key.p8").read_bytes() == before
    assert sorted(p.name for p in key_dir.iterdir()) == ["rsa_key.p8", "rsa_key.pub"]


def test_refuses_a_directory_inside_the_checkout() -> None:
    inside = REPO / "runs-local" / "never-made-ops-key"

    run = _run(inside)

    assert run.code == 3
    assert "inside the checkout" in run.stderr
    assert not inside.exists()


def test_refuses_a_relative_directory() -> None:
    run = _run("relative/pharma_ops_svc")

    assert run.code == 3
    assert "absolute path" in run.stderr


def _statements(path: Path, variables: dict[str, str]) -> list[str]:
    text = path.read_text(encoding="utf-8")
    for name, value in variables.items():
        text = text.replace(f"<% {name} %>", value)
    assert "<%" not in text, "a template variable has no value"
    return [s for s, _ in split_statements(io.StringIO(text), remove_comments=True)]


def test_sql_files_hold_no_legacy_template_character() -> None:
    for path in (SETUP_SQL, VERIFY_SQL):
        text = path.read_text(encoding="utf-8")
        assert "&" not in text, path.name
        assert "{{" not in text, path.name


def test_setup_creates_the_service_user_with_one_role() -> None:
    statements = _statements(SETUP_SQL, {"pubkey": "MIIBIjANBgkqh"})

    assert [s.split(None, 2)[:2] for s in statements] == [
        ["USE", "ROLE"],
        ["CREATE", "USER"],
        ["ALTER", "USER"],
        ["USE", "ROLE"],
        ["GRANT", "ROLE"],
    ]
    use_useradmin, create, alter, use_securityadmin, grant = statements
    assert use_useradmin == "USE ROLE USERADMIN;"
    assert use_securityadmin == "USE ROLE SECURITYADMIN;"
    assert grant == "GRANT ROLE PHARMA_DEPLOYER TO USER PHARMA_OPS_SVC;"
    for statement in (create, alter):
        words = " ".join(statement.split())
        assert "TYPE = SERVICE" in words
        assert "DEFAULT_ROLE = PHARMA_DEPLOYER" in words
        assert "DEFAULT_SECONDARY_ROLES = ()" in words
        assert "RSA_PUBLIC_KEY = 'MIIBIjANBgkqh'" in words
        for absent in ("PASSWORD", "DEFAULT_WAREHOUSE", "OR REPLACE"):
            assert absent not in words
    assert create.startswith("CREATE USER IF NOT EXISTS PHARMA_OPS_SVC")


def test_verify_is_one_pipe_chain_with_every_named_check() -> None:
    statements = _statements(VERIFY_SQL, {"fp": "SHA256:abc="})

    assert len(statements) == 1
    (chain,) = statements
    parts = [" ".join(p.split()) for p in chain.split("->>")]
    assert parts[0] == "DESC USER PHARMA_OPS_SVC"
    assert parts[1] == "SHOW GRANTS TO USER PHARMA_OPS_SVC"
    assert "'key_fingerprint', 'SHA256:abc='" in parts[2]
    checks = [
        "type",
        "has_password",
        "has_rsa_public_key",
        "key_fingerprint",
        "default_role",
        "default_secondary_roles",
        "roles_held",
        "other_grants",
        "current_user",
        "current_role",
        "current_secondary_roles",
        "rsa_public_key_2",
        "has_pat",
        "default_warehouse",
    ]
    places = [parts[2].find(f"'{check}'") for check in checks]
    assert -1 not in places
    assert places == sorted(places)
    assert parts[2].count("UNION ALL") == len(checks) - 1 == 13
    assert "\"property\" = 'RSA_PUBLIC_KEY'" not in parts[2]
    assert "\"property\" = 'RSA_PUBLIC_KEY_2'" not in parts[2]
    assert "\"property\" = 'RSA_PUBLIC_KEY_2_FP'" in parts[2]
