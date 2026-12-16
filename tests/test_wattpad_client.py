"""Pruebas del cliente HTTP de Wattpad.

Los tests usan transportes simulados y no realizan conexiones reales ni DNS
real. Se cubren rutas Requests simuladas, Requests real con adaptador simulado,
y fallback urllib.
"""

from __future__ import annotations

import gzip
import io
import socket
import urllib.error
import zlib

import pytest

from wattscope import wattpad_client


# --- Helpers -----------------------------------------------------------------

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
    """Refuerzo local: además del guard global de conftest, bloquear connect."""
    real_socket = socket.socket

    def guarded_socket(*args, **kwargs):
        sock = real_socket(*args, **kwargs)
        real_connect = sock.connect

        def guarded_connect(address):  # noqa: ANN001
            raise AssertionError(f"Conexión de red real bloqueada: {address}")

        sock.connect = guarded_connect  # type: ignore[assignment]
        # preserva close/etc. por si algún código lo usa
        sock._real_connect = real_connect  # type: ignore[attr-defined]
        return sock

    monkeypatch.setattr(socket, "socket", guarded_socket)


def _gzip_bytes(data: bytes) -> bytes:
    out = io.BytesIO()
    with gzip.GzipFile(fileobj=out, mode="wb") as f:
        f.write(data)
    return out.getvalue()


def _deflate_bytes(data: bytes, *, raw: bool = False) -> bytes:
    if raw:
        obj = zlib.compressobj(wbits=-zlib.MAX_WBITS)
    else:
        obj = zlib.compressobj(wbits=zlib.MAX_WBITS)
    return obj.compress(data) + obj.flush()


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


# --- Normalización de ID -----------------------------------------------------

def test_normalize_story_id_accepts_plain_id_and_story_urls() -> None:
    assert wattpad_client.normalize_story_id("401131458") == "401131458"
    assert wattpad_client.normalize_story_id("  401131458  ") == "401131458"
    assert wattpad_client.normalize_story_id("https://www.wattpad.com/story/401131458") == "401131458"
    assert (
        wattpad_client.normalize_story_id(
            "https://www.wattpad.com/story/401131458-la-nueva-era-pokemon-libro-i"
        )
        == "401131458"
    )
    assert wattpad_client.normalize_story_id("https://www.wattpad.com/story/401131458/") == "401131458"
    assert (
        wattpad_client.normalize_story_id("https://www.wattpad.com/story/401131458/?utm=1#frag")
        == "401131458"
    )
    assert wattpad_client.normalize_story_id("https://www.wattpad.com/story/401131458-title/") == "401131458"
    assert (
        wattpad_client.normalize_story_id("https://www.wattpad.com/story/401131458/part-12345")
        == "401131458"
    )
    assert (
        wattpad_client.normalize_story_id("https://www.wattpad.com/story/401131458-title/chapter/1")
        == "401131458"
    )


def test_normalize_story_id_rejects_invalid_values() -> None:
    for raw in ["", "   ", "abc", "https://www.wattpad.com/story/"]:
        with pytest.raises(wattpad_client.WattpadError):
            wattpad_client.normalize_story_id(raw)


# --- Validación de URL / DNS / aislamiento ----------------------------------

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


def test_validate_remote_url_uses_simulated_public_dns() -> None:
    # conftest mapea hosts permitidos a IPs públicas simuladas (sin DNS/red real)
    url = wattpad_client.validate_remote_url(
        "https://www.wattpad.com/story/1",
        allowed_hosts={"www.wattpad.com"},
        purpose="prueba",
    )
    assert url.startswith("https://www.wattpad.com/")


def test_no_real_dns_or_connections_attempted() -> None:
    with pytest.raises(AssertionError, match="DNS real bloqueado"):
        socket.getaddrinfo("example.invalid", 443)
    with pytest.raises(AssertionError, match="Conexión de red real bloqueada"):
        socket.create_connection(("203.0.113.10", 443), timeout=0.01)


# --- Transporte Requests simulado --------------------------------------------

def test_requests_sends_accept_encoding_and_no_redirects(monkeypatch: pytest.MonkeyPatch) -> None:
    _enable_fake_requests(monkeypatch)
    session = FakeSession([FakeResponse(200, b"<html><body>ok</body></html>")])

    wattpad_client.fetch_story_page("1", session=session)

    kwargs = session.calls[0][1]
    assert kwargs["headers"]["Accept-Encoding"] == "gzip, deflate"
    assert kwargs["allow_redirects"] is False
    assert kwargs["stream"] is True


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
    assert [c[0] for c in session.calls] == [
        "https://www.wattpad.com/story/1",
        "https://www.wattpad.com/story/2",
    ]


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


@pytest.mark.parametrize("encoding,compressor", [
    ("gzip", _gzip_bytes),
    ("deflate", lambda d: _deflate_bytes(d, raw=False)),
])
def test_requests_compressed_valid(monkeypatch: pytest.MonkeyPatch, encoding: str, compressor) -> None:
    _enable_fake_requests(monkeypatch)
    plain = b"<html><body>ok-compressed</body></html>"
    compressed = compressor(plain)
    session = FakeSession([
        FakeResponse(200, body=compressed, headers={"Content-Encoding": encoding}, raw=FakeRequestsRaw(compressed))
    ])

    html = wattpad_client.fetch_story_page("1", session=session)
    assert "ok-compressed" in html


@pytest.mark.parametrize("encoding", ["gzip", "deflate"])
def test_requests_compressed_invalid_raises(monkeypatch: pytest.MonkeyPatch, encoding: str) -> None:
    _enable_fake_requests(monkeypatch)
    session = FakeSession([
        FakeResponse(200, body=b"not-compressed", headers={"Content-Encoding": encoding}, raw=FakeRequestsRaw(b"not-compressed"))
    ])

    with pytest.raises(wattpad_client.WattpadError, match="comprimida inválida|truncada"):
        wattpad_client.fetch_story_page("1", session=session)


@pytest.mark.parametrize("encoding,compressor", [
    ("gzip", _gzip_bytes),
    ("deflate", lambda d: _deflate_bytes(d, raw=False)),
])
def test_requests_compressed_truncated_raises(monkeypatch: pytest.MonkeyPatch, encoding: str, compressor) -> None:
    _enable_fake_requests(monkeypatch)
    plain = b"<html><body>" + b"x" * 100 + b"</body></html>"
    compressed = compressor(plain)
    truncated = compressed[:-2]
    session = FakeSession([
        FakeResponse(200, body=truncated, headers={"Content-Encoding": encoding}, raw=FakeRequestsRaw(truncated))
    ])

    with pytest.raises(wattpad_client.WattpadError, match="truncada|comprimida inválida"):
        wattpad_client.fetch_story_page("1", session=session)


@pytest.mark.parametrize("encoding,compressor", [
    ("gzip", _gzip_bytes),
    ("deflate", lambda d: _deflate_bytes(d, raw=False)),
])
def test_requests_compressed_excessive_expansion_rejected(monkeypatch: pytest.MonkeyPatch, encoding: str, compressor) -> None:
    _enable_fake_requests(monkeypatch)
    bomb = compressor(b"a" * (wattpad_client.MAX_HTML_BYTES + 4096))
    session = FakeSession([
        FakeResponse(200, body=bomb, headers={"Content-Encoding": encoding}, raw=FakeRequestsRaw(bomb))
    ])

    with pytest.raises(wattpad_client.WattpadError, match="demasiado grande"):
        wattpad_client.fetch_story_page("1", session=session)


# --- Requests real con adaptador simulado ------------------------------------

def _real_requests_or_skip():
    requests = pytest.importorskip("requests")
    # Estas pruebas necesitan Requests real (no el fake de otras pruebas) y su
    # API de adaptadores. Si requests fue bloqueado/sustituido, se omiten.
    try:
        from requests.adapters import BaseAdapter  # noqa: F401
    except Exception as exc:
        pytest.skip(f"Requests real no disponible: {exc}")
    return requests


def test_real_requests_session_uses_no_auth_and_simulated_adapter(
    monkeypatch: pytest.MonkeyPatch, tmp_path
) -> None:
    requests = _real_requests_or_skip()
    from requests.adapters import BaseAdapter

    # Simular .netrc con credenciales ficticias. trust_env=True para que Requests
    # *podría* leer netrc/env, pero _NoAuth inyectado por el cliente debe impedir
    # que se envíe Authorization.
    netrc_file = tmp_path / ".netrc"
    netrc_file.write_text("machine www.wattpad.com login user password secret\n")
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("NETRC", str(netrc_file))
    for env_name in (
        "HTTP_PROXY",
        "HTTPS_PROXY",
        "ALL_PROXY",
        "NO_PROXY",
        "http_proxy",
        "https_proxy",
        "all_proxy",
        "no_proxy",
    ):
        monkeypatch.delenv(env_name, raising=False)

    class SimAdapter(BaseAdapter):
        def __init__(self):
            super().__init__()
            self.calls = []

        def send(self, request, stream=False, timeout=None, verify=True, cert=None, proxies=None):  # noqa: ANN001
            self.calls.append({"request": request, "stream": stream, "proxies": proxies})
            resp = requests.Response()
            resp.status_code = 200
            resp.url = request.url
            resp.headers = {"Content-Type": "text/html"}
            resp.encoding = "utf-8"
            resp._content = b"<html><body>ok-real</body></html>"
            resp.raw = io.BytesIO(resp._content)
            return resp

        def close(self):
            pass

    adapter = SimAdapter()
    session = requests.Session()
    session.mount("https://", adapter)
    session.trust_env = True

    html = wattpad_client.fetch_story_page("1", session=session)

    assert "ok-real" in html
    assert len(adapter.calls) == 1
    req = adapter.calls[0]["request"]
    assert "Authorization" not in req.headers
    assert req.headers.get("Accept-Encoding") == "gzip, deflate"


def test_real_requests_session_respects_proxies_and_trust_env_without_real_network(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    requests = _real_requests_or_skip()
    from requests.adapters import BaseAdapter

    for env_name in (
        "HTTP_PROXY",
        "HTTPS_PROXY",
        "ALL_PROXY",
        "NO_PROXY",
        "http_proxy",
        "https_proxy",
        "all_proxy",
        "no_proxy",
    ):
        monkeypatch.delenv(env_name, raising=False)

    class SimAdapter(BaseAdapter):
        def __init__(self):
            super().__init__()
            self.calls = []

        def send(self, request, stream=False, timeout=None, verify=True, cert=None, proxies=None):  # noqa: ANN001
            self.calls.append({"request": request, "stream": stream, "proxies": proxies})
            resp = requests.Response()
            resp.status_code = 200
            resp.url = request.url
            resp.headers = {"Content-Type": "text/html"}
            resp._content = b"<html><body>ok-proxy</body></html>"
            resp.raw = io.BytesIO(resp._content)
            return resp

        def close(self):
            pass

    adapter = SimAdapter()
    session = requests.Session()
    session.mount("https://", adapter)
    session.proxies = {"https": "http://proxy.example:8080"}
    session.trust_env = False

    html = wattpad_client.fetch_story_page("1", session=session)

    assert "ok-proxy" in html
    assert len(adapter.calls) == 1
    req = adapter.calls[0]["request"]
    assert "Authorization" not in req.headers
    assert adapter.calls[0]["proxies"] == {"https": "http://proxy.example:8080"}
    assert session.trust_env is False


def test_real_requests_adapter_handles_gzip_and_raw(monkeypatch: pytest.MonkeyPatch) -> None:
    requests = _real_requests_or_skip()
    import urllib3
    from requests.adapters import BaseAdapter

    plain = b"<html><body>gzip-real</body></html>"
    compressed = _gzip_bytes(plain)

    class SimAdapter(BaseAdapter):
        def send(self, request, stream=False, timeout=None, verify=True, cert=None, proxies=None):  # noqa: ANN001
            resp = requests.Response()
            resp.status_code = 200
            resp.url = request.url
            resp.headers = {"Content-Encoding": "gzip", "Content-Type": "text/html"}
            # raw crudo: nuestro cliente debe descomprimir una sola vez
            resp.raw = urllib3.HTTPResponse(
                body=io.BytesIO(compressed),
                headers={"Content-Encoding": "gzip"},
                preload_content=False,
            )
            resp.raw.decode_content = False
            return resp

        def close(self):
            pass

    session = requests.Session()
    session.mount("https://", SimAdapter())

    html = wattpad_client.fetch_story_page("1", session=session)
    assert "gzip-real" in html


def test_real_requests_adapter_handles_deflate_and_raw(monkeypatch: pytest.MonkeyPatch) -> None:
    requests = _real_requests_or_skip()
    import urllib3
    from requests.adapters import BaseAdapter

    plain = b"<html><body>deflate-real</body></html>"
    compressed = _deflate_bytes(plain)

    class SimAdapter(BaseAdapter):
        def send(self, request, stream=False, timeout=None, verify=True, cert=None, proxies=None):  # noqa: ANN001
            resp = requests.Response()
            resp.status_code = 200
            resp.url = request.url
            resp.headers = {"Content-Encoding": "deflate", "Content-Type": "text/html"}
            resp.raw = urllib3.HTTPResponse(
                body=io.BytesIO(compressed),
                headers={"Content-Encoding": "deflate"},
                preload_content=False,
            )
            resp.raw.decode_content = False
            return resp

        def close(self):
            pass

    session = requests.Session()
    session.mount("https://", SimAdapter())

    html = wattpad_client.fetch_story_page("1", session=session)
    assert "deflate-real" in html


def test_real_requests_adapter_rejects_truncated_gzip(monkeypatch: pytest.MonkeyPatch) -> None:
    requests = _real_requests_or_skip()
    import urllib3
    from requests.adapters import BaseAdapter

    compressed = _gzip_bytes(b"<html><body>abc</body></html>")[:-2]

    class SimAdapter(BaseAdapter):
        def send(self, request, stream=False, timeout=None, verify=True, cert=None, proxies=None):  # noqa: ANN001
            resp = requests.Response()
            resp.status_code = 200
            resp.url = request.url
            resp.headers = {"Content-Encoding": "gzip"}
            resp.raw = urllib3.HTTPResponse(
                body=io.BytesIO(compressed),
                headers={"Content-Encoding": "gzip"},
                preload_content=False,
            )
            resp.raw.decode_content = False
            return resp

        def close(self):
            pass

    session = requests.Session()
    session.mount("https://", SimAdapter())

    with pytest.raises(wattpad_client.WattpadError, match="truncada|comprimida inválida"):
        wattpad_client.fetch_story_page("1", session=session)


# --- Transporte urllib (Requests deshabilitado) ------------------------------

def test_urllib_sends_accept_encoding(monkeypatch: pytest.MonkeyPatch) -> None:
    _disable_requests(monkeypatch)
    seen = {}

    class FakeOpener:
        def open(self, req, timeout=None):
            seen["headers"] = dict(req.header_items())
            return FakeUrllibResponse(200, b"<html><body>ok</body></html>", {})

    monkeypatch.setattr(wattpad_client.urllib.request, "build_opener", lambda *a, **k: FakeOpener())
    wattpad_client.fetch_story_page("1")

    # urllib normaliza nombres de cabecera
    headers = {k.lower(): v for k, v in seen["headers"].items()}
    assert headers.get("accept-encoding") == "gzip, deflate"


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


def test_urllib_rejects_large_response(monkeypatch: pytest.MonkeyPatch) -> None:
    _disable_requests(monkeypatch)
    body = b"<html>" + (b"a" * (wattpad_client.MAX_HTML_BYTES + 1)) + b"</html>"

    class FakeOpener:
        def open(self, req, timeout=None):
            return FakeUrllibResponse(200, body, {})

    monkeypatch.setattr(wattpad_client.urllib.request, "build_opener", lambda *a, **k: FakeOpener())

    with pytest.raises(wattpad_client.WattpadError, match="demasiado grande"):
        wattpad_client.fetch_story_page("1")


@pytest.mark.parametrize("encoding,compressor", [
    ("gzip", _gzip_bytes),
    ("deflate", lambda d: _deflate_bytes(d, raw=False)),
])
def test_urllib_compressed_valid(monkeypatch: pytest.MonkeyPatch, encoding: str, compressor) -> None:
    _disable_requests(monkeypatch)
    plain = b"<html><body>ok-urllib-compressed</body></html>"
    compressed = compressor(plain)

    class FakeOpener:
        def open(self, req, timeout=None):
            return FakeUrllibResponse(200, compressed, {"Content-Encoding": encoding})

    monkeypatch.setattr(wattpad_client.urllib.request, "build_opener", lambda *a, **k: FakeOpener())

    html = wattpad_client.fetch_story_page("1")
    assert "ok-urllib-compressed" in html


@pytest.mark.parametrize("encoding", ["gzip", "deflate"])
def test_urllib_compressed_invalid_raises(monkeypatch: pytest.MonkeyPatch, encoding: str) -> None:
    _disable_requests(monkeypatch)

    class FakeOpener:
        def open(self, req, timeout=None):
            return FakeUrllibResponse(200, b"not-compressed", {"Content-Encoding": encoding})

    monkeypatch.setattr(wattpad_client.urllib.request, "build_opener", lambda *a, **k: FakeOpener())

    with pytest.raises(wattpad_client.WattpadError, match="comprimida inválida|truncada"):
        wattpad_client.fetch_story_page("1")


@pytest.mark.parametrize("encoding,compressor", [
    ("gzip", _gzip_bytes),
    ("deflate", lambda d: _deflate_bytes(d, raw=False)),
])
def test_urllib_compressed_truncated_raises(monkeypatch: pytest.MonkeyPatch, encoding: str, compressor) -> None:
    _disable_requests(monkeypatch)
    plain = b"<html><body>" + b"y" * 100 + b"</body></html>"
    truncated = compressor(plain)[:-2]

    class FakeOpener:
        def open(self, req, timeout=None):
            return FakeUrllibResponse(200, truncated, {"Content-Encoding": encoding})

    monkeypatch.setattr(wattpad_client.urllib.request, "build_opener", lambda *a, **k: FakeOpener())

    with pytest.raises(wattpad_client.WattpadError, match="truncada|comprimida inválida"):
        wattpad_client.fetch_story_page("1")


@pytest.mark.parametrize("encoding,compressor", [
    ("gzip", _gzip_bytes),
    ("deflate", lambda d: _deflate_bytes(d, raw=False)),
])
def test_urllib_compressed_excessive_expansion_rejected(monkeypatch: pytest.MonkeyPatch, encoding: str, compressor) -> None:
    _disable_requests(monkeypatch)
    bomb = compressor(b"a" * (wattpad_client.MAX_HTML_BYTES + 4096))

    class FakeOpener:
        def open(self, req, timeout=None):
            return FakeUrllibResponse(200, bomb, {"Content-Encoding": encoding})

    monkeypatch.setattr(wattpad_client.urllib.request, "build_opener", lambda *a, **k: FakeOpener())

    with pytest.raises(wattpad_client.WattpadError, match="demasiado grande"):
        wattpad_client.fetch_story_page("1")


def test_unsupported_content_encoding_is_rejected(monkeypatch: pytest.MonkeyPatch) -> None:
    _enable_fake_requests(monkeypatch)
    session = FakeSession(
        [FakeResponse(200, b"<html>ok</html>", headers={"Content-Encoding": "br"})]
    )

    with pytest.raises(wattpad_client.WattpadError, match="Codificación de respuesta no soportada"):
        wattpad_client.fetch_story_page("1", session=session)
