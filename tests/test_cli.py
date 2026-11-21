from __future__ import annotations

from salt.cli import build_parser


def _parse(argv):
    return build_parser().parse_args(argv)


def test_prove_splits_role_from_command():
    """pipeline.RECEIPT.1"""
    # pipeline.RECEIPT.1
    args = _parse(["prove", "p:f", "tests", "--as", "implementer", "--", "pytest", "-q"])
    assert args.as_role == "implementer"
    assert args.command == ["pytest", "-q"]


def test_prove_without_a_role_still_takes_a_command():
    # pipeline.RECEIPT.1
    args = _parse(["prove", "p:f", "spec", "--", "python", "-m", "pytest"])
    assert args.as_role is None
    assert args.command == ["python", "-m", "pytest"]


def test_prove_with_no_command_is_empty():
    # pipeline.RECEIPT.1
    args = _parse(["prove", "p:f", "spec"])
    assert args.command == []


def test_phase_accepts_a_role():
    # pipeline.PHASE.4
    args = _parse(["phase", "p:f", "implement", "--state", "blocked", "--as", "implementer"])
    assert args.state == "blocked"
    assert args.as_role == "implementer"


def test_claim_takes_a_ttl():
    # pipeline.CLAIM.3
    args = _parse(["claim", "p:f", "implement", "--as", "implementer", "--ttl", "600"])
    assert args.ttl == 600
    assert args.as_role == "implementer"


def test_coordinator_actions_parse():
    # console.SETTINGS.1
    assert _parse(["coordinator", "status"]).action == "status"
    assert _parse(["coordinator", "set-interval", "120"]).seconds == 120
    assert _parse(["coordinator", "disable"]).action == "disable"
