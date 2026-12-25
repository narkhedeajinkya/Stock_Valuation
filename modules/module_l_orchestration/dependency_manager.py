"""Runs steps in dependency order and contains their failures."""
from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Callable, Optional

from shared.schemas import ModuleResult, utc_now

UNUSABLE = ("failed", "skipped")


@dataclass(frozen=True)
class Step:
    module_id: str
    run: Callable[[dict], ModuleResult]   # receives the results so far
    requires: tuple = ()                  # must have produced something usable
    after: tuple = ()                     # only has to have been attempted first


def order(steps: list) -> list:
    """Sorts steps so that each comes after everything it depends on."""
    by_id = {step.module_id: step for step in steps}
    done: list = []
    visiting: set = set()
    placed: set = set()

    def visit(step: Step) -> None:
        if step.module_id in placed:
            return
        if step.module_id in visiting:
            raise ValueError(f"Circular dependency at module {step.module_id}")
        visiting.add(step.module_id)
        for name in (*step.requires, *step.after):
            if name not in by_id:
                raise ValueError(f"Module {step.module_id} depends on unknown module {name}")
            visit(by_id[name])
        visiting.discard(step.module_id)
        placed.add(step.module_id)
        done.append(step)

    for step in steps:
        visit(step)
    return done


def _stand_in(module_id: str, status: str, error: str, run_id: Optional[str]) -> ModuleResult:
    return ModuleResult(module_id, status, errors=[error],
                        execution_metadata={"run_id": run_id, "started_at": utc_now(),
                                            "completed_at": utc_now()})


def execute(steps: list, on_result: Optional[Callable] = None) -> tuple[dict, dict]:
    """Returns (module_id -> result, module_id -> seconds taken)."""
    results: dict = {}
    seconds: dict = {}
    for step in order(steps):
        first = results.get("A")
        run_id = first.data.get("run_id") if first else None
        blocked = [n for n in step.requires if results[n].status in UNUSABLE]
        start = time.perf_counter()
        if blocked:
            reasons = ", ".join(f"{n} ({results[n].status})" for n in blocked)
            outcome = _stand_in(step.module_id, "skipped", f"Needs module {reasons}", run_id)
        else:
            try:
                outcome = step.run(results)
            except Exception as exc:       # one module must not end the whole run
                outcome = _stand_in(step.module_id, "failed",
                                    f"Unexpected error: {type(exc).__name__}: {exc}", run_id)
        results[step.module_id] = outcome
        seconds[step.module_id] = round(time.perf_counter() - start, 2)
        if on_result:
            on_result(outcome)
    return results, seconds
