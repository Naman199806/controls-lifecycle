"""Brief 345: the running collector filled its log with the OPC UA library's lines, one for every watch of every source
(half of the rehearsal's log), which hides the collector's own."""
from __future__ import annotations

import logging

from collector.service import main


def test_the_opc_ua_library_only_logs_problems(tmp_path):
    logging.getLogger("asyncua").setLevel(logging.NOTSET)
    main(["doctor", "--no-network", "--config", str(tmp_path / "none.toml")])
    assert logging.getLogger("asyncua").level == logging.WARNING
