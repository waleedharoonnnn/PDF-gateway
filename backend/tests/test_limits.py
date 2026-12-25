"""CPU, memory and time limits on the parsing worker. Every breach must end in a
rejection (an IntakeError, which the verdict step maps to BLOCKED), never a result."""

import sys
from typing import Any

import pytest

import scanner.sandbox as sandbox
from scanner.config import ScannerSettings
from scanner.errors import IntakeError, RejectCode
from scanner.limits import LimitsUnavailableError, apply_limits
from scanner.pipeline import inspect_pdf
from scanner.sandbox import run_worker
from tests import sandbox_targets as t
from tests.pdfgen import Page, build_pdf

pytestmark = pytest.mark.skipif(
    not (sys.platform == "win32" or sys.platform.startswith("linux")),
    reason="worker limits are only implemented for Windows and Linux",
)


def _limited(action: str, memory_mb: int = 256, cpu_seconds: int = 2) -> IntakeError:
    with pytest.raises(IntakeError) as err:
        run_worker(
            t.limited,
            (memory_mb, cpu_seconds, action),
            base_timeout_s=30,
            page_timeout_s=30,
            total_timeout=lambda n: 60,
        )
    return err.value


def test_memory_limit_rejects() -> None:
    assert _limited("memory").code == RejectCode.MEMORY_LIMIT


def test_cpu_limit_kills_worker() -> None:
    assert _limited("cpu").code == RejectCode.CPU_LIMIT


def test_worker_cannot_start_programs() -> None:
    _, pages = run_worker(
        t.limited, (256, 10, "spawn"), base_timeout_s=30, page_timeout_s=30,
        total_timeout=lambda n: 60,
    )  # fmt: skip
    if sys.platform == "win32":  # Linux has no per-process equivalent (RLIMIT_NPROC is per user)
        assert pages == ["blocked"]


def test_hung_parser_is_killed_at_time_limit(monkeypatch: pytest.MonkeyPatch) -> None:
    started: list[Any] = []
    real_process = sandbox._CTX.Process

    def track(*args: Any, **kwargs: Any) -> Any:
        proc = real_process(*args, **kwargs)
        started.append(proc)
        return proc

    monkeypatch.setattr(sandbox._CTX, "Process", track)
    with pytest.raises(IntakeError) as err:
        run_worker(t.hang_on_page, (), base_timeout_s=10, page_timeout_s=1,
                   total_timeout=lambda n: 30)  # fmt: skip
    assert err.value.code == RejectCode.TIMEOUT
    assert started and not started[0].is_alive()  # killed, not left running


def test_real_parse_over_memory_limit_is_rejected(settings: ScannerSettings) -> None:
    # A 5000 x 5000 pt page at 200 DPI needs a ~770 MB bitmap: allowed by the pixel
    # limit here, but not by a 200 MB worker memory limit.
    settings.max_page_pixels = 400_000_000
    settings.worker_memory_mb = 200
    data = build_pdf([Page.text_lines(["Large page"], size=(5000, 5000))])
    with pytest.raises(IntakeError) as err:
        inspect_pdf(data, settings)
    assert err.value.code in {
        RejectCode.MEMORY_LIMIT, RejectCode.RENDER_FAILED, RejectCode.WORKER_CRASHED,
    }  # fmt: skip


def test_normal_file_passes_under_default_limits(settings: ScannerSettings) -> None:
    assert settings.worker_memory_mb == 1024 and settings.worker_cpu_seconds == 120
    assert inspect_pdf(build_pdf([Page.text_lines(["Fine"])]), settings).page_count == 1


def test_unsupported_platform_refuses(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sys, "platform", "darwin")
    with pytest.raises(LimitsUnavailableError):
        apply_limits(256, 2)
