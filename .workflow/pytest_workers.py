"""A pytest plugin: how many workers `pytest -n auto` starts in a run of the loop (pytest-xdist's hook
`pytest_xdist_auto_num_workers`).

The orchestrator gives each session a share of its machine's CPUs in `PYTEST_XDIST_AUTO_NUM_WORKERS` (`max_runs` runs
split the CPUs). The share is fixed, so a run that builds alone on a quiet machine still gets only its share. This plugin
keeps the share as the floor and raises the count when the machine has idle CPUs: the number of workers is
max(share, min(cpus // 2, cpus - the 1-minute load average)). The cap of half the CPUs leaves room for the runs that
start after this one. With no share in the environment (a run by hand, CI), the plugin returns None and xdist's own
default holds.

A repository loads it from its tests' conftest.py: `pythonpath = [".workflow"]` in the pytest options and
`pytest_plugins = ["pytest_workers"]` in the conftest (agents/README.md "Setting up a product")."""

from __future__ import annotations

import os

SHARE_VARIABLE = "PYTEST_XDIST_AUTO_NUM_WORKERS"


def share_from_environment() -> int | None:
    """The run's share of workers, or None when the variable is missing or is not a positive whole number."""
    text = os.environ.get(SHARE_VARIABLE, "").strip()
    return int(text) if text.isdigit() and int(text) > 0 else None


def workers_for(share: int, cpus: int, load: float) -> int:
    """The share, or more when the machine is quiet: up to half the CPUs, and no more than the CPUs that the load leaves."""
    return max(share, min(cpus // 2, int(cpus - load)))


def pytest_xdist_auto_num_workers(config: object) -> int | None:
    share = share_from_environment()
    if share is None:
        return None
    try:
        load = os.getloadavg()[0]
    except OSError:  # a platform with no load average: the share is the answer
        return share
    return workers_for(share, os.cpu_count() or 1, load)
