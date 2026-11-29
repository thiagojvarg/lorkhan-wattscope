"""Pruebas del procesamiento de respuestas de Wattpad."""

from __future__ import annotations

import json

import pytest

from wattscope import processor


def _story_html(story: dict) -> str:
    context = {
        "state": {
            "loaderData": {
                "routes/story.$storyid": {
                    "story": story,
                }
            }
        }
    }
    return (
        "<html><body><script>"
        f"window.__remixContext = {json.dumps(context)};"
        "</script></body></html>"
    )


def _ld_json_html(payload) -> str:
    return (
        '<html><head><script type="application/ld+json">'
        f"{json.dumps(payload)}"
        "</script></head><body></body></html>"
    )


def test_process_response_extracts_remix_context() -> None:
    html = _story_html(
        {
            "id": 401131458,
            "title": "La Nueva Era Pokémon — Libro I",
            "author": {"name": "Thiago"},
            "readCount": 1234,
            "voteCount": 56,
            "commentCount": 7,
            "numParts": 8,
            "cover": "https://a.wattpad.com/cover.png",
            "completed": False,
            "draft": False,
        }
    )

    stats = processor.process_response(html)

    assert stats.story_id == 401131458
    assert stats.title == "La Nueva Era Pokémon — Libro I"
    assert stats.author_name == "Thiago"
    assert stats.read_count == 1234
    assert stats.vote_count == 56
    assert stats.comment_count == 7
    assert stats.num_parts == 8
    assert stats.publication_status == "En publicación"
    assert stats.cover_url == "https://a.wattpad.com/cover.png"


def test_parse_ld_json_accepts_list_and_article_type_list() -> None:
    html = _ld_json_html(
        [
            {"@type": "WebPage", "name": "irrelevante"},
            {
                "@type": ["Article", "CreativeWork"],
                "headline": "Título LD",
                "author": {"name": "Autora"},
                "commentCount": "9",
                "interactionStatistic": {
                    "@type": "InteractionCounter",
                    "interactionType": "https://schema.org/ReadAction",
                    "userInteractionCount": "42",
                },
            },
        ]
    )

    meta = processor.parse_ld_json(html)
    stats = processor.stats_from_ld_json(meta)

    assert stats.title == "Título LD"
    assert stats.author_name == "Autora"
    assert stats.comment_count == 9
    assert stats.read_count == 42


def test_interaction_count_supports_object_list_and_legacy_scalar() -> None:
    meta_object = {
        "interactionStatistic": {
            "interactionType": {"@type": "ReadAction"},
            "userInteractionCount": "10",
        }
    }
    meta_list = {
        "interactionStatistic": [
            {
                "interactionType": {"@type": "LikeAction"},
                "userInteractionCount": "99",
            },
            {
                "interactionType": "https://schema.org/ReadAction",
                "userInteractionCount": 123,
            },
            {
                "interactionType": "https://schema.org/ViewAction",
                "userInteractionCount": 77,
            },
            {
                "interactionType": {"@type": "WatchAction"},
                "userInteractionCount": 88,
            },
        ]
    }
    meta_simple = {"interactionStatistic": "77"}

    assert processor._interaction_count(meta_object) == 10
    assert processor._interaction_count(meta_list) == 123
    assert processor._interaction_count(meta_simple) == 77


def test_interaction_count_ignores_unknown_type_without_fallback() -> None:
    meta_unknown = {
        "interactionStatistic": [
            {
                "interactionType": {"@type": "LikeAction"},
                "userInteractionCount": "99",
            },
            {
                "interactionType": {"@type": "UnknownAction"},
                "userInteractionCount": "123",
            },
            {
                "interactionType": "ReadActionSomethingElse",
                "userInteractionCount": "77",
            },
        ]
    }
    meta_missing_type = {
        "interactionStatistic": {"userInteractionCount": "55"}
    }

    assert processor._interaction_count(meta_unknown) is None
    assert processor._interaction_count(meta_missing_type) is None


def test_process_response_falls_back_to_ld_json() -> None:
    html = _ld_json_html(
        {
            "@type": "Article",
            "headline": "Solo LD",
            "author": {"name": "Autora"},
            "commentCount": 3,
            "interactionStatistic": {
                "interactionType": "ReadAction",
                "userInteractionCount": 100,
            },
        }
    )

    stats = processor.process_response(html)

    assert stats.title == "Solo LD"
    assert stats.author_name == "Autora"
    assert stats.comment_count == 3
    assert stats.read_count == 100


def test_process_response_raises_on_invalid_payload() -> None:
    with pytest.raises(processor.ParseError):
        processor.process_response("<html><body>sin datos</body></html>")


def test_missing_fields_become_none() -> None:
    html = _story_html({"id": 1, "title": "Sin stats", "author": {"name": "A"}})

    stats = processor.process_response(html)

    assert stats.read_count is None
    assert stats.vote_count is None
    assert stats.comment_count is None
    assert stats.num_parts is None
    assert stats.publication_status is None
