"""Brief 237's pure rules: mention dedupe and when bulk undo leaves a ticket alone."""
from __future__ import annotations

from uuid import uuid4

from store.ticket_views import changed_since, mention_targets


def test_a_mention_tells_each_person_once_and_never_the_author():
    me, wes, lena, stranger = uuid4(), uuid4(), uuid4(), uuid4()
    members = {me, wes, lena}
    assert mention_targets(me, [wes, wes, me, lena, stranger], members, False, set()) == [wes, lena]
    assert mention_targets(me, [wes, lena], members, True, {lena}) == [lena]


def test_undo_leaves_a_ticket_changed_since():
    after = {"assignees": [["a", "A"]], "labels": ["pm", "safety"], "due_on": "2026-12-20", "status": "done"}
    assert not changed_since("label", after, {**after, "labels": ["safety", "pm"]})
    assert changed_since("label", after, {**after, "labels": ["pm"]})
    assert changed_since("assign", after, {**after, "assignees": []})
    assert not changed_since("due", after, {**after, "status": "new"})
    assert changed_since("status", after, {**after, "status": "in_progress"})
