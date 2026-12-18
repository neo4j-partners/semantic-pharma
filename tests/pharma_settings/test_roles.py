"""The Snowflake roles a persona may run as.

Acceptance rules: a persona runs as its own role name or as its own
PHARMA_Q1_ four-table reader role, spelled exactly in upper case. No admin
role and no other persona's role is ever one of them.
"""

from __future__ import annotations

import pytest

from pharma_settings.roles import Role, expected_run_roles


def test_a_persona_runs_as_its_name_or_its_q1_reader() -> None:
    assert expected_run_roles(Role.MARKET_ACCESS) == {
        "MARKET_ACCESS",
        "PHARMA_Q1_MARKET_ACCESS",
    }


@pytest.mark.parametrize("persona", list(Role))
@pytest.mark.parametrize(
    "role",
    [
        "ACCOUNTADMIN",
        "SYSADMIN",
        "SECURITYADMIN",
        "PUBLIC",
        "pharma_q1_market_access",
        "Pharma_Q1_Market_Access",
    ],
)
def test_no_admin_role_or_other_spelling_is_a_run_role(
    persona: Role, role: str
) -> None:
    assert role not in expected_run_roles(persona)


@pytest.mark.parametrize("persona", list(Role))
def test_no_other_persona_role_is_a_run_role(persona: Role) -> None:
    for other in Role:
        if other is not persona:
            assert not expected_run_roles(persona) & expected_run_roles(other)
