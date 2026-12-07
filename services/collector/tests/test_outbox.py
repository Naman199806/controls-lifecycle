from collector.outbox import Outbox, backoff_seconds


def test_dedupe_by_sha(tmp_path):
    ob = Outbox(tmp_path / "q.sqlite3")
    assert ob.add("a" * 64, "x.L5X", 1, now=0) is True
    assert ob.add("a" * 64, "copy-of-x.L5X", 1, now=1) is False
    assert ob.seen("a" * 64) and ob.counts() == {"pending": 1}


def test_backoff_doubles_and_caps():
    assert [backoff_seconds(n) for n in (1, 2, 3, 4)] == [5, 10, 20, 40]
    assert backoff_seconds(30) == 900


def test_retry_later_hides_item_until_due(tmp_path):
    ob = Outbox(tmp_path / "q.sqlite3")
    ob.add("b" * 64, "x", 1, now=0)
    nxt = ob.retry_later("b" * 64, "down", now=100)
    assert nxt == 105
    assert ob.due(104) == []
    [item] = ob.due(105)
    assert item.attempts == 1 and item.last_error == "down"


def test_queue_survives_restart(tmp_path):
    p = tmp_path / "q.sqlite3"
    ob = Outbox(p)
    ob.add("c" * 64, "x", 1, now=0)
    ob.mark("c" * 64, "uploaded", job_id="j1", now=1)
    ob.close()
    ob2 = Outbox(p)
    [item] = ob2.in_state("uploaded")
    assert item.job_id == "j1"
