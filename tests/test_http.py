from __future__ import annotations

import json
import threading
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest
import requests

from holical.http import get_json, make_session


class _Flaky(BaseHTTPRequestHandler):
    failures = 2
    calls = 0

    def do_GET(self) -> None:
        type(self).calls += 1
        if type(self).calls <= type(self).failures:
            self.send_response(503)
            self.end_headers()
            return
        body = json.dumps({"ok": True}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args: object) -> None:
        pass


@pytest.fixture
def server() -> Iterator[str]:
    _Flaky.calls = 0
    httpd = HTTPServer(("127.0.0.1", 0), _Flaky)
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{httpd.server_address[1]}/"
    httpd.shutdown()


def test_retries_transient_errors(server: str) -> None:
    assert get_json(make_session(retries=3, backoff=0), server, {}) == {"ok": True}
    assert _Flaky.calls == 3


def test_gives_up_after_retries(server: str) -> None:
    with pytest.raises(requests.HTTPError):
        get_json(make_session(retries=1, backoff=0), server, {})


def test_user_agent_is_generic() -> None:
    assert str(make_session().headers["User-Agent"]).startswith("holical/")


def test_retry_after_is_not_honoured() -> None:
    adapter = make_session().get_adapter("https://example.org")
    assert adapter.max_retries.respect_retry_after_header is False  # type: ignore[attr-defined]
