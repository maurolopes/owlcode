"""The plugin .workflow/pytest_workers.py: the run's workers follow the machine's load, with the share as the floor."""

from __future__ import annotations

import os

import pytest
import pytest_workers as plugin


def with_share(monkeypatch: pytest.MonkeyPatch, share: str | None) -> None:
    if share is None:
        monkeypatch.delenv(plugin.SHARE_VARIABLE, raising=False)
    else:
        monkeypatch.setenv(plugin.SHARE_VARIABLE, share)


def with_machine(monkeypatch: pytest.MonkeyPatch, cpus: int, load: float) -> None:
    monkeypatch.setattr(os, "cpu_count", lambda: cpus)
    monkeypatch.setattr(os, "getloadavg", lambda: (load, load, load))


def test_quiet_machine_raises_the_count_to_half_the_cpus(monkeypatch: pytest.MonkeyPatch) -> None:
    with_share(monkeypatch, "3")
    with_machine(monkeypatch, 14, 0.5)
    assert plugin.pytest_xdist_auto_num_workers(None) == 7


def test_part_loaded_machine_gets_the_idle_cpus(monkeypatch: pytest.MonkeyPatch) -> None:
    with_share(monkeypatch, "3")
    with_machine(monkeypatch, 14, 9.5)
    assert plugin.pytest_xdist_auto_num_workers(None) == 4


def test_loaded_machine_keeps_the_share(monkeypatch: pytest.MonkeyPatch) -> None:
    with_share(monkeypatch, "3")
    with_machine(monkeypatch, 14, 21.0)
    assert plugin.pytest_xdist_auto_num_workers(None) == 3


def test_share_above_half_the_cpus_is_kept(monkeypatch: pytest.MonkeyPatch) -> None:
    with_share(monkeypatch, "10")
    with_machine(monkeypatch, 14, 0.0)
    assert plugin.pytest_xdist_auto_num_workers(None) == 10


@pytest.mark.parametrize("share", [None, "", "auto", "0", "-2"])
def test_no_usable_share_leaves_xdists_default(monkeypatch: pytest.MonkeyPatch, share: str | None) -> None:
    with_share(monkeypatch, share)
    with_machine(monkeypatch, 14, 0.0)
    assert plugin.pytest_xdist_auto_num_workers(None) is None


def test_platform_with_no_load_average_keeps_the_share(monkeypatch: pytest.MonkeyPatch) -> None:
    def no_load() -> tuple[float, float, float]:
        raise OSError

    with_share(monkeypatch, "3")
    monkeypatch.setattr(os, "getloadavg", no_load)
    assert plugin.pytest_xdist_auto_num_workers(None) == 3


def test_the_conftest_loads_the_plugin(pytestconfig: pytest.Config) -> None:
    """Without `pytest_plugins` in the conftest, xdist never calls the hook and the share stays fixed."""
    assert pytestconfig.pluginmanager.has_plugin("pytest_workers")
