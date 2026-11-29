"""Procesamiento: interpreta la respuesta de Wattpad y prepara los datos.

Extrae el JSON embebido que la página pública de la historia incluye en
``window.__remixContext`` (estructura actual del sitio, 2025-2026) y, como
respaldo, los metadatos ``application/ld+json``. El resultado es un
``StoryStats`` con campos tipados; cualquier dato no disponible queda ``None``
(nunca se inventa).
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from typing import Any, Optional


class ParseError(Exception):
    """La respuesta recibida no contiene datos válidos de una historia."""


@dataclass
class StoryStats:
    """Estadísticas normalizadas de una historia de Wattpad."""

    story_id: Optional[int] = None
    title: Optional[str] = None
    author_name: Optional[str] = None
    read_count: Optional[int] = None
    vote_count: Optional[int] = None
    comment_count: Optional[int] = None
    num_parts: Optional[int] = None
    cover_url: Optional[str] = None
    # Estado de publicación derivado de los flags "draft"/"completed":
    #   "En publicación" | "Completada" | "Borrador" | None si no hay datos
    publication_status: Optional[str] = None
    url: Optional[str] = None


# --- Extracción de bloques JSON desde el HTML --------------------------------

_REMIX_PREFIX = "window.__remixContext = "
_LD_JSON_RE = re.compile(
    r'<script[^>]*type="application/ld\+json"[^>]*>(.*?)</script>',
    re.DOTALL | re.IGNORECASE,
)


def _extract_balanced_object(text: str, start: int) -> str:
    """Corta el objeto JSON balanceado que empieza en ``text[start] == '{'``.

    Respeta cadenas entrecomilladas y escapes para no detenerse en una llave
    aparecida dentro de un valor de texto.
    """
    depth = 0
    in_string = False
    escape = False
    for idx in range(start, len(text)):
        ch = text[idx]
        if in_string:
            if escape:
                escape = False
            elif ch == "\\":
                escape = True
            elif ch == '"':
                in_string = False
        else:
            if ch == '"':
                in_string = True
            elif ch == "{":
                depth += 1
            elif ch == "}":
                depth -= 1
                if depth == 0:
                    return text[start : idx + 1]
    raise ParseError("Bloque JSON incompleto en la respuesta.")


def parse_remix_context(html: str) -> dict:
    """Devuelve el objeto ``window.__remixContext`` embebido en el HTML."""
    marker = html.find(_REMIX_PREFIX)
    if marker == -1:
        raise ParseError("No se encontró el bloque de datos de la historia.")
    brace = html.find("{", marker)
    if brace == -1:
        raise ParseError("Bloque de datos malformado.")
    try:
        return json.loads(_extract_balanced_object(html, brace))
    except json.JSONDecodeError as exc:
        raise ParseError(f"Datos embebidos no válidos: {exc}") from exc


def find_story_dict(context: dict) -> dict:
    """Localiza el diccionario de la historia dentro del contexto.

    Ruta habitual: state.loaderData["routes/story.$storyid"].story. Se busca
    por clave "story" en cualquier nivel como red de seguridad ante cambios
    menores de estructura.
    """
    loader = context.get("state", {}).get("loaderData", {})
    if isinstance(loader, dict):
        for value in loader.values():
            if isinstance(value, dict) and isinstance(value.get("story"), dict):
                return value["story"]

    def _search(node: Any) -> Optional[dict]:
        if isinstance(node, dict):
            story = node.get("story")
            if isinstance(story, dict) and ("title" in story or "readCount" in story):
                return story
            for child in node.values():
                found = _search(child)
                if found is not None:
                    return found
        elif isinstance(node, list):
            for child in node:
                found = _search(child)
                if found is not None:
                    return found
        return None

    found = _search(context)
    if found is None:
        raise ParseError("La respuesta no contiene datos de una historia.")
    return found


def parse_ld_json(html: str) -> dict:
    """Alternativa de respaldo: primer bloque ld+json tipo Article.

    Acepta objetos sueltos o listas de objetos; ignora entradas no-dict y
    bloques JSON inválidos para ser tolerante con variaciones del markup.
    """
    for match in _LD_JSON_RE.finditer(html):
        try:
            data = json.loads(match.group(1).strip())
        except json.JSONDecodeError:
            continue

        candidates = data if isinstance(data, list) else [data]
        for candidate in candidates:
            if not isinstance(candidate, dict):
                continue
            item_type = candidate.get("@type")
            if item_type == "Article" or (
                isinstance(item_type, list) and "Article" in item_type
            ):
                return candidate
    raise ParseError("No se encontraron metadatos ld+json válidos.")


# --- Construcción de StoryStats ----------------------------------------------


def _as_int(value: Any) -> Optional[int]:
    """Entero solo si el valor existe y es numérico; nunca se inventa."""
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, str) and value.strip().lstrip("-").isdigit():
        return int(value.strip())
    return None


def _publication_status(story: dict) -> Optional[str]:
    draft = story.get("draft")
    completed = story.get("completed")
    if draft is True:
        return "Borrador"
    if completed is True:
        return "Completada"
    if completed is False and draft is False:
        return "En publicación"
    return None  # Sin información suficiente


def stats_from_story_dict(story: dict) -> StoryStats:
    parts = story.get("parts")
    num_parts = _as_int(story.get("numParts"))
    if num_parts is None and isinstance(parts, list):
        num_parts = len(parts)

    author = story.get("author") or {}
    author_name = author.get("name") if isinstance(author, dict) else None
    if not author_name:
        user = story.get("user") or {}
        author_name = user.get("name") if isinstance(user, dict) else None

    return StoryStats(
        story_id=_as_int(story.get("id")),
        title=(story.get("title") or None),
        author_name=author_name,
        read_count=_as_int(story.get("readCount")),
        vote_count=_as_int(story.get("voteCount")),
        comment_count=_as_int(story.get("commentCount")),
        num_parts=num_parts,
        cover_url=(story.get("cover") or None),
        publication_status=_publication_status(story),
        url=(story.get("url") or None),
    )


def _interaction_count(meta: dict) -> Optional[int]:
    """Extrae lecturas desde interactionStatistic.

    Acepta forma escalar legacy (compatibilidad) o entradas estructuradas
    (objeto/lista) solo cuando el tipo de interacción es conocido como lectura/
    visualización. No interpreta contadores con tipo desconocido.
    """
    stats = meta.get("interactionStatistic")
    if stats is None:
        return None

    # Compatibilidad escalar legacy: interactionStatistic como número/string.
    if isinstance(stats, (int, str)) and not isinstance(stats, bool):
        return _as_int(stats)

    if isinstance(stats, dict):
        candidates = [stats]
    elif isinstance(stats, list):
        candidates = stats
    else:
        return None

    for stat in candidates:
        if not isinstance(stat, dict):
            continue

        interaction = stat.get("interactionType")
        if isinstance(interaction, dict):
            interaction = interaction.get("@type") or interaction.get("name")
        interaction_name = str(interaction or "").strip().lower()
        if not interaction_name:
            continue

        known_read_type = any(
            key in interaction_name
            for key in ("readaction", "viewaction", "watchaction", "read", "view", "watch")
        )
        if not known_read_type:
            continue

        count = _as_int(stat.get("userInteractionCount"))
        if count is not None:
            return count
    return None


def stats_from_ld_json(meta: dict) -> StoryStats:
    """Respaldo con los metadatos ld+json (menos completo: sin nº de partes)."""
    author = meta.get("author") or {}
    author_name = author.get("name") if isinstance(author, dict) else None
    cover = meta.get("image") or meta.get("thumbnailUrl")
    return StoryStats(
        title=(meta.get("headline") or meta.get("name") or None),
        author_name=author_name,
        read_count=_interaction_count(meta),
        comment_count=_as_int(meta.get("commentCount")),
        cover_url=cover if isinstance(cover, str) else None,
        url=(meta.get("url") or None),
        # Votos, partes y estado de publicación no están en ld+json: None.
    )


def process_response(html: str) -> StoryStats:
    """Punto de entrada del procesamiento: HTML de la página → StoryStats.

    Intenta primero el JSON embebido completo y, si falla, los metadatos
    ld+json. Lanza ParseError si ninguna fuente aporta datos válidos.
    """
    try:
        story = find_story_dict(parse_remix_context(html))
        stats = stats_from_story_dict(story)
        if stats.title or stats.read_count is not None:
            return stats
    except ParseError:
        pass

    try:
        return stats_from_ld_json(parse_ld_json(html))
    except ParseError as exc:
        raise ParseError(
            "No se pudieron interpretar los datos de la historia "
            f"(Wattpad pudo cambiar su estructura: {exc})."
        ) from exc
