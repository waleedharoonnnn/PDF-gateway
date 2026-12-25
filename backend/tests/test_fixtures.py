from tests.conftest import ATTACKS, GENERATED
from tests.make_fixtures import FIXTURE_BUILDERS


def test_generated_fixtures_are_current() -> None:
    for name, build in FIXTURE_BUILDERS.items():
        assert (GENERATED / name).read_bytes() == build(), (
            f"{name} is stale: run `uv run python -m tests.make_fixtures`"
        )


def test_user_attack_files_present() -> None:
    names = {p.name for p in ATTACKS.glob("*.pdf")}
    assert names == {
        "font_mapping.pdf",
        "reading_order.pdf",
        "actualtext.pdf",
        "invisible_text.pdf",
    }
