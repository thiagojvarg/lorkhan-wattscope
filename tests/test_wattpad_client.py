"""Pruebas del cliente HTTP de Wattpad."""

from __future__ import annotations

import io
import urllib.error

import pytest

from wattscope import wattpad_client


class FakeResponse:
    def __init__(self, status=200, body=b"", headers=None, url="https://example.com"):
        self.status_code = status
        self._body = body
        self.headers = headers or {}
        self.url = url
        self.closed = False

    def iter_content(self, chunk_size=65536):
        bio = io.BytesIO(self._body)
        while True:
            chunk = bio.read(chunk_size)
            if not chunk:
                break
            yield chunk

    def close(self):
        self.closed = True


class FakeSession:
    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = []

    def get(self, url, **kwargs):
        self.calls.append((url, kwargs))
        if not self.responses:
            raise AssertionError("No hay más respuestas falsas")
        next_item = self.responses.pop(0)
        if isinstance(next_item, Exception):
            raise next_item
        return next_item


def test_validate_remote_url_allows_https_public_wattpad_host() -> None:
    url = wattpad_client.validate_remote_url(
        "https://www.wattpad.com/story/1",
        allowed_hosts=wattpad_client.ALLOWED_STORY_HOSTS,
        purpose="prueba",
    )
    assert url == "https://www.wattpad.com/story/1"


@pytest.mark.parametrize(
    "url",
    [
        "http://www.wattpad.com/story/1",
        "https://example.com/story/1",
        "https://127.0.0.1/story/1",
        "https://localhost/story/1",
        "ftp://www.wattpad.com/story/1",
    ],
)
def test_validate_remote_url_rejects_unsafe_or_unexpected_targets(url: str) -> None:
    with pytest.raises(wattpad_client.WattpadError):
        wattpad_client.validate_remote_url(
            url,
            allowed_hosts=wattpad_client.ALLOWED_STORY_HOSTS,
            purpose="prueba",
        )


def test_fetch_story_page_follows_valid_redirect(monkeypatch: pytest.MonkeyPatch) -> None:
    session = FakeSession(
        [
            FakeResponse(302, headers={"Location": "https://www.wattpad.com/story/2"}),
            FakeResponse(200, b"<html><body>ok</body></html>"),
        ]
    )

    html = wattpad_client.fetch_story_page("1", session=session)

    assert "ok" in html
    assert len(session.calls) == 2
    assert session.calls[1][1]["allow_redirects"] is False


def test_fetch_story_page_rejects_redirect_to_disallowed_host(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    session = FakeSession(
        [FakeResponse(302, headers={"Location": "https://evil.example/story/2"})]
    )

    with pytest.raises(wattpad_client.WattpadError, match="Host no permitido"):
        wattpad_client.fetch_story_page("1", session=session)


def test_fetch_story_page_rejects_too_many_redirects() -> None:
    responses = [
        FakeResponse(302, headers={"Location": f"https://www.wattpad.com/story/{i}"})
        for i in range(wattpad_client.MAX_REDIRECTS + 1)
    ]
    session = FakeSession(responses)

    with pytest.raises(wattpad_client.WattpadError, match="Demasiadas redirecciones"):
        wattpad_client.fetch_story_page("1", session=session)


def test_fetch_story_page_rejects_large_response() -> None:
    body = b"<html>" + (b"a" * (wattpad_client.MAX_HTML_BYTES + 1)) + b"</html>"
    session = FakeSession([FakeResponse(200, body)])

    with pytest.raises(wattpad_client.WattpadError, match="demasiado grande"):
        wattpad_client.fetch_story_page("1", session=session)


def test_fetch_image_rejects_disallowed_host() -> None:
    with pytest.raises(wattpad_client.WattpadError, match="Host no permitido"):
        wattpad_client.fetch_image("https://evil.example/image.png", session=FakeSession([]))


def test_fetch_image_rejects_large_response() -> None:
    body = b"x" * (wattpad_client.MAX_IMAGE_BYTES + 1)
    session = FakeSession([FakeResponse(200, body)])

    with pytest.raises(wattpad_client.WattpadError, match="demasiado grande"):
        wattpad_client.fetch_image("https://a.wattpad.com/cover.png", session=session)


def test_fetch_story_page_raises_for_404() -> None:
    session = FakeSession([FakeResponse(404, b"")])

    with pytest.raises(wattpad_client.WattpadError, match="404"):
        wattpad_client.fetch_story_page("123", session=session)


def test_fetch_story_page_raises_for_non_html() -> None:
    session = FakeSession([FakeResponse(200, b"not html")])

    with pytest.raises(wattpad_client.WattpadError, match="no parece HTML"):
        wattpad_client.fetch_story_page("123", session=session)


def test_get_urllib_follows_valid_redirect(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(wattpad_client, "requests", None)

    class FakeUrllibResponse:
        def __init__(self, status=200, body=b"", headers=None):
            self.status = status
            self._bio = io.BytesIO(body)
            self.headers = headers or {}

        def read(self, n=-1):
            return self._bio.read(n)

        def getcode(self):
            return self.status

        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, tb):
            return False

    calls = []

    class FakeOpener:
        def open(self, req, timeout=None):
            calls.append(req.full_url)
            if len(calls) == 1:
                raise urllib.error.HTTPError(
                    req.full_url,
                    302,
                    "Found",
                    hdrs={"Location": "https://www.wattpad.com/story/2"},
                    fp=io.BytesIO(b""),
                )
            return FakeUrllibResponse(200, b"<html><body>ok</body></html>", {})

    monkeypatch.setattr(wattpad_client.urllib.request, "build_opener", lambda *a, **k: FakeOpener())

    html = wattpad_client.fetch_story_page("1")

    assert "ok" in html
    assert calls == [
        "https://www.wattpad.com/story/1",
        "https://www.wattpad.com/story/2",
    ]
