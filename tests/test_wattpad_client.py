"""Pruebas del cliente HTTP de Wattpad.

Los tests usan transportes simulados y no realizan conexiones reales.
Se cubren rutas Requests y urllib por separado.
"""

from __future__ import annotations

import gzip
import io
import socket
import urllib.error

import pytest

from wattscope import wattpad_client


class FakeRequestsRaw(io.BytesIO):
    def __init__(self, data: bytes):
        super().__init__(data)
        self.decode_content = True

    def stream(self, amt=65536, decode_content=None):  # noqa: ANN001
        if decode_content is False:
            self.decode_content = False
        while True:
            chunk = self.read(amt)
            if not chunk:
                break
            yield chunk


class FakeResponse:
    def __init__(
        self,
        status=200,
        body=b"",
        headers=None,
        url="https://example.com",
        raw=None,
    ):
        self.status_code = status
        self._body = body
        self.headers = headers or {}
        self.url = url
        self.closed = False
        self.raw = raw

    def iter_content(self, chunk_size=65536, decode_unicode=False):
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
        self.auth = None
        self.trust_env = True
        self.proxies = {}

    def get(self, url, **kwargs):
        self.calls.append((url, kwargs))
        if not self.responses:
            raise AssertionError("No hay más respuestas falsas")
        next_item = self.responses.pop(0)
        if isinstance(next_item, Exception):
            raise next_item
        return next_item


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


@pytest.fixture(autouse=True)
def _no_real_socket_connect(monkeypatch: pytest.MonkeyPatch) -> None:
    original_socket = socket.socket

    def guarded_socket(*args, **kwargs):
        sock = original_socket(*args, **kwargs)

        def guarded_connect(_address):
            raise AssertionError("Conexión real bloqueada en tests HTTP")

        sock.connect = guarded_connect  # type: ignore[assignment]
        return sock

    monkeypatch.setattr(socket, "socket", guarded_socket)


def _gzip_bytes(data: bytes) -> bytes:
    out = io.BytesIO()
    with gzip.GzipFile(fileobj=out, mode="wb") as f:
        f.write(data)
    return out.getvalue()


def _disable_requests(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(wattpad_client, "requests", None)


def _enable_fake_requests(monkeypatch: pytest.MonkeyPatch) -> type[FakeSession]:
    class FakeRequestsModule:
        class exceptions:
            Timeout = TimeoutError
            RequestException = RuntimeError

        class Session(FakeSession):
            pass

        class auth:
            class AuthBase:
                pass

    monkeypatch.setattr(wattpad_client, "requests", FakeRequestsModule)
    monkeypatch.setattr(wattpad_client, "_RequestsAuthBase", FakeRequestsModule.auth.AuthBase)

    class PatchedNoAuth(FakeRequestsModule.auth.AuthBase):
        def __call__(self, r):  # noqa: ANN001
            return r

    monkeypatch.setattr(wattpad_client, "_NoAuth", PatchedNoAuth)
    return FakeRequestsModule.Session


# --- Validación de URL (independiente del transporte) ------------------------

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


# --- Transporte Requests (simulado) ------------------------------------------

def test_requests_follows_valid_redirect(monkeypatch: pytest.MonkeyPatch) -> None:
    _enable_fake_requests(monkeypatch)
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


def test_requests_uses_no_auth(monkeypatch: pytest.MonkeyPatch) -> None:
    _enable_fake_requests(monkeypatch)
    session = FakeSession([FakeResponse(200, b"<html><body>ok</body></html>")])

    wattpad_client.fetch_story_page("1", session=session)

    auth = session.calls[0][1].get("auth")
    assert isinstance(auth, wattpad_client._NoAuth)


def test_requests_respects_session_proxies_without_implicit_credentials(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fake_session_cls = _enable_fake_requests(monkeypatch)
    session = fake_session_cls([FakeResponse(200, b"<html><body>ok</body></html>")])
    session.proxies = {"https": "http://proxy.example:8080"}
    session.trust_env = False

    wattpad_client.fetch_story_page("1", session=session)

    call_kwargs = session.calls[0][1]
    assert isinstance(call_kwargs.get("auth"), wattpad_client._NoAuth)
    assert session.proxies["https"] == "http://proxy.example:8080"
    assert session.trust_env is False


def test_requests_rejects_redirect_to_disallowed_host(monkeypatch: pytest.MonkeyPatch) -> None:
    _enable_fake_requests(monkeypatch)
    session = FakeSession(
        [FakeResponse(302, headers={"Location": "https://evil.example/story/2"})]
    )

    with pytest.raises(wattpad_client.WattpadError, match="Host no permitido"):
        wattpad_client.fetch_story_page("1", session=session)


def test_requests_rejects_too_many_redirects(monkeypatch: pytest.MonkeyPatch) -> None:
    _enable_fake_requests(monkeypatch)
    responses = [
        FakeResponse(302, headers={"Location": f"https://www.wattpad.com/story/{i}"})
        for i in range(wattpad_client.MAX_REDIRECTS + 1)
    ]
    session = FakeSession(responses)

    with pytest.raises(wattpad_client.WattpadError, match="Demasiadas redirecciones"):
        wattpad_client.fetch_story_page("1", session=session)


def test_requests_rejects_large_response(monkeypatch: pytest.MonkeyPatch) -> None:
    _enable_fake_requests(monkeypatch)
    body = b"<html>" + (b"a" * (wattpad_client.MAX_HTML_BYTES + 1)) + b"</html>"
    session = FakeSession([FakeResponse(200, body)])

    with pytest.raises(wattpad_client.WattpadError, match="demasiado grande"):
        wattpad_client.fetch_story_page("1", session=session)


def test_requests_rejects_large_image(monkeypatch: pytest.MonkeyPatch) -> None:
    _enable_fake_requests(monkeypatch)
    body = b"x" * (wattpad_client.MAX_IMAGE_BYTES + 1)
    session = FakeSession([FakeResponse(200, body)])

    with pytest.raises(wattpad_client.WattpadError, match="demasiado grande"):
        wattpad_client.fetch_image("https://a.wattpad.com/cover.png", session=session)


def test_requests_raises_for_404(monkeypatch: pytest.MonkeyPatch) -> None:
    _enable_fake_requests(monkeypatch)
    session = FakeSession([FakeResponse(404, b"")])

    with pytest.raises(wattpad_client.WattpadError, match="404"):
        wattpad_client.fetch_story_page("123", session=session)


def test_requests_raises_for_non_html(monkeypatch: pytest.MonkeyPatch) -> None:
    _enable_fake_requests(monkeypatch)
    session = FakeSession([FakeResponse(200, b"not html")])

    with pytest.raises(wattpad_client.WattpadError, match="no parece HTML"):
        wattpad_client.fetch_story_page("123", session=session)


def test_requests_gzip_valid_no_double_decompression(monkeypatch: pytest.MonkeyPatch) -> None:
    _enable_fake_requests(monkeypatch)
    plain = b"<html><body>ok-gzip</body></html>"
    compressed = _gzip_bytes(plain)
    session = FakeSession(
        [
            FakeResponse(
                200,
                body=compressed,
                headers={"Content-Encoding": "gzip"},
                raw=FakeRequestsRaw(compressed),
            )
        ]
    )

    html = wattpad_client.fetch_story_page("1", session=session)

    assert "ok-gzip" in html


def test_requests_gzip_invalid_raises(monkeypatch: pytest.MonkeyPatch) -> None:
    _enable_fake_requests(monkeypatch)
    session = FakeSession(
        [
            FakeResponse(
                200,
                body=b"not-gzip",
                headers={"Content-Encoding": "gzip"},
                raw=FakeRequestsRaw(b"not-gzip"),
            )
        ]
    )

    with pytest.raises(wattpad_client.WattpadError, match="comprimida inválida"):
        wattpad_client.fetch_story_page("1", session=session)


def test_requests_gzip_excessive_expansion_rejected(monkeypatch: pytest.MonkeyPatch) -> None:
    _enable_fake_requests(monkeypatch)
    bomb = _gzip_bytes(b"a" * (wattpad_client.MAX_HTML_BYTES + 4096))
    session = FakeSession(
        [
            FakeResponse(
                200,
                body=bomb,
                headers={"Content-Encoding": "gzip"},
                raw=FakeRequestsRaw(bomb),
            )
        ]
    )

    with pytest.raises(wattpad_client.WattpadError, match="demasiado grande"):
        wattpad_client.fetch_story_page("1", session=session)


# --- Transporte urllib (simulado, Requests deshabilitado) --------------------

def test_urllib_follows_valid_redirect(monkeypatch: pytest.MonkeyPatch) -> None:
    _disable_requests(monkeypatch)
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


def test_urllib_rejects_redirect_to_disallowed_host(monkeypatch: pytest.MonkeyPatch) -> None:
    _disable_requests(monkeypatch)

    class FakeOpener:
        def open(self, req, timeout=None):
            raise urllib.error.HTTPError(
                req.full_url,
                302,
                "Found",
                hdrs={"Location": "https://evil.example/story/2"},
                fp=io.BytesIO(b""),
            )

    monkeypatch.setattr(wattpad_client.urllib.request, "build_opener", lambda *a, **k: FakeOpener())

    with pytest.raises(wattpad_client.WattpadError, match="Host no permitido"):
        wattpad_client.fetch_story_page("1")


def test_urllib_rejects_too_many_redirects(monkeypatch: pytest.MonkeyPatch) -> None:
    _disable_requests(monkeypatch)
    count = {"n": 0}

    class FakeOpener:
        def open(self, req, timeout=None):
            count["n"] += 1
            raise urllib.error.HTTPError(
                req.full_url,
                302,
                "Found",
                hdrs={"Location": f"https://www.wattpad.com/story/{count['n'] + 1}"},
                fp=io.BytesIO(b""),
            )

    monkeypatch.setattr(wattpad_client.urllib.request, "build_opener", lambda *a, **k: FakeOpener())

    with pytest.raises(wattpad_client.WattpadError, match="Demasiadas redirecciones"):
        wattpad_client.fetch_story_page("1")


def test_urllib_rejects_large_response(monkeypatch: pytest.MonkeyPatch) -> None:
    _disable_requests(monkeypatch)
    body = b"<html>" + (b"a" * (wattpad_client.MAX_HTML_BYTES + 1)) + b"</html>"

    class FakeOpener:
        def open(self, req, timeout=None):
            return FakeUrllibResponse(200, body, {})

    monkeypatch.setattr(wattpad_client.urllib.request, "build_opener", lambda *a, **k: FakeOpener())

    with pytest.raises(wattpad_client.WattpadError, match="demasiado grande"):
        wattpad_client.fetch_story_page("1")


def test_urllib_rejects_large_image(monkeypatch: pytest.MonkeyPatch) -> None:
    _disable_requests(monkeypatch)
    body = b"x" * (wattpad_client.MAX_IMAGE_BYTES + 1)

    class FakeOpener:
        def open(self, req, timeout=None):
            return FakeUrllibResponse(200, body, {})

    monkeypatch.setattr(wattpad_client.urllib.request, "build_opener", lambda *a, **k: FakeOpener())

    with pytest.raises(wattpad_client.WattpadError, match="demasiado grande"):
        wattpad_client.fetch_image("https://a.wattpad.com/cover.png")


def test_urllib_raises_for_404(monkeypatch: pytest.MonkeyPatch) -> None:
    _disable_requests(monkeypatch)

    class FakeOpener:
        def open(self, req, timeout=None):
            raise urllib.error.HTTPError(req.full_url, 404, "Not Found", hdrs={}, fp=io.BytesIO(b""))

    monkeypatch.setattr(wattpad_client.urllib.request, "build_opener", lambda *a, **k: FakeOpener())

    with pytest.raises(wattpad_client.WattpadError, match="404"):
        wattpad_client.fetch_story_page("123")


def test_urllib_raises_for_non_html(monkeypatch: pytest.MonkeyPatch) -> None:
    _disable_requests(monkeypatch)

    class FakeOpener:
        def open(self, req, timeout=None):
            return FakeUrllibResponse(200, b"not html", {})

    monkeypatch.setattr(wattpad_client.urllib.request, "build_opener", lambda *a, **k: FakeOpener())

    with pytest.raises(wattpad_client.WattpadError, match="no parece HTML"):
        wattpad_client.fetch_story_page("123")


def test_urllib_gzip_valid(monkeypatch: pytest.MonkeyPatch) -> None:
    _disable_requests(monkeypatch)
    plain = b"<html><body>ok-gzip</body></html>"
    compressed = _gzip_bytes(plain)

    class FakeOpener:
        def open(self, req, timeout=None):
            return FakeUrllibResponse(200, compressed, {"Content-Encoding": "gzip"})

    monkeypatch.setattr(wattpad_client.urllib.request, "build_opener", lambda *a, **k: FakeOpener())

    html = wattpad_client.fetch_story_page("1")
    assert "ok-gzip" in html


def test_urllib_gzip_invalid_raises(monkeypatch: pytest.MonkeyPatch) -> None:
    _disable_requests(monkeypatch)

    class FakeOpener:
        def open(self, req, timeout=None):
            return FakeUrllibResponse(200, b"not-gzip", {"Content-Encoding": "gzip"})

    monkeypatch.setattr(wattpad_client.urllib.request, "build_opener", lambda *a, **k: FakeOpener())

    with pytest.raises(wattpad_client.WattpadError, match="comprimida inválida"):
        wattpad_client.fetch_story_page("1")


def test_urllib_gzip_excessive_expansion_rejected(monkeypatch: pytest.MonkeyPatch) -> None:
    _disable_requests(monkeypatch)
    bomb = _gzip_bytes(b"a" * (wattpad_client.MAX_HTML_BYTES + 4096))

    class FakeOpener:
        def open(self, req, timeout=None):
            return FakeUrllibResponse(200, bomb, {"Content-Encoding": "gzip"})

    monkeypatch.setattr(wattpad_client.urllib.request, "build_opener", lambda *a, **k: FakeOpener())

    with pytest.raises(wattpad_client.WattpadError, match="demasiado grande"):
        wattpad_client.fetch_story_page("1")


# --- Guardia de red ----------------------------------------------------------

def test_no_real_connections_attempted() -> None:
    """Sanity check: el guard de sockets está activo."""
    with pytest.raises(AssertionError, match="Conexión de red real bloqueada"):
        socket.create_connection(("example.com", 80), timeout=0.01)
