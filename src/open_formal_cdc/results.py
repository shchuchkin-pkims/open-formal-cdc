# SPDX-License-Identifier: Apache-2.0
# Author: Shchuchkin E. Yu. <shchuchkin-pkims@yandex.ru>
"""Parsing SBY results and deriving the check outcome.

Outcome of a check in one time model (policy from docs/architecture.md, 4.10):
- proven  - the proof passed and all covers were reached;
- cex     - counterexample (an assertion failed);
- vacuous - the proof passed and some covers were independently proven unreachable;
- unknown - limit reached, a bounded cover search failed, or the engine gave no answer;
- error   - build or engine error.
"""

from __future__ import annotations

import re
from dataclasses import asdict, dataclass, field
from pathlib import Path

_FAILED = re.compile(r"failed assertion (\S+) at (\S+?)(?: step (\d+))?[ \t]*$", re.MULTILINE)
_REACHED = re.compile(r"reached cover statement (\S+) at (\S+) step (\d+)")
_UNREACHED = re.compile(r"unreached cover statement (\S+)")
# SMT induction labels genuine counterexamples from the base case.
# An induction-only failure need not be reachable from the initial state.
_TRACE = re.compile(r"(?:counterexample trace(?: \[basecase\])?|cover trace): (\S+)")
_ELAPSED = re.compile(r"Elapsed clock time \[H:MM:SS \(secs\)\]: \S+ \((\d+)\)")
_ERROR = re.compile(r"ERROR: (.*)")


def _unreached_summary(log: str) -> list[str]:
    names = []
    listed = False
    for line in log.splitlines():
        if "summary: unreached cover statements:" in line:
            listed = True
            continue
        if not listed:
            continue
        m = re.search(r"summary:\s+(\S+) at ", line)
        if m is None:
            listed = False
        else:
            names.append(m.group(1))
    return names


@dataclass
class TaskResult:
    status: str                    # PASS | FAIL | UNKNOWN | TIMEOUT | ERROR | MISSING
    failed: list[tuple[str, int | None]] = field(default_factory=list)
    reached: list[tuple[str, int]] = field(default_factory=list)
    unreached: list[str] = field(default_factory=list)
    traces: list[str] = field(default_factory=list)
    seconds: int = 0
    error: str = ""


@dataclass
class ModelResult:
    model: str
    status: str                    # proven | cex | vacuous | unknown | error
    step: int | None = None        # counterexample depth
    trace: str | None = None
    detail: str = ""
    seconds: int = 0


def parse_task(task_dir: Path) -> TaskResult:
    status_file = task_dir / "status"
    log_file = task_dir / "logfile.txt"
    if not status_file.exists():
        err = ""
        if log_file.exists():
            m = _ERROR.findall(log_file.read_text(errors="replace"))
            err = m[-1] if m else ""
        return TaskResult("ERROR" if err else "MISSING", error=err)
    status = status_file.read_text().split()[0] if status_file.read_text().split() else "ERROR"
    log = log_file.read_text(errors="replace") if log_file.exists() else ""
    r = TaskResult(status)
    r.failed = [(n, int(s) if s else None) for n, _, s in _FAILED.findall(log)]
    r.reached = [(n, int(s)) for n, _, s in _REACHED.findall(log)]
    r.unreached = sorted(set(_UNREACHED.findall(log)) | set(_unreached_summary(log)))
    r.traces = [str((task_dir.parent / t).resolve()) if not Path(t).is_absolute() else t
                for t in _TRACE.findall(log)]
    m = _ELAPSED.findall(log)
    r.seconds = int(m[-1]) if m else 0
    errs = _ERROR.findall(log)
    r.error = errs[-1] if errs else ""
    if r.status == "ERROR" and r.failed:
        # A parsed failed assertion is the evidence of a counterexample. An engine or
        # model-building error alone, including a logic loop, is not such evidence.
        r.status = "FAIL"
        r.error = "counterexample without trace: " + r.error
    return r


def combine(model: str, prove: TaskResult, cover: TaskResult) -> ModelResult:
    t = prove.seconds + cover.seconds
    if prove.status == "FAIL" and not prove.failed:
        return ModelResult(model, "error",
                           detail=prove.error or "SBY failed without a failed assertion", seconds=t)
    if prove.status == "FAIL":
        step, name = prove.failed[0][1], prove.failed[0][0]
        return ModelResult(model, "cex", step, prove.traces[0] if prove.traces else None,
                           f"failed {name}", t)
    if prove.status in ("ERROR", "MISSING") or cover.status in ("ERROR", "MISSING"):
        msg = prove.error or cover.error or "no result"
        return ModelResult(model, "error", detail=msg, seconds=t)
    if prove.status == "PASS":
        if cover.status == "PASS":
            return ModelResult(model, "proven", seconds=t)
        detail = f"cover: {cover.status}"
        if cover.unreached:
            detail += "; bounded search did not reach: " + ", ".join(cover.unreached)
        return ModelResult(model, "unknown", detail=detail, seconds=t)
    return ModelResult(model, "unknown", detail=f"prove: {prove.status}", seconds=t)


def job_results(job_dir: Path, models: list[str], required_covers=(), *,
                proof_cutpoints=(), guided_cover=False, witness_asserts=()) -> list[ModelResult]:
    out = []
    for m in models:
        prove = parse_task(job_dir / f"job_{m}_prove")
        cover = parse_task(job_dir / f"job_{m}_cover")
        result = combine(m, prove, cover)
        if result.status == "proven" and required_covers:
            reached = {name.removeprefix("ofcdc_top.") for name, _ in cover.reached}
            missing = set(required_covers) - reached
            if missing:
                result.status = "unknown"
                result.detail = "missing named cover evidence: " + ", ".join(sorted(missing))
        details = [result.detail] if result.detail else []
        if proof_cutpoints:
            if result.status == "cex":
                result.status = "unknown"
                details.append("abstract counterexample requires concrete replay")
            details.append("proof with free wires " + ", ".join(proof_cutpoints))
        if guided_cover:
            details.append("directed cover on concrete RTL")
        if witness_asserts:
            # Finite BMC is an underapproximation. A PASS can never certify
            # safety. Require a named assertion and its concrete trace on FAIL.
            witness = parse_task(job_dir / f"job_{m}_witness")
            result.seconds += witness.seconds
            search = "directed BMC" if guided_cover else "BMC"
            details.append(f"{search}: {witness.status}")
            if witness.status == "FAIL":
                failures = [(n, s) for n, s in witness.failed
                            if n.removeprefix("ofcdc_top.") in witness_asserts and s is not None]
                if (len(failures) != 1 or len(witness.traces) != 1
                        or not Path(witness.traces[0]).is_file()):
                    result.status = "error"
                    details.append("missing or ambiguous BMC witness")
                elif prove.status == "PASS":
                    result.status = "error"
                    details.append("concrete witness contradicts proof")
                else:
                    name, result.step = failures[0]
                    result.status, result.trace = "cex", witness.traces[0]
                    details = [f"{search} failed {name}", f"unrestricted task: {prove.status}"]
                    if proof_cutpoints:
                        details[-1] = f"abstract task: {prove.status}"
            elif witness.status in ("ERROR", "MISSING") and result.status != "cex":
                result.status = "error"
        result.detail = "; ".join(details)
        out.append(result)
    return out


def overall(results: list[ModelResult]) -> str:
    """Outcome over all time models; disagreement is a separate outcome."""
    statuses = {r.status for r in results}
    if len(statuses) == 1:
        return statuses.pop()
    return "model_mismatch"


def to_dict(r: ModelResult) -> dict:
    return asdict(r)
