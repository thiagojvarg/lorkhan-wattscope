"""Configuración común para pruebas."""

from __future__ import annotations

import pytest

try:
    import PySide6  # noqa: F401
except Exception as exc:  # pragma: no cover - depende del entorno
    pytest.skip(f"PySide6 no disponible: {exc}", allow_module_level=True)
