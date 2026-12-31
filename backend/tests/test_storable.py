"""Text from a PDF that the database cannot store is replaced, never fatal."""

from app.scans import storable


def test_nul_and_lone_surrogates_are_replaced_everywhere() -> None:
    dirty = {"a\x00": ["x\x00y", {"b": "\ud800"}], "n": 3, "ok": "café 😀", "none": None}
    assert storable(dirty) == {
        "a\ufffd": ["x\ufffdy", {"b": "\ufffd"}],
        "n": 3,
        "ok": "café 😀",
        "none": None,
    }
