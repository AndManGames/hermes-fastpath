import pytest
from fastpath import admission
from fastpath.admission import Admissions
from fastpath.config import Settings


@pytest.mark.parametrize(
    ("admitted", "turn", "accepted"),
    [
        ("hi", "hi", True),
        ("hi", "hey", False),
        ("", "hi", False),
        ("", '"hi"\n[User sent audio: test]', True),
        ('"hi"\n[User sent audio: test]', '"hi"\n[User sent audio: test]', False),
    ],
)
def test_one_use_matching_receipt(admitted, turn, accepted):
    gate = Admissions(Settings())
    gate.admit("s", "gadget", "a", "c", "id", admitted)
    assert bool(gate.take("s", "gadget", "a", "c", turn)) == accepted
    assert gate.take("s", "gadget", "a", "c", turn) is None


@pytest.mark.parametrize("delay", [1, 61])
def test_overlapping_audio_cannot_borrow_a_newer_token(monkeypatch, delay):
    gate = Admissions(Settings())
    monkeypatch.setattr(admission, "monotonic", lambda: 0)
    gate.admit("s", "gadget", "a", "c", "first", "")
    monkeypatch.setattr(admission, "monotonic", lambda: delay)
    gate.admit("s", "gadget", "a", "c", "second", "")
    for _ in range(2):
        receipt = gate.take(
            "s", "gadget", "a", "c", '"Add tea to my shopping list"\n[User sent audio: test]'
        )
        assert receipt and not receipt.message_id
    assert not gate.receipts


def test_capacity_does_not_restore_voice_write_authority():
    gate = Admissions(Settings())
    for key in range(257):
        gate.admit(str(key), "gadget", "a", "c", key, "")
    gate.admit("0", "gadget", "a", "c", "new", "")
    assert len(gate.receipts) == 256
    assert not gate.take("0", "gadget", "a", "c", '"hi"\n[User sent audio: test]').message_id


def test_expiry_and_isolation(monkeypatch):
    gate = Admissions(Settings())
    monkeypatch.setattr(admission, "monotonic", lambda: 0)
    gate.admit("s", "gadget", "a", "c", "id", "hi")
    assert not gate.take("other", "gadget", "a", "c", "hi")
    assert not gate.take("s", "gadget", "b", "c", "hi")
    gate.admit("s", "gadget", "a", "c", "id", "hi")
    monkeypatch.setattr(admission, "monotonic", lambda: 61)
    assert not gate.take("s", "gadget", "a", "c", "hi")
