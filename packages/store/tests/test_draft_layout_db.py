"""Draft layout repository (brief 343) against a real Postgres with RLS. Skipped without a database."""
from __future__ import annotations

import uuid

import pytest

from store import draft_layout as repo
from store import layout, lines, machines, plants
from store.errors import StoreInvalidInput, StoreInvalidTransition, StoreNotFound

DRAWING = layout.Drawing(width_mm=9000, depth_mm=9000)


def line(s):
    plant = plants.create(s, f"Draft plant {uuid.uuid4().hex[:6]}")
    return plant, lines.create(s, plant.id, "Line 1")


def made(s, line_id):
    return repo.create(s, line_id, DRAWING, order=[], sizes=[], fallback_name="lee@example.com")


def test_a_draft_is_not_to_scale_until_a_person_confirms(a):
    with a() as s:
        plant, ln = line(s)
        m = machines.create(s, ln.id, "Filler")
        assert [x.id for x in repo.machines(s, ln.id)] == [m.id] and repo.station_order(s, ln.id) == []
        before = repo.status(s, ln.id)
        assert before.can_draft and not before.has_drawing and not before.newest_not_to_scale
        with pytest.raises(StoreNotFound):
            repo.confirm(s, ln.id, fallback_name=None)

        v = made(s, ln.id)
        now = repo.status(s, ln.id)
        assert now.newest_not_to_scale and not now.published_not_to_scale and now.can_draft
        assert now.state.made_by_name == "lee@example.com" and repo.lines_not_to_scale(s, plant.id) == [ln.id]
        layout.publish(s, ln.id, v)
        assert repo.status(s, ln.id).published_not_to_scale

        repo.confirm(s, ln.id, fallback_name="lee@example.com")
        done = repo.status(s, ln.id)
        assert not done.published_not_to_scale and done.state.confirmed_at and not done.can_draft
        with pytest.raises(StoreInvalidTransition):
            made(s, ln.id)


def test_a_floor_plan_ends_the_marking_once_published_and_an_old_draft_brings_it_back(a):
    with a() as s:
        _, ln = line(s)
        first = made(s, ln.id)
        layout.publish(s, ln.id, first)
        with pytest.raises(StoreInvalidInput):
            repo.replaced(s, ln.id, first)
        with pytest.raises(StoreNotFound):
            repo.replaced(s, ln.id, 99)
        plan = layout.save_draft(s, ln.id, DRAWING).info.version
        repo.replaced(s, ln.id, plan)
        now = repo.status(s, ln.id)
        assert now.published_not_to_scale and not now.newest_not_to_scale and not now.can_draft
        layout.publish(s, ln.id, plan)
        assert not repo.status(s, ln.id).published_not_to_scale
        again = layout.restore(s, ln.id, first).info.version
        layout.publish(s, ln.id, again)
        assert repo.status(s, ln.id).published_not_to_scale


def test_another_tenant_sees_nothing(a, b):
    with a() as s:
        plant, ln = line(s)
        made(s, ln.id)
    with b() as s:
        for call in (lambda: repo.status(s, ln.id), lambda: repo.machines(s, ln.id),
                     lambda: repo.lines_not_to_scale(s, plant.id), lambda: made(s, ln.id)):
            with pytest.raises(StoreNotFound):
                call()


def test_confirming_a_draft_ends_its_guessed_sizes(a):
    """Brief 352: the rule's sizes are guesses; a person confirming the draft confirms them."""
    with a() as s:
        _, ln = line(s)
        m = machines.create(s, ln.id, "Filler")
        item = layout.Item(uuid.uuid4(), "machine", [[0, 0], [2000, 0], [2000, 2000], [0, 2000]], m.id, "Filler", size_source="guess")
        drawing = layout.Drawing(width_mm=9000, depth_mm=9000, items=[item])
        repo.create(s, ln.id, drawing, order=[], sizes=[], fallback_name=None)
        repo.confirm(s, ln.id, fallback_name=None)
        assert layout.get(s, ln.id, 1).drawing.items[0].size_source == "confirmed"
