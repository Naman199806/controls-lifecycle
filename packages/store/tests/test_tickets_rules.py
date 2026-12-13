"""Ticket rules without a database (brief 195). The same rules run in the web demo (features/tickets/logic.ts)."""
from datetime import datetime, timedelta, timezone

import pytest

from store import tickets as t
from store.errors import StoreInvalidInput, StoreInvalidTransition

TID = "11111111-1111-1111-1111-111111111111"
OTHER = "22222222-2222-2222-2222-222222222222"


def code(exc) -> str:
    return exc.value.details["ticket_code"]


def test_waiting_needs_one_reason():
    with pytest.raises(StoreInvalidInput) as e:
        t.check_move(TID, "new", "waiting")
    assert code(e) == t.WAIT_REASON_REQUIRED
    assert t.check_move(TID, "new", "waiting", wait_reason="vendor") == ("vendor", None, None)
    assert t.check_move(TID, "waiting", "waiting", current_wait_reason="parts") == ("parts", None, None)   # keeps what it has
    with pytest.raises(StoreInvalidInput):
        t.check_move(TID, "new", "waiting", wait_reason="weather")


def test_done_is_fixed_unless_said_otherwise_and_a_duplicate_names_its_original():
    assert t.check_move(TID, "in_progress", "done") == (None, "fixed", None)
    assert t.check_move(TID, "in_progress", "done", close_reason="not_a_problem") == (None, "not_a_problem", None)
    with pytest.raises(StoreInvalidInput) as e:
        t.check_move(TID, "new", "done", close_reason="duplicate")
    assert code(e) == t.DUPLICATE_TARGET_REQUIRED
    with pytest.raises(StoreInvalidInput) as e:
        t.check_move(TID, "new", "done", close_reason="duplicate", duplicate_of=TID)
    assert code(e) == t.DUPLICATE_OF_SELF
    assert t.check_move(TID, "new", "done", close_reason="duplicate", duplicate_of=OTHER) == (None, "duplicate", OTHER)
    with pytest.raises(StoreInvalidInput) as e:
        t.check_move(TID, "new", "done", close_reason="whatever")
    assert code(e) == t.CLOSE_REASON_UNKNOWN


def test_verified_only_follows_done():
    with pytest.raises(StoreInvalidTransition) as e:
        t.check_move(TID, "in_progress", "verified")
    assert code(e) == t.VERIFY_NEEDS_DONE
    assert t.check_move(TID, "done", "verified") == (None, None, None)
    with pytest.raises(StoreInvalidInput):
        t.check_move(TID, "new", "finished")


def test_assignment_moves_new_and_todo_only():
    assert t.status_after_assignment("new", 1) == "todo"
    assert t.status_after_assignment("todo", 0) == "new"
    assert t.status_after_assignment("in_progress", 0) == "in_progress"
    assert t.status_after_assignment("waiting", 2) == "waiting"
    assert t.status_after_assignment("done", 1) == "done"


def test_comment_is_deleted_inside_15_minutes_and_struck_after():
    at = datetime(2026, 12, 12, 9, tzinfo=timezone.utc)
    assert t.comment_removal(at, at + timedelta(minutes=14, seconds=59)) == "delete"
    assert t.comment_removal(at, at + timedelta(minutes=15)) == "delete"
    assert t.comment_removal(at, at + timedelta(minutes=15, seconds=1)) == "strike"


def test_labels_are_clean_unique_and_capped():
    assert t.clean_labels([" Safety ", "safety", "PM", ""]) == ["safety", "pm"]
    assert len(t.clean_labels([f"l{i}" for i in range(30)])) == t.MAX_LABELS


def test_mentions_match_whole_names_longest_first():
    names = ["Ann", "Ann Lee", "Maria Gomez"]
    assert t.mention_names("ping @Ann Lee and @Maria Gomez.", names) == ["Ann Lee", "Maria Gomez"]
    assert t.mention_names("hi @Anna", names) == []
    assert t.mention_names("no mentions here", names) == []
    assert t.mention_names("@maria gomez", names) == ["Maria Gomez"]


def test_the_limits_match_the_database():
    assert t.MAX_FILE_BYTES == 26214400
