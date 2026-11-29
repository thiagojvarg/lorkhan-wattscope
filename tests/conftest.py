"""Configuración común para pruebas."""

from __future__ import annotations

import socket

import pytest


@pytest.fixture(autouse=True)
def _block_real_network(monkeypatch: pytest.MonkeyPatch) -> None:
    """Evita conexiones de red reales durante las pruebas.

    Las pruebas HTTP deben usar transportes simulados. Si algún test intenta
    abrir un socket real, fallará explícitamente.
    """

    def _guard(*args, **kwargs):  # noqa: ANN002, ANN003
        raise AssertionError("Conexión de red real bloqueada durante tests")

    monkeypatch.setattr(socket, "socket", _guard)
    monkeypatch.setattr(socket, "create_connection", _guard)
