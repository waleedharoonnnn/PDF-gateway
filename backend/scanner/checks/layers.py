"""Optional content layers that are off by default, and where a page uses them.

A layer that is off is not drawn, but its text is still in the file and extractors read
it. Visibility comes from the default configuration (/OCProperties /D): /BaseState,
/ON and /OFF. A membership dictionary (/OCMD) counts as possibly off when any of its
groups is off.
"""

from __future__ import annotations

from typing import Any

import pikepdf

from scanner.checks.context import PageContext
from scanner.models import FindingType, Severity, StaticFinding

NAME = "layers"
MAX_NODES = 5000  # objects visited per page; a crafted file cannot make this loop forever
MAX_DEPTH = 12
MAX_NAME = 120


class TooComplex(Exception):
    pass


def _key(obj: Any) -> tuple[int, int] | None:
    return obj.objgen if getattr(obj, "is_indirect", False) else None


def off_groups(pdf: pikepdf.Pdf) -> dict[tuple[int, int], str]:
    """Optional content groups that are off by default, keyed by object id, with names."""
    props = pdf.Root.get("/OCProperties")
    if not isinstance(props, pikepdf.Dictionary):
        return {}
    groups = props.get("/OCGs")
    config = props.get("/D")
    if not isinstance(groups, pikepdf.Array) or not isinstance(config, pikepdf.Dictionary):
        return {}
    all_groups = {k: g for g in groups if (k := _key(g)) is not None}

    def ids(name: str) -> set[tuple[int, int]]:
        arr = config.get(name)
        if not isinstance(arr, pikepdf.Array):
            return set()
        return {k for g in arr if (k := _key(g)) is not None}

    if str(config.get("/BaseState", "/ON")) == "/OFF":
        off = set(all_groups) - ids("/ON")
    else:
        off = ids("/OFF")
    out: dict[tuple[int, int], str] = {}
    for k in off:
        g = all_groups.get(k)
        name = str(g.get("/Name", "")) if isinstance(g, pikepdf.Dictionary) else ""
        out[k] = name[:MAX_NAME]
    return out


def _off_names(oc: Any, off: dict[tuple[int, int], str]) -> list[str]:
    """Names of off groups an /OC entry depends on (an OCG or an OCMD)."""
    if not isinstance(oc, pikepdf.Dictionary):
        return []
    k = _key(oc)
    if k is not None and k in off:
        return [off[k]]
    if str(oc.get("/Type", "")) == "/OCMD":
        members = oc.get("/OCGs")
        items = list(members) if isinstance(members, pikepdf.Array) else [members]
        names = []
        for item in items[:MAX_NODES]:
            m = _key(item)
            if m is not None and m in off:
                names.append(off[m])
        return names
    return []


def _scan_resources(
    res: Any,
    off: dict[tuple[int, int], str],
    found: dict[str, set[str]],
    seen: set[Any],
    depth: int,
) -> None:
    if not isinstance(res, pikepdf.Dictionary) or depth > MAX_DEPTH:
        return
    props = res.get("/Properties")
    if isinstance(props, pikepdf.Dictionary):
        for _, value in props.items():
            for n in _off_names(value, off):
                found["content"].add(n)
    xobjects = res.get("/XObject")
    if not isinstance(xobjects, pikepdf.Dictionary):
        return
    for _, xo in xobjects.items():
        k = _key(xo) or id(xo)
        if k in seen:
            continue
        seen.add(k)
        if len(seen) > MAX_NODES:
            raise TooComplex
        if not isinstance(xo, pikepdf.Stream):
            continue
        for n in _off_names(xo.get("/OC"), off):
            found["xobject"].add(n)
        if str(xo.get("/Subtype", "")) == "/Form":
            _scan_resources(xo.get("/Resources"), off, found, seen, depth + 1)


def page_resources(page: pikepdf.Page) -> Any:
    """/Resources of a page, inherited from parent page-tree nodes when absent."""
    node: Any = page.obj
    for _ in range(MAX_DEPTH * 4):
        if not isinstance(node, pikepdf.Dictionary):
            return None
        res = node.get("/Resources")
        if res is not None:
            return res
        node = node.get("/Parent")
    return None


def check(ctx: PageContext) -> list[StaticFinding]:
    if ctx.pike_pdf is None or ctx.pike_page is None:
        raise RuntimeError("pikepdf could not open the file")
    off = off_groups(ctx.pike_pdf)
    if not off:
        return []
    found: dict[str, set[str]] = {"content": set(), "xobject": set(), "annotation": set()}
    _scan_resources(page_resources(ctx.pike_page), off, found, set(), 0)
    annots = ctx.pike_page.obj.get("/Annots")
    if isinstance(annots, pikepdf.Array):
        for a in list(annots)[:MAX_NODES]:
            if isinstance(a, pikepdf.Dictionary):
                for n in _off_names(a.get("/OC"), off):
                    found["annotation"].add(n)
    return [
        StaticFinding(
            type=FindingType.HIDDEN_LAYER,
            check=NAME,
            page=ctx.number,
            severity=Severity.MEDIUM,
            box=None,
            evidence={"used_in": where, "layers": ", ".join(sorted(names))},
        )
        for where, names in found.items()
        if names
    ]
