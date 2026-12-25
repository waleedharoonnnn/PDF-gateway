"""Optional content (layer) check: layers that are off by default and the pages using them."""

from scanner.config import ScannerSettings
from scanner.models import FindingType, Severity
from tests.conftest import of_type, page_checks
from tests.pdfgen import HELVETICA, Page, build_pdf, form_xobject

LAYER = FindingType.HIDDEN_LAYER
OCG = b"<< /Type /OCG /Name (Secret notes) >>"
MARKED = "/OC /oc1 BDC BT /F1 14 Tf 72 700 Td (Layer words) Tj ET EMC"


def _layers(pdf: bytes, settings: ScannerSettings, page: int = 1):
    findings, errors = page_checks(pdf, settings, page)
    assert errors == []
    return of_type(findings, LAYER)


def _doc(catalog: str, content: str = MARKED, props: str = "/oc1 @ocg") -> bytes:
    page = Page(content=content, resources=f"/Properties << {props} >>")
    return build_pdf([page], {"ocg": OCG}, catalog)


def test_off_layer_used_on_page(settings: ScannerSettings) -> None:
    found = _layers(_doc("/OCProperties << /OCGs [@ocg] /D << /OFF [@ocg] >> >>"), settings)
    assert len(found) == 1
    f = found[0]
    assert f.severity == Severity.MEDIUM and f.box is None
    assert f.evidence == {"used_in": "content", "layers": "Secret notes"}


def test_base_state_off(settings: ScannerSettings) -> None:
    pdf = _doc("/OCProperties << /OCGs [@ocg] /D << /BaseState /OFF >> >>")
    assert len(_layers(pdf, settings)) == 1


def test_layer_that_is_on_passes(settings: ScannerSettings) -> None:
    assert _layers(_doc("/OCProperties << /OCGs [@ocg] /D << /ON [@ocg] >> >>"), settings) == []
    pdf = _doc("/OCProperties << /OCGs [@ocg] /D << /BaseState /OFF /ON [@ocg] >> >>")
    assert _layers(pdf, settings) == []


def test_membership_dictionary(settings: ScannerSettings) -> None:
    page = Page(content=MARKED, resources="/Properties << /oc1 @md >>")
    pdf = build_pdf(
        [page],
        {"ocg": OCG, "md": b"<< /Type /OCMD /OCGs [@ocg] /P /AllOn >>"},
        "/OCProperties << /OCGs [@ocg] /D << /OFF [@ocg] >> >>",
    )
    assert [f.evidence["layers"] for f in _layers(pdf, settings)] == ["Secret notes"]


def test_xobject_in_off_layer(settings: ScannerSettings) -> None:
    form = form_xobject("BT /F1 10 Tf 0 0 Td (Form words) Tj ET", (0, 0, 300, 50), "/F1 @helv")
    form = form.replace(b"/Type /XObject", b"/Type /XObject /OC @ocg", 1)
    page = Page(content="q 1 0 0 1 72 400 cm /Fx Do Q", resources="/XObject << /Fx @fx >>")
    pdf = build_pdf(
        [page],
        {"ocg": OCG, "helv": HELVETICA, "fx": form},
        "/OCProperties << /OCGs [@ocg] /D << /OFF [@ocg] >> >>",
    )
    assert [f.evidence["used_in"] for f in _layers(pdf, settings)] == ["xobject"]


def test_only_pages_that_use_the_layer(settings: ScannerSettings) -> None:
    pages = [
        Page(content=MARKED, resources="/Properties << /oc1 @ocg >>"),
        Page.text_lines(["A page without layers"]),
    ]
    pdf = build_pdf(pages, {"ocg": OCG}, "/OCProperties << /OCGs [@ocg] /D << /OFF [@ocg] >> >>")
    assert len(_layers(pdf, settings, 1)) == 1
    assert _layers(pdf, settings, 2) == []


def test_no_layers(settings: ScannerSettings) -> None:
    assert _layers(build_pdf([Page.text_lines(["Plain"])]), settings) == []
