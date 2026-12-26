"""Unit tests — state machine (pure logic, no DB).

Per Phase 7 §1.5 (documents state machine) and Sprint 2 brief.
"""

from __future__ import annotations

import pytest

from docintel_api.kernel.errors import InvalidStateTransition
from docintel_api.modules.documents.models import DOCUMENT_STATES
from docintel_api.modules.documents.services import StatusMachine


# All legal forward transitions (from -> set of valid `to`).
_LEGAL = {
    "pending_upload": {"queued", "failed"},
    "queued": {"scanning", "failed"},
    "scanning": {"metadata_extracted", "failed", "quarantined"},
    "metadata_extracted": {"ready", "failed"},
    "ready": {"failed"},
    "failed": {"queued"},
    "quarantined": set(),  # terminal
}


def test_all_states_in_machine() -> None:
    """Every state listed in the model constant must be reachable."""
    for s in DOCUMENT_STATES:
        # Either it's a legal source, or it's terminal and has no outgoing.
        assert s in _LEGAL


def test_legal_transitions() -> None:
    for from_state, allowed in _LEGAL.items():
        for to_state in allowed:
            assert StatusMachine.can_transition(from_state, to_state) is True
            StatusMachine.assert_can_transition(from_state, to_state)  # no raise


def test_illegal_transitions() -> None:
    """Cross-product of (state, state) minus legal transitions must fail."""
    for from_state in DOCUMENT_STATES:
        for to_state in DOCUMENT_STATES:
            if to_state in _LEGAL[from_state]:
                continue
            # Same-state transition is also illegal.
            assert StatusMachine.can_transition(from_state, to_state) is False
            with pytest.raises(InvalidStateTransition):
                StatusMachine.assert_can_transition(from_state, to_state)


def test_quarantined_is_terminal() -> None:
    assert StatusMachine.is_terminal("quarantined") is True
    assert StatusMachine.is_terminal("ready") is False
    assert StatusMachine.is_terminal("failed") is False  # retryable


def test_unknown_state_rejected() -> None:
    assert StatusMachine.can_transition("pending_upload", "uploading") is False
    assert StatusMachine.can_transition("__unknown__", "ready") is False
    assert StatusMachine.can_transition("pending_upload", "__unknown__") is False


def test_no_skip_forward_transitions() -> None:
    """Workers must not skip stages (e.g. queued → ready)."""
    assert StatusMachine.can_transition("queued", "ready") is False
    assert StatusMachine.can_transition("scanning", "ready") is False
    assert StatusMachine.can_transition("pending_upload", "scanning") is False


def test_no_backward_transitions() -> None:
    """No stage can go backward to a previous stage (other than via failed)."""
    assert StatusMachine.can_transition("ready", "scanning") is False
    assert StatusMachine.can_transition("metadata_extracted", "scanning") is False
    assert StatusMachine.can_transition("scanning", "queued") is False
