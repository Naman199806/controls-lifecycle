"""The plant PC: the collector as its own program, run from the source tree with a hand-written config, reaching the API
through the firewall that re-signs HTTPS. (The Windows installer, `configure` and the service are the other job of the
rehearsal: they only exist on Windows.) Sample data only."""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path
from typing import Optional

import net

HOST = "api.collector.test"


class Firewall:
    """HTTPS in front of the local API, and the inspecting proxy every connection of the plant PC goes through."""

    def __init__(self, work: Path, api_port: int, https_port: int = 8443, proxy_port: int = 8899) -> None:
        self.cloud = net.Cloud()
        self.ca = net.Authority("Racklore rehearsal firewall CA", work / "certs")
        server_ca = net.Authority("Racklore rehearsal server CA", work / "certs")
        self.cloud.tls_front(server_ca.leaf(HOST), api_port, port=https_port)
        leaves: dict[str, net.Leaf] = {}
        self.cloud.inspecting_proxy(lambda h: leaves.setdefault(h, self.ca.leaf(h)),
                                    lambda h, p: ("127.0.0.1", https_port), server_ca.cert_file, port=proxy_port)
        self.api_url = f"https://{HOST}:{https_port}"
        self.proxy_url = f"http://127.0.0.1:{proxy_port}"

    def close(self) -> None:
        self.cloud.close()


class CollectorPC:
    def __init__(self, work: Path, firewall: Firewall, key: str) -> None:
        self.folder = work / "plant-pc"
        self.folder.mkdir(parents=True, exist_ok=True)
        self.config = self.folder / "collector.toml"
        self.config.write_text(
            f'api_url = "{firewall.api_url}"\napi_key_env = "COLLECTOR_API_KEY"\nfolders = []\n'
            f'state_dir = "state"\nproxy = "{firewall.proxy_url}"\n', encoding="utf-8")
        self.env = {**os.environ, "COLLECTOR_API_KEY": key, "SSL_CERT_FILE": str(firewall.ca.cert_file)}
        for k in ("HTTP_PROXY", "HTTPS_PROXY", "NO_PROXY", "http_proxy", "https_proxy", "no_proxy"):
            self.env.pop(k, None)
        self.log = self.folder / "collector.log"
        self._proc: Optional[subprocess.Popen] = None

    def command(self, *args: str, timeout: float = 180) -> tuple[int, str]:
        """`collector <args>`, as typed on the PC."""
        r = subprocess.run([sys.executable, "-c", "from collector.service import main; raise SystemExit(main())", *args,
                            "--config", str(self.config)], env=self.env, capture_output=True, text=True,
                           timeout=timeout)
        return r.returncode, r.stdout + r.stderr

    def start(self) -> None:
        out = open(self.log, "a", encoding="utf-8")
        self._proc = subprocess.Popen([sys.executable, "-c",
                                       "from collector.service import main; raise SystemExit(main())", "run",
                                       "--config", str(self.config)], env=self.env, stdout=out,
                                      stderr=subprocess.STDOUT)

    def alive(self) -> bool:
        return self._proc is not None and self._proc.poll() is None

    def stop(self) -> None:
        if self._proc is not None and self._proc.poll() is None:
            self._proc.terminate()
            try:
                self._proc.wait(30)
            except subprocess.TimeoutExpired:
                self._proc.kill()
                self._proc.wait(30)

    def tail(self, chars: int = 4000) -> str:
        return self.log.read_text(encoding="utf-8", errors="replace")[-chars:] if self.log.exists() else ""


__all__ = ["CollectorPC", "Firewall", "HOST"]
