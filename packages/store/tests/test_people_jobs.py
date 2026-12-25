"""Brief 330: job names and what each one sets up. Pure rules, no database."""
from __future__ import annotations

import pytest

from store.errors import StoreInvalidInput
from store import permissions, personas, tenants


def test_the_jobs():
    assert tenants.JOBS == ("operator", "technician", "supervisor", "engineer", "manager", "quality", "controls")


def test_every_job_maps_to_a_known_persona_and_line_roles():
    for job in tenants.JOBS:
        setup = tenants.job_setup(job)
        assert setup.persona in personas.PERSONAS
        assert setup.line_owner_role in personas.LINE_ROLES
        assert setup.line_member_role in ("owner", "engineer", "maintenance", "operator")
        assert setup.permission_role in permissions.ROLES


def test_operator_works_on_a_line_and_does_not_manage_it():
    setup = tenants.job_setup("operator")
    assert (setup.line_owner_role, setup.line_member_role) == ("member", "operator")


def test_unknown_job_is_refused():
    with pytest.raises(StoreInvalidInput):
        tenants.job_setup("boss")


def test_a_name_that_is_an_address_is_not_shown_to_members():
    assert tenants.visible_contact("sam@example.com", "sam@example.com", manager=False) == (None, None)
    assert tenants.visible_contact("Sam Ortiz", "sam@example.com", manager=False) == ("Sam Ortiz", None)
    assert tenants.visible_contact("Sam Ortiz", "sam@example.com", manager=True) == ("Sam Ortiz", "sam@example.com")
