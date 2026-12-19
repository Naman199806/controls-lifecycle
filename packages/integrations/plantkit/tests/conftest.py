import asyncio

import pytest


def run(coro, timeout: float = 60.0):
    """Run a coroutine to completion with a hard timeout so a hung OPC UA call fails the test instead of CI."""
    return asyncio.run(asyncio.wait_for(coro, timeout))


@pytest.fixture
def certs(tmp_path):
    from rig import make_cert
    return {
        "server": make_cert(tmp_path, "server", "urn:synthetic:plant-rig", True),
        "client": make_cert(tmp_path, "client", "urn:synthetic:kit", False),
        "client2": make_cert(tmp_path, "client2", "urn:synthetic:kit2", False),
        "server2": make_cert(tmp_path, "server2", "urn:synthetic:plant-rig", True),
    }
