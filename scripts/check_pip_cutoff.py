"""Check the active pip policy against a local package index with known upload times."""

import json
import os
import subprocess
import sys
from datetime import UTC, datetime, timedelta
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread


class PackageIndex(BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        if self.path != "/cutoff-probe/":
            self.send_error(404)
            return
        files = []
        for version, hours in [("1.0", 169), ("2.0", 167)]:
            filename = f"cutoff_probe-{version}-py3-none-any.whl"
            uploaded = datetime.now(UTC) - timedelta(hours=hours)
            files.append({"filename": filename, "url": filename, "upload-time": uploaded.isoformat(), "hashes": {}})
        self.send_response(200)
        self.send_header("Content-Type", "application/vnd.pypi.simple.v1+json")
        self.end_headers()
        self.wfile.write(json.dumps({"meta": {"api-version": "1.1"}, "name": "cutoff-probe", "files": files}).encode())


def check(index_url: str, build: bool) -> None:
    env = dict(
        os.environ,
        PIP_INDEX_URL=index_url,
        PIP_EXTRA_INDEX_URL="",
        PIP_CONFIG_FILE=os.devnull,
        PIP_DISABLE_PIP_VERSION_CHECK="1",
        NO_PROXY="127.0.0.1",
    )
    env.pop("PIP_PROXY", None)
    pip = [sys.executable, "-m", "pip"]
    versions = subprocess.check_output(  # noqa: S603
        [*pip, "index", "versions", "cutoff-probe", "--json"], env=env, text=True
    )
    if json.loads(versions)["versions"] != ["1.0"]:
        raise SystemExit(f"Expected only the 169-hour-old wheel, got {versions}")

    # The isolated installer must reject the 167-hour-old build requirement before downloading it.
    with TemporaryDirectory() as tmp:
        Path(tmp, "pyproject.toml").write_text(
            '[build-system]\nrequires = ["cutoff-probe==2.0"]\nbuild-backend = "probe"\n', encoding="utf-8"
        )
        cmd = [sys.executable, "-m", "build", "--wheel"] if build else [*pip, "install", "--dry-run", "."]
        result = subprocess.run(cmd, cwd=tmp, env=env, capture_output=True, text=True, check=False)  # noqa: S603
        output = result.stdout + result.stderr
        if not result.returncode or "cutoff-probe==2.0" not in output or "(from versions: 1.0)" not in output:
            raise SystemExit(f"Unexpected result from isolated build:\n{output}")
    print("Seven-day cutoff verified for pip and isolated build requirements.")


if __name__ == "__main__":
    with HTTPServer(("127.0.0.1", 0), PackageIndex) as server:
        Thread(target=server.serve_forever, daemon=True).start()
        try:
            check(f"http://127.0.0.1:{server.server_port}", "--build" in sys.argv)
        finally:
            server.shutdown()
