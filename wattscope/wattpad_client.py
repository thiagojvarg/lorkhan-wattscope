"""Cliente Wattpad: única capa que se comunica con Wattpad.

Realiza la consulta HTTP directa a la página pública de la historia y devuelve
el HTML en bruto. No se envían credenciales de usuario ni se usa una API
oficial, pero la conexión sí llega a servidores de Wattpad y la librería HTTP
usada puede almacenar cookies durante la sesión del proceso. Todo el
conocimiento del endpoint vive aquí.
"""

from __future__ import annotations

import gzip
import io
import ipaddress
import socket
import urllib.error
import urllib.request
import zlib
from urllib.parse import urljoin, urlsplit, urlunsplit

try:  # requests es opcional: si no está instalado usamos urllib (stdlib)
    import requests  # type: ignore
    from requests.auth import AuthBase as _RequestsAuthBase  # type: ignore
except ImportError:  # pragma: no cover - depende del entorno del usuario
    requests = None  # el cliente caerá a urllib automáticamente
    _RequestsAuthBase = object

# --- Configuración del acceso a Wattpad (aislada a propósito) ---------------

STORY_PAGE_URL = "https://www.wattpad.com/story/{story_id}"
ALLOWED_STORY_HOSTS = {"www.wattpad.com", "wattpad.com"}
ALLOWED_IMAGE_HOSTS = {
    "a.wattpad.com",
    "img.wattpad.com",
    "www.wattpad.com",
    "wattpad.com",
}

# User-Agent de navegador común: Wattpad puede servir contenido distinto a
# clientes sin cabeceras típicas. No se envían credenciales de usuario; la
# sesión HTTP puede almacenar cookies durante la vida del proceso.
DEFAULT_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
    ),
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "es-ES,es;q=0.9,en;q=0.8",
}

TIMEOUT_SECONDS = 15
MAX_REDIRECTS = 5
MAX_HTML_BYTES = 2 * 1024 * 1024
MAX_IMAGE_BYTES = 5 * 1024 * 1024


class WattpadError(Exception):
    """Error al consultar Wattpad (conexión, HTTP o respuesta inválida)."""


if requests is not None:

    class _NoAuth(_RequestsAuthBase):
        """Evita que Requests use credenciales implícitas (.netrc/env)."""

        def __call__(self, r):  # noqa: ANN001
            return r

else:

    class _NoAuth:  # pragma: no cover - solo se usa con requests instalado
        pass


def normalize_story_id(raw_id: str) -> str:
    """Devuelve el ID numérico de la historia.

    Acepta un ID suelto ("401131458") o una URL completa de Wattpad
    ("https://www.wattpad.com/story/401131458-algo"). Lanza WattpadError
    si no contiene un ID numérico válido.
    """
    text = (raw_id or "").strip()
    if not text:
        raise WattpadError("El ID está vacío.")

    # Si es una URL, quedarnos con el segmento tras /story/
    if "/" in text:
        path = text.split("?", 1)[0].split("#", 1)[0]
        marker = "/story/"
        if marker in path:
            tail = path.rsplit(marker, 1)[1]
            text = tail.split("-", 1)[0]  # p.ej. "401131458-la-nueva-era..."
        else:
            text = path.rsplit("/", 1)[-1].split("-", 1)[0]

    if not text.isdigit():
        raise WattpadError(f"ID no válido: {raw_id!r}. Debe ser numérico.")
    return text


def _normalize_host(host: str | None) -> str:
    return (host or "").strip().lower().rstrip(".")


def _is_public_host(host: str) -> bool:
    """Rechaza hosts locales/privados/reservados para reducir riesgo SSRF."""
    normalized = _normalize_host(host)
    if not normalized or normalized == "localhost" or normalized.endswith(".local"):
        return False

    try:
        ip = ipaddress.ip_address(normalized)
    except ValueError:
        try:
            infos = socket.getaddrinfo(normalized, None)
        except OSError:
            return False
        seen = set()
        for info in infos:
            address = info[4][0]
            if address in seen:
                continue
            seen.add(address)
            try:
                ip = ipaddress.ip_address(address.split("%", 1)[0])
            except ValueError:
                return False
            if not ip.is_global:
                return False
        return bool(seen)

    return ip.is_global


def validate_remote_url(
    url: str,
    *,
    allowed_hosts: set[str],
    allowed_schemes: set[str] | None = None,
    purpose: str = "recurso remoto",
) -> str:
    """Valida y normaliza una URL remota antes de descargarla."""
    raw = (url or "").strip()
    if not raw:
        raise WattpadError(f"URL vacía para {purpose}.")

    try:
        parts = urlsplit(raw)
    except ValueError as exc:
        raise WattpadError(f"URL inválida para {purpose}: {raw!r}.") from exc

    scheme = (parts.scheme or "").lower()
    schemes = allowed_schemes or {"https"}
    if scheme not in schemes:
        allowed = ", ".join(sorted(schemes))
        raise WattpadError(
            f"Esquema no permitido para {purpose}: {scheme or '(sin esquema)'}. "
            f"Usá {allowed}."
        )

    host = _normalize_host(parts.hostname)
    if host not in {_normalize_host(h) for h in allowed_hosts}:
        raise WattpadError(
            f"Host no permitido para {purpose}: {parts.hostname or '(sin host)'}."
        )
    if not _is_public_host(host):
        raise WattpadError(f"Host no público para {purpose}: {host}.")

    if parts.username or parts.password:
        raise WattpadError(f"URL con credenciales no permitida para {purpose}.")

    path = parts.path or "/"
    normalized = parts._replace(
        scheme="https",
        netloc=host if parts.port is None else f"{host}:{parts.port}",
        path=path,
    )
    return urlunsplit(normalized)


def _iter_raw_chunks(response, *, chunk_size: int = 65536):
    """Itera bytes crudos sin descompresión automática del transporte."""
    raw = getattr(response, "raw", None)
    if raw is not None and hasattr(raw, "stream"):
        try:
            # urllib3: decode_content=False evita descompresión implícita.
            return raw.stream(chunk_size, decode_content=False)
        except TypeError:
            try:
                return raw.stream(chunk_size)
            except Exception:
                pass

    if hasattr(response, "iter_content"):
        return response.iter_content(chunk_size=chunk_size, decode_unicode=False)
    if hasattr(response, "read"):

        def _reader():
            while True:
                chunk = response.read(chunk_size)
                if not chunk:
                    break
                yield chunk

        return _reader()
    raise TypeError("Respuesta HTTP no soporta lectura por chunks.")


def _decompress_limited(data: bytes, encoding: str, max_bytes: int, purpose: str) -> bytes:
    """Descomprime gzip/deflate con límite estricto de salida."""
    enc = (encoding or "").lower().strip()
    if enc not in {"gzip", "x-gzip", "deflate"}:
        return data

    if enc in {"gzip", "x-gzip"}:
        decompressor = zlib.decompressobj(16 + zlib.MAX_WBITS)
    else:
        # deflate puede venir como zlib-wrapped o raw; elegimos según el primer bloque.
        decompressor = zlib.decompressobj()

    chunks: list[bytes] = []
    total = 0
    used_fallback = False
    stream = io.BytesIO(data)

    def _emit(out: bytes) -> None:
        nonlocal total
        if not out:
            return
        total += len(out)
        if total > max_bytes:
            raise WattpadError(
                f"Respuesta demasiado grande para {purpose} (>{max_bytes} bytes)."
            )
        chunks.append(out)

    def _decompress_block(block: bytes) -> None:
        nonlocal decompressor, used_fallback
        remaining = block
        while remaining:
            limit = max_bytes - total + 1
            if limit <= 0:
                raise WattpadError(
                    f"Respuesta demasiado grande para {purpose} (>{max_bytes} bytes)."
                )
            try:
                out = decompressor.decompress(remaining, limit)
            except zlib.error as exc:
                if enc == "deflate" and not used_fallback and total == 0 and not chunks:
                    used_fallback = True
                    decompressor = zlib.decompressobj(-zlib.MAX_WBITS)
                    continue
                raise WattpadError(
                    f"Respuesta comprimida inválida para {purpose}."
                ) from exc
            _emit(out)
            if decompressor.eof:
                # Ignorar cola extra tras fin de stream comprimido.
                remaining = b""
                break
            if decompressor.unconsumed_tail:
                remaining = decompressor.unconsumed_tail
                continue
            remaining = b""

    while True:
        block = stream.read(65536)
        if not block:
            break
        _decompress_block(block)
        if decompressor.eof:
            break

    if not decompressor.eof:
        while True:
            limit = max_bytes - total + 1
            if limit <= 0:
                raise WattpadError(
                    f"Respuesta demasiado grande para {purpose} (>{max_bytes} bytes)."
                )
            try:
                out = decompressor.flush(limit)
            except zlib.error as exc:
                raise WattpadError(
                    f"Respuesta comprimida inválida para {purpose}."
                ) from exc
            _emit(out)
            if not out:
                break

    return b"".join(chunks)


def _read_limited_body(response, max_bytes: int, purpose: str) -> bytes:
    """Lee el body con límite y descompresión controlada.

    La lectura se hace sobre bytes crudos y la descompresión se aplica una sola
    vez con límite de salida. Esto evita doble descompresión cuando Requests
    descomprime en el transporte y garantiza que el límite se aplique al
    contenido descomprimido.
    """
    headers = getattr(response, "headers", {}) or {}
    content_length = headers.get("Content-Length")
    if content_length:
        try:
            if int(content_length) > max_bytes:
                raise WattpadError(
                    f"Respuesta demasiado grande para {purpose} (>{max_bytes} bytes)."
                )
        except ValueError:
            pass

    raw = getattr(response, "raw", None)
    if raw is not None and hasattr(raw, "decode_content"):
        try:
            raw.decode_content = False
        except Exception:
            pass

    encoding = (headers.get("Content-Encoding") or "").lower().strip()
    chunks: list[bytes] = []
    total = 0
    for chunk in _iter_raw_chunks(response):
        if not chunk:
            continue
        total += len(chunk)
        if total > max_bytes:
            raise WattpadError(
                f"Respuesta demasiado grande para {purpose} (>{max_bytes} bytes)."
            )
        chunks.append(chunk)

    data = b"".join(chunks)
    if encoding in {"gzip", "x-gzip", "deflate"}:
        data = _decompress_limited(data, encoding, max_bytes, purpose)
    return data


def _get(
    url: str,
    session=None,
    *,
    allowed_hosts: set[str],
    max_bytes: int,
    purpose: str,
    allowed_schemes: set[str] | None = None,
) -> tuple[int, bytes, str]:
    """GET interno con validación de URL, redirecciones y tamaño máximo.

    Devuelve ``(status_code, body_bytes, final_url)``. Usa ``requests`` si está
    disponible; si no, cae a ``urllib`` (stdlib) con un opener sin redirecciones
    automáticas para poder validar cada salto.
    """
    current_url = validate_remote_url(
        url, allowed_hosts=allowed_hosts, allowed_schemes=allowed_schemes, purpose=purpose
    )

    if requests is not None:
        sess = session or requests.Session()
        for _ in range(MAX_REDIRECTS + 1):
            try:
                response = sess.get(
                    current_url,
                    headers=DEFAULT_HEADERS,
                    timeout=TIMEOUT_SECONDS,
                    allow_redirects=False,
                    stream=True,
                    auth=_NoAuth(),
                )
            except requests.exceptions.Timeout as exc:
                raise WattpadError(
                    f"Tiempo de espera agotado al conectar con Wattpad ({exc})."
                ) from exc
            except requests.exceptions.RequestException as exc:
                raise WattpadError(f"Error de conexión con Wattpad: {exc}") from exc

            try:
                status = int(response.status_code)
                if 300 <= status < 400:
                    location = response.headers.get("Location")
                    if not location:
                        raise WattpadError(
                            f"Redirección inválida sin Location para {purpose}."
                        )
                    current_url = validate_remote_url(
                        urljoin(current_url, location),
                        allowed_hosts=allowed_hosts,
                        allowed_schemes=allowed_schemes,
                        purpose=purpose,
                    )
                    continue

                body = _read_limited_body(response, max_bytes, purpose)
                return status, body, current_url
            finally:
                response.close()

        raise WattpadError(f"Demasiadas redirecciones para {purpose}.")

    # --- Fallback con urllib (solo librería estándar) -----------------------
    opener = urllib.request.build_opener(
        urllib.request.ProxyHandler({}),
        urllib.request.HTTPRedirectHandler(),  # no seguir redirects automáticos
        urllib.request.HTTPSHandler(),
        urllib.request.HTTPHandler(),
    )

    class _NoRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, req, fp, code, msg, headers, newurl):  # noqa: ANN001
            return None

    opener = urllib.request.build_opener(
        urllib.request.ProxyHandler({}),
        _NoRedirect(),
        urllib.request.HTTPSHandler(),
        urllib.request.HTTPHandler(),
    )

    for _ in range(MAX_REDIRECTS + 1):
        req = urllib.request.Request(current_url, headers=DEFAULT_HEADERS)
        try:
            with opener.open(req, timeout=TIMEOUT_SECONDS) as resp:
                status = getattr(resp, "status", resp.getcode())
                body = _read_limited_body(resp, max_bytes, purpose)
                return status, body, current_url
        except urllib.error.HTTPError as exc:
            status = exc.code
            if 300 <= status < 400:
                location = exc.headers.get("Location")
                if not location:
                    raise WattpadError(
                        f"Redirección inválida sin Location para {purpose}."
                    ) from exc
                current_url = validate_remote_url(
                    urljoin(current_url, location),
                    allowed_hosts=allowed_hosts,
                    allowed_schemes=allowed_schemes,
                    purpose=purpose,
                )
                continue
            return status, b"", current_url
        except urllib.error.URLError as exc:
            reason = getattr(exc, "reason", exc)
            raise WattpadError(f"Error de conexión con Wattpad: {reason}") from exc
        except TimeoutError as exc:
            raise WattpadError(
                "Tiempo de espera agotado al conectar con Wattpad."
            ) from exc

    raise WattpadError(f"Demasiadas redirecciones para {purpose}.")


def fetch_story_page(story_id: str, session=None) -> str:
    """Descarga el HTML de la página pública de la historia.

    :param story_id: ID numérico (o URL) de la historia.
    :param session: sesión ``requests`` opcional (permitida solo si la
                    librería está instalada; se ignora con urllib).
    :return: cuerpo HTML de la página como ``str``.
    :raises WattpadError: en errores de conexión, HTTP o decodificación.
    """
    clean_id = normalize_story_id(story_id)
    url = STORY_PAGE_URL.format(story_id=clean_id)

    status, body, _final_url = _get(
        url,
        session=session,
        allowed_hosts=ALLOWED_STORY_HOSTS,
        max_bytes=MAX_HTML_BYTES,
        purpose="la página de la historia",
    )

    if status == 404:
        raise WattpadError(f"No existe la historia con ID {clean_id} (404).")
    if status != 200:
        raise WattpadError(f"Wattpad respondió con código HTTP {status}.")

    try:
        html = body.decode("utf-8", errors="replace")
    except Exception as exc:  # pragma: no cover - raro, pero defensivo
        raise WattpadError(f"Respuesta ilegible de Wattpad: {exc}") from exc

    if not html or "<html" not in html.lower():
        raise WattpadError("Respuesta inesperada de Wattpad (no parece HTML).")
    return html


def fetch_image(url: str, session=None) -> bytes:
    """Descarga una imagen (p. ej. la portada) y devuelve sus bytes.

    Valida esquema, host permitido, redirecciones y tamaño máximo antes de
    aceptar la respuesta. Lanza WattpadError si la descarga falla; la UI lo
    trata como error menor.
    """
    safe_url = validate_remote_url(
        url,
        allowed_hosts=ALLOWED_IMAGE_HOSTS,
        purpose="la portada",
    )
    status, body, _final_url = _get(
        safe_url,
        session=session,
        allowed_hosts=ALLOWED_IMAGE_HOSTS,
        max_bytes=MAX_IMAGE_BYTES,
        purpose="la portada",
    )
    if status != 200 or not body:
        raise WattpadError(f"No se pudo descargar la imagen (HTTP {status}).")
    return body
