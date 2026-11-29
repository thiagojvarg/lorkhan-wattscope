"""Cliente Wattpad: única capa que se comunica con Wattpad.

Realiza la consulta HTTP directa (sin credenciales) a la página pública de la
historia y devuelve el HTML en bruto. Todo el conocimiento del endpoint vive
aquí: si Wattpad cambia su método de consulta, solo hay que modificar este
módulo (o sustituirlo por otro cliente con la misma interfaz).
"""

from __future__ import annotations

import gzip
import io
import urllib.error
import urllib.request

try:  # requests es opcional: si no está instalado usamos urllib (stdlib)
    import requests  # type: ignore
except ImportError:  # pragma: no cover - depende del entorno del usuario
    requests = None  # el cliente caerá a urllib automáticamente

# --- Configuración del acceso a Wattpad (aislada a propósito) ---------------

STORY_PAGE_URL = "https://www.wattpad.com/story/{story_id}"

# User-Agent de un navegador común: Wattpad sirve contenido distinto (o
# bloquea) a clientes sin cabeceras de navegador. No se usan cookies ni
# credenciales: solo páginas públicas.
DEFAULT_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
    ),
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "es-ES,es;q=0.9,en;q=0.8",
}

TIMEOUT_SECONDS = 15


class WattpadError(Exception):
    """Error al consultar Wattpad (conexión, HTTP o respuesta inválida)."""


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


def _get(url: str, session=None):
    """GET interno que funciona con o sin ``requests``.

    Devuelve ``(status_code, body_bytes)``. Usa la librería ``requests`` si
    está disponible; si no, cae a ``urllib`` (stdlib), para que la app
    funcione sin instalar dependencias externas.
    """
    if requests is not None:
        sess = session or requests.Session()
        try:
            response = sess.get(url, headers=DEFAULT_HEADERS, timeout=TIMEOUT_SECONDS)
        except requests.exceptions.Timeout as exc:
            raise WattpadError(
                f"Tiempo de espera agotado al conectar con Wattpad ({exc})."
            ) from exc
        except requests.exceptions.RequestException as exc:
            raise WattpadError(f"Error de conexión con Wattpad: {exc}") from exc
        return response.status_code, response.content

    # --- Fallback con urllib (solo librería estándar) -----------------------
    req = urllib.request.Request(url, headers=DEFAULT_HEADERS)
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT_SECONDS) as resp:
            data = resp.read()
            if resp.headers.get("Content-Encoding", "").lower() == "gzip":
                data = gzip.GzipFile(fileobj=io.BytesIO(data)).read()
            return getattr(resp, "status", resp.getcode()), data
    except urllib.error.HTTPError as exc:
        return exc.code, b""
    except urllib.error.URLError as exc:
        reason = getattr(exc, "reason", exc)
        raise WattpadError(f"Error de conexión con Wattpad: {reason}") from exc
    except TimeoutError as exc:
        raise WattpadError(
            "Tiempo de espera agotado al conectar con Wattpad."
        ) from exc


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

    status, body = _get(url, session=session)

    if status == 404:
        raise WattpadError(
            f"No existe la historia con ID {clean_id} (404)."
        )
    if status != 200:
        raise WattpadError(
            f"Wattpad respondió con código HTTP {status}."
        )

    try:
        html = body.decode("utf-8", errors="replace")
    except Exception as exc:  # pragma: no cover - raro, pero defensivo
        raise WattpadError(f"Respuesta ilegible de Wattpad: {exc}") from exc

    if not html or "<html" not in html.lower():
        raise WattpadError("Respuesta inesperada de Wattpad (no parece HTML).")
    return html


def fetch_image(url: str, session=None) -> bytes:
    """Descarga una imagen (p. ej. la portada) y devuelve sus bytes.

    Lanza WattpadError si la descarga falla; la UI lo trata como error
    menor (muestra la URL en texto plano en lugar de romper la consulta).
    """
    status, body = _get(url, session=session)
    if status != 200 or not body:
        raise WattpadError(f"No se pudo descargar la imagen (HTTP {status}).")
    return body
