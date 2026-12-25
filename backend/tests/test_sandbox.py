from collections.abc import Callable

import pytest

from scanner.errors import IntakeError, RejectCode
from scanner.sandbox import run_worker
from tests import sandbox_targets as t


def _run(target: Callable[..., None], page: float = 1.0, total: float = 30.0) -> tuple[int, list]:  # type: ignore[type-arg]
    return run_worker(
        target, (), base_timeout_s=10.0, page_timeout_s=page, total_timeout=lambda n: total
    )


def test_good_worker_returns_pages() -> None:
    progress: list[tuple[int, int]] = []
    count, pages = run_worker(
        t.good,
        (),
        base_timeout_s=10,
        page_timeout_s=5,
        total_timeout=lambda n: 30,
        on_page=lambda done, total: progress.append((done, total)),
    )
    assert (count, pages) == (2, ["a", "b"])
    assert progress == [(1, 2), (2, 2)]


def test_hang_before_reading_times_out() -> None:
    with pytest.raises(IntakeError) as err:
        run_worker(
            t.hang_before_meta, (), base_timeout_s=1, page_timeout_s=5, total_timeout=lambda n: 30
        )
    assert err.value.code == RejectCode.TIMEOUT


def test_hang_on_one_page_times_out() -> None:
    with pytest.raises(IntakeError) as err:
        _run(t.hang_on_page, page=1.0)
    assert err.value.code == RejectCode.TIMEOUT


def test_total_limit_applies_even_when_each_page_is_fast() -> None:
    with pytest.raises(IntakeError) as err:
        _run(t.slow_pages, page=5.0, total=1.0)
    assert err.value.code == RejectCode.TIMEOUT


def test_total_limit_grows_with_pages() -> None:
    count, _ = _run(t.slow_pages, page=5.0, total=10.0)
    assert count == 3


def test_crash_is_reported_not_passed() -> None:
    with pytest.raises(IntakeError) as err:
        _run(t.crash)
    assert err.value.code == RejectCode.WORKER_CRASHED


@pytest.mark.parametrize("target", [t.garbage, t.done_too_early])
def test_protocol_violations_fail_closed(target: Callable[..., None]) -> None:
    with pytest.raises(IntakeError) as err:
        _run(target)
    assert err.value.code == RejectCode.INTERNAL_ERROR


def test_silent_exit_is_reported_quickly() -> None:
    import time

    start = time.monotonic()
    with pytest.raises(IntakeError) as err:
        run_worker(
            t.exit_silently, (), base_timeout_s=10, page_timeout_s=5, total_timeout=lambda n: 30
        )
    assert err.value.code == RejectCode.WORKER_CRASHED
    assert time.monotonic() - start < 8
