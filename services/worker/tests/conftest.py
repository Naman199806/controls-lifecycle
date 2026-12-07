import json
import logging
import os
from pathlib import Path

os.environ["CELERY_EAGER"] = "1"
os.environ["WORKER_BACKOFF_BASE"] = "0"
os.environ.pop("REDIS_URL", None)

import pytest

from worker import deps
from worker.app import app
from jobqueue.documents import LocalDocumentStore
from worker.logs import JsonFormatter, logger
from jobqueue.status import MemoryJobStore, set_store

app.conf.task_always_eager = True
app.conf.task_eager_propagates = False

PARSER_FIXTURES = Path(__file__).resolve().parents[3] / "packages" / "parser" / "tests" / "fixtures"
TENANT = "t1"


@pytest.fixture
def docroot(tmp_path):
    (tmp_path / TENANT).mkdir()
    return tmp_path


@pytest.fixture(autouse=True)
def wiring(docroot):
    store = MemoryJobStore()
    set_store(store)
    from jobqueue import set_dispatcher
    from worker.local import dispatch
    set_dispatcher(dispatch)
    deps.configure(documents=LocalDocumentStore(docroot))
    yield store
    deps.configure()
    set_store(None)


@pytest.fixture
def put_doc(docroot):
    def _put(name: str, data: bytes):
        (docroot / TENANT / name).write_bytes(data)
        return name
    return _put


@pytest.fixture
def logs():
    class Cap(logging.Handler):
        def __init__(self):
            super().__init__()
            self.setFormatter(JsonFormatter())
            self.lines = []

        def emit(self, record):
            self.lines.append(json.loads(self.format(record)))

    h = Cap()
    logger.addHandler(h)
    logger.setLevel(logging.DEBUG)
    yield h.lines
    logger.removeHandler(h)
