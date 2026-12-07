"""Frozen exit-code and JSON envelope contract tests (Phase 5 Wave 1)."""

from ovid.errors import (
    EXIT_AMBIGUOUS_DRIVE,
    EXIT_BATCH_HAD_FAILURES,
    EXIT_DATA_DISC,
    EXIT_DRIVE_BUSY,
    EXIT_MOUNT_REFUSED,
    EXIT_NO_DISC,
    EXIT_OK,
    EXIT_UNPARSEABLE_BD,
    EXIT_UNREADABLE,
    error_envelope,
)


def test_frozen_exit_codes_are_unique_and_match_contract() -> None:
    expected = {
        EXIT_OK: 0,
        EXIT_NO_DISC: 10,
        EXIT_UNREADABLE: 11,
        EXIT_DATA_DISC: 12,
        EXIT_MOUNT_REFUSED: 13,
        EXIT_DRIVE_BUSY: 14,
        EXIT_AMBIGUOUS_DRIVE: 15,
        EXIT_UNPARSEABLE_BD: 16,
        EXIT_BATCH_HAD_FAILURES: 20,
    }
    assert len(expected) == 9
    for const, val in expected.items():
        assert const == val


def test_error_envelope_shape() -> None:
    env = error_envelope("unparseable_bd", "UDF ISO", "Mount it first.")
    assert env == {
        "ok": False,
        "error": {
            "class": "unparseable_bd",
            "message": "UDF ISO",
            "fix": "Mount it first.",
        },
    }
