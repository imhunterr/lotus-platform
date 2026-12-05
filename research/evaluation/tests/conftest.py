"""Make the evaluation modules importable from both the checkout and mutmut's copy.

The modules are script-style siblings (`import cohort`), not a package. When pytest
runs in the checkout this points at research/evaluation; under mutmut it points at
.mutmut, so the same tests exercise the mutated copies.
"""

from __future__ import annotations

import socket
import sys
from pathlib import Path

import pytest

EVALUATION = Path(__file__).resolve().parents[1]
if str(EVALUATION) not in sys.path:
    sys.path.insert(0, str(EVALUATION))


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    """Fail loudly if a test reaches the network instead of mocking ``requests``."""
    def blocked(*args, **kwargs):
        raise AssertionError(
            "tests must not open network connections; mock requests instead"
        )

    monkeypatch.setattr(socket.socket, "connect", blocked)
    monkeypatch.setattr(socket, "create_connection", blocked)
