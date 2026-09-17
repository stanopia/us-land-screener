"""Block all network access during tests.

An autouse fixture replaces ``socket.socket`` with a callable that raises, so any
code path that opens a socket fails loudly. requests -> urllib3 ->
socket.create_connection -> socket.socket, so patching socket.socket is enough
to catch outbound HTTP. No pytest-socket dependency.
"""

from __future__ import annotations

import socket

import pytest


class NetworkBlocked(OSError):
    """Raised when test code tries to open a socket."""


@pytest.fixture(autouse=True)
def _no_network(monkeypatch):
    def _blocked(*args, **kwargs):
        raise NetworkBlocked("network access is disabled during tests")

    monkeypatch.setattr(socket, "socket", _blocked)
    yield
