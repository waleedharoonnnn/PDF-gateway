"""Every installed Python package has a permissive license (CLAUDE.md rule 4, batch 7).

Copyleft licenses (GPL, LGPL, AGPL, SSPL, EUPL) fail. MPL-2.0 is file-level copyleft
that does not reach our code when the package is used unmodified; it is allowed only for
the packages named here. A package with no license information fails until it is checked
by hand and listed.
"""

from __future__ import annotations

import importlib.metadata as md

import pytest

COPYLEFT = ("GPL", "SSPL", "EUPL", "OSL", "CDDL", "EPL", "MPL")
MPL_ALLOWED = {"pikepdf", "certifi", "pathspec"}
NO_METADATA_OK = {"pdf-gateway"}  # this project; its license is chosen in batch 8


def _license(dist: md.Distribution) -> str:
    meta = dist.metadata
    expression = meta.get("License-Expression")
    if expression:
        return expression
    classifiers = [
        c.split(" :: ")[-1] for c in meta.get_all("Classifier") or [] if c.startswith("License ::")
    ]
    if classifiers:
        return "; ".join(classifiers)
    raw = meta.get("License") or ""
    return raw.splitlines()[0] if raw else ""


def _all() -> list[tuple[str, str]]:
    return sorted({(d.metadata["Name"].lower(), _license(d)) for d in md.distributions()})


@pytest.mark.parametrize(("name", "license_text"), _all())
def test_license_is_permissive(name: str, license_text: str) -> None:
    if not license_text:
        assert name in NO_METADATA_OK, f"{name} has no license information: check it by hand"
        return
    upper = license_text.upper()
    found = [word for word in COPYLEFT if word in upper]
    if found == ["MPL"] and name in MPL_ALLOWED:
        return
    assert not found, f"{name} is {license_text}"
