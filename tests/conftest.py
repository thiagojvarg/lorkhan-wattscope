"""Configuración común para pruebas."""

from __future__ import annotations

import socket

import pytest


# IPs públicas simuladas (nunca se conectan: socket está bloqueado en tests).
_PUBLIC_DNS = {
    "www.wattpad.com": "93.184.216.34",
    "wattpad.com": "93.184.216.35",
    "a.wattpad.com": "93.184.216.36",
    "img.wattpad.com": "93.184.216.37",
}


@pytest.fixture(autouse=True)
def _block_real_network(monkeypatch: pytest.MonkeyPatch) -> None:
    """Evita DNS/conexiones reales durante las pruebas.

    Los tests deben usar transportes simulados y hosts/IPs simuladas. Si algún
    test intenta resolver DNS real o abrir un socket real, fallará.
    """

    def _guard_socket(*args, **kwargs):  # noqa: ANN002, ANN003
        raise AssertionError("Conexión de red real bloqueada durante tests")

    def _guard_create_connection(*args, **kwargs):  # noqa: ANN002, ANN003
        raise AssertionError("Conexión de red real bloqueada durante tests")

    def _fake_getaddrinfo(host, port, family=0, type=0, proto=0, flags=0):  # noqa: ANN001
        host_s = str(host).lower().rstrip(".")
        if host_s in _PUBLIC_DNS:
            ip = _PUBLIC_DNS[host_s]
            return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (ip, port or 0))]
        if host_s in {"localhost"}:
            return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("127.0.0.1", port or 0))]
        raise AssertionError(f"DNS real bloqueado durante tests: {host}")

    monkeypatch.setattr(socket, "socket", _guard_socket)
    monkeypatch.setattr(socket, "create_connection", _guard_create_connection)
    monkeypatch.setattr(socket, "getaddrinfo", _fake_getaddrinfo)
