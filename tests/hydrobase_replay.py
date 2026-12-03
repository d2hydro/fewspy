import argparse
import json
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timezone
from hashlib import sha256
from http.client import HTTPSConnection, parse_headers
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from io import BytesIO
from pathlib import Path
from threading import Thread
from urllib.parse import parse_qs, urlsplit

from config import FEWS_API_URL

REQUESTS = json.loads((Path(__file__).parent / "hydrobase" / "requests.json").read_text(encoding="utf-8"))
BASE_PATH = urlsplit(FEWS_API_URL).path
SNAPSHOT_INDEX = "manifest.jsonl"
REPRESENTATION_HEADERS = frozenset({"content-type", "content-encoding", "content-language", "content-disposition"})
RequestKey = tuple[str, str, tuple[tuple[str, tuple[str, ...]], ...]]


def request_key(method: str, target: str) -> RequestKey:
    parts = urlsplit(target)
    if not parts.query:
        return method, parts.path, ()
    query = parse_qs(parts.query, keep_blank_values=True, strict_parsing=True, errors="strict", max_num_fields=100)
    return method, parts.path, tuple(sorted((name, tuple(values)) for name, values in query.items()))


@dataclass(frozen=True)
class Response:
    status: int
    headers: tuple[tuple[str, str], ...]
    body: bytes


def load_snapshot(directory: Path) -> dict[RequestKey, Response]:
    records = {}
    with (directory / SNAPSHOT_INDEX).open(encoding="utf-8-sig") as index:
        for line in index:
            row = json.loads(line)
            name = row["id"]
            if name in records or name not in REQUESTS:
                raise ValueError(f"Unknown or duplicate capture ID: {name}")
            records[name] = row
    if missing := REQUESTS.keys() - records.keys():
        raise ValueError(f"Missing Hydrobase responses: {', '.join(sorted(missing))}")

    responses = {}
    for name, target in REQUESTS.items():
        row = records[name]
        key = request_key("GET", BASE_PATH + target)
        if row["url"] != FEWS_API_URL + target or row["method"] != "GET" or key in responses:
            raise ValueError(f"Request does not match the manifest: {name}")
        body = (directory / f"{name}.body").read_bytes()
        if len(body) != row["bytes"] or sha256(body).hexdigest() != row["sha256"].lower():
            raise ValueError(f"Invalid response checksum or size: {name}")
        status = int(row["status"])
        header_bytes = (directory / f"{name}.headers").read_bytes()
        status_line, _, header_fields = header_bytes.partition(b"\n")
        if int(status_line.split()[1]) != status:
            raise ValueError(f"Captured HTTP status differs from the index: {name}")
        headers = tuple(
            (key, value)
            for key, value in parse_headers(BytesIO(header_fields)).items()
            if key.lower() in REPRESENTATION_HEADERS
        )
        responses[key] = Response(status, headers, body)
    return responses


class ReplayServer(ThreadingHTTPServer):
    def __init__(self, responses: dict[RequestKey, Response]) -> None:
        super().__init__(("127.0.0.1", 0), ReplayHandler)
        self.responses = responses
        self.matched: list[RequestKey] = []
        self.unmatched: list[str] = []

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.server_port}{BASE_PATH}"

    def assert_matched(self) -> None:
        if self.unmatched:
            raise AssertionError("Unrecorded Hydrobase requests:\n" + "\n".join(sorted(self.unmatched)))


class ReplayHandler(BaseHTTPRequestHandler):
    server: ReplayServer

    def log_message(self, format: str, *args: object) -> None:
        pass

    def send_error(self, code: int, message: str | None = None, explain: str | None = None) -> None:
        # Also report methods that BaseHTTPRequestHandler rejects before dispatch.
        self.server.unmatched.append(self.requestline)
        super().send_error(code, message, explain)

    def do_GET(self) -> None:
        try:
            key = request_key(self.command, self.path)
        except ValueError:
            self.send_error(400, "Invalid query string")
            return
        response = self.server.responses.get(key)
        if response is None:
            self.send_error(400, "Unrecorded Hydrobase request")
            return
        self.server.matched.append(key)
        self.send_response(response.status)
        for name, value in response.headers:
            self.send_header(name, value)
        self.send_header("Content-Length", str(len(response.body)))
        self.end_headers()
        self.wfile.write(response.body)


@contextmanager
def serve(responses: dict[RequestKey, Response]) -> Iterator[ReplayServer]:
    with ReplayServer(responses) as server:
        thread = Thread(target=server.serve_forever)
        thread.start()
        try:
            yield server
        finally:
            server.shutdown()
            thread.join()


def record(directory: Path) -> None:
    directory.mkdir(parents=True, exist_ok=False)
    source = urlsplit(FEWS_API_URL)
    with (directory / SNAPSHOT_INDEX).open("w", encoding="utf-8") as index:
        for name, target in REQUESTS.items():
            connection = HTTPSConnection(source.hostname, source.port, timeout=90)
            try:
                connection.request("GET", BASE_PATH + target, headers={"Accept-Encoding": "identity"})
                incoming = connection.getresponse()
                body = incoming.read()
                protocol = {10: "HTTP/1.0", 11: "HTTP/1.1"}[incoming.version]
                status_line = f"{protocol} {incoming.status} {incoming.reason}\r\n"
                headers = status_line + "".join(f"{key}: {value}\r\n" for key, value in incoming.getheaders())
            finally:
                connection.close()
            (directory / f"{name}.headers").write_bytes((headers + "\r\n").encode("iso-8859-1"))
            (directory / f"{name}.body").write_bytes(body)
            row = {
                "id": name,
                "method": "GET",
                "url": FEWS_API_URL + target,
                "recordedUtc": datetime.now(timezone.utc).isoformat(),
                "status": incoming.status,
                "bytes": len(body),
                "sha256": sha256(body).hexdigest(),
            }
            index.write(json.dumps(row) + "\n")
            index.flush()
            print(f"{name} {incoming.status} {len(body)}")
    load_snapshot(directory)


def compare(original: Path, candidate: Path) -> None:
    baseline = load_snapshot(original)
    updated = load_snapshot(candidate)
    for name, target in REQUESTS.items():
        key = request_key("GET", BASE_PATH + target)
        old, new = baseline[key], updated[key]
        if old != new:
            print(f"{name}: HTTP {old.status} → {new.status}")
            if old.headers != new.headers:
                print("  Representation headers changed")
            if old.body != new.body:
                print(f"  SHA-256 {sha256(old.body).hexdigest()} → {sha256(new.body).hexdigest()}")
    print(f"Verified the same {len(baseline)} requests in both snapshots")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Record or compare raw Hydrobase HTTP responses.")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("record").add_argument("directory", type=Path)
    comparison = commands.add_parser("compare")
    comparison.add_argument("original", type=Path)
    comparison.add_argument("candidate", type=Path)
    arguments = parser.parse_args()
    if arguments.command == "record":
        record(arguments.directory)
    else:
        compare(arguments.original, arguments.candidate)
