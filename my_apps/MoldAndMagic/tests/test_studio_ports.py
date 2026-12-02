"""Property 8: the chosen port is the lowest free one. Offline: 127.0.0.1 only, ports from the system's free pool."""

from __future__ import annotations

import socket
import tempfile
from pathlib import Path

import pytest
from hypothesis import given
from hypothesis import strategies as st
from studio_paths import StudioPaths
from studio_server import EXIT_NO_FREE_PORT, NoFreePort, StudioAlreadyRunning, create_server


def _free_ports(count: int) -> list[int]:
    """``count`` distinct ports that are free now (bound together, then released)."""
    sockets = []
    try:
        for _ in range(count):
            s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            s.bind(("127.0.0.1", 0))
            sockets.append(s)
        return [int(s.getsockname()[1]) for s in sockets]
    finally:
        for s in sockets:
            s.close()


class _App:
    def handle(self, request: object) -> object:  # pragma: no cover - never called
        raise AssertionError


@given(occupied=st.sets(st.integers(min_value=0, max_value=10), max_size=10))
def test_the_lowest_free_port_is_bound(occupied: set[int]) -> None:
    """**Property 8: The chosen port is the lowest free one**

    **Validates: Requirements 1.4**
    """
    ports = _free_ports(11)
    holders = []
    with tempfile.TemporaryDirectory() as tmp:
        paths = StudioPaths.discover(Path(tmp))
        try:
            for index in sorted(occupied):
                holder = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
                holder.bind(("127.0.0.1", ports[index]))
                holder.listen(1)
                holders.append(holder)
            server = create_server(_App(), paths, ports=ports, probe=lambda port, repository: False)  # type: ignore[arg-type]
            try:
                assert server.port == ports[min(set(range(11)) - occupied)]
            finally:
                server.server_close()
        finally:
            for holder in holders:
                holder.close()


def test_all_eleven_ports_taken_fails_with_code_4(tmp_path: Path) -> None:
    """**Validates: Requirements 1.4**"""
    ports = _free_ports(11)
    holders = []
    try:
        for port in ports:
            holder = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            holder.bind(("127.0.0.1", port))
            holder.listen(1)
            holders.append(holder)
        with pytest.raises(NoFreePort) as error:
            create_server(_App(), StudioPaths.discover(tmp_path), ports=ports, probe=lambda p, r: False)  # type: ignore[arg-type]
        assert error.value.exit_code == EXIT_NO_FREE_PORT == 4
    finally:
        for holder in holders:
            holder.close()


def test_a_taken_port_that_answers_as_this_studio_gives_code_3(tmp_path: Path) -> None:
    """**Validates: Requirements 1.4**"""
    (port,) = _free_ports(1)
    holder = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    holder.bind(("127.0.0.1", port))
    holder.listen(1)
    try:
        with pytest.raises(StudioAlreadyRunning) as error:
            create_server(_App(), StudioPaths.discover(tmp_path), ports=[port], probe=lambda p, r: True)  # type: ignore[arg-type]
        assert error.value.exit_code == 3
    finally:
        holder.close()
