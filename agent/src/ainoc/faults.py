"""Inject and clear the fault scenarios in faults/scenarios.yaml."""

from __future__ import annotations

import os
import shlex
import subprocess
from dataclasses import dataclass
from pathlib import Path

import yaml

from .inventory import Inventory


@dataclass(frozen=True)
class Scenario:
    name: str
    description: str
    inject: list[list[str]]
    clear: list[list[str]]
    expect_device: str
    expect_category: str


def load_scenarios(path: Path) -> dict[str, Scenario]:
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    return {
        name: Scenario(
            name=name,
            description=spec["description"],
            inject=[[str(a) for a in step] for step in spec["inject"]],
            clear=[[str(a) for a in step] for step in spec["clear"]],
            expect_device=spec["expect"]["device"],
            expect_category=spec["expect"]["category"],
        )
        for name, spec in data.items()
    }


def docker_cmd() -> list[str]:
    """`docker` by default; set AINOC_DOCKER="sudo docker" if your user isn't in the docker group."""
    return shlex.split(os.environ.get("AINOC_DOCKER", "docker"))


def run_steps(inventory: Inventory, steps: list[list[str]]) -> None:
    for node, *argv in steps:
        cmd = [*docker_cmd(), "exec", inventory.container(node), *argv]
        result = subprocess.run(cmd, capture_output=True, text=True, timeout=30)
        if result.returncode != 0:
            raise RuntimeError(f"{shlex.join(cmd)} failed ({result.returncode}): {result.stderr.strip()}")


def inject(inventory: Inventory, scenario: Scenario) -> None:
    run_steps(inventory, scenario.inject)


def clear(inventory: Inventory, scenario: Scenario) -> None:
    run_steps(inventory, scenario.clear)
