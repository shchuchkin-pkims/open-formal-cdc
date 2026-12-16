# SPDX-License-Identifier: Apache-2.0
# Author: Shchuchkin E. Yu. <shchuchkin-pkims@yandex.ru>
"""Design reading: Yosys (yosys-slang) commands and the netlist script."""

from __future__ import annotations

import re
import shutil
from dataclasses import replace
from pathlib import Path
from typing import Any

from .config import Design


def stage_includes(design: Design, *, reuse=False) -> Design:
    """Resolve literal includes under filelist -I roots, preserving search order.

    Keep unsupported preprocessors on the normal compiler path, but never
    authorize netlist reuse without a complete snapshot of the headers.
    """
    roots = {i: Path(a[2:]) for i, a in enumerate(design.slang_args) if a.startswith("-I")}
    if design.headers or (not roots and not reuse):
        return design
    headers = {}
    pending = [(f, None, None) for f in design.files]

    def unsupported():
        if reuse:
            raise ValueError("cannot reuse frontend with unresolved include dependencies")
        return design

    if any(not root.is_absolute() for root in roots.values()):
        return unsupported()
    if any(a.startswith(("--disable-local-includes", "--incdir-first", "--include-directory",
                         "+incdir+", "-isystem")) for a in design.slang_args):
        return unsupported()
    while pending:
        path, local, parent = pending.pop()
        for line in path.read_text(errors="replace").splitlines():
            if "`include" not in line or line.lstrip().startswith("//"):
                continue
            match = re.match(r'^\s*`include\s*"([a-zA-Z_0-9./+-]+)"', line)
            if not match or line.count("`include") != 1:
                return unsupported()
            name = Path(match[1])
            if name.is_absolute() or ".." in name.parts or name.suffix.lower() not in (".vh", ".svh", ".v", ".sv"):
                return unsupported()
            candidates = [(i, name) for i in roots]
            if local is not None:
                candidates.insert(0, (local, parent / name))
            for i, rel in candidates:
                source = roots[i] / rel
                if not source.is_file():
                    continue
                key = f"ofcdc_inc/{i}/{rel.as_posix()}"
                if key not in headers:
                    headers[key] = source
                    pending.append((source, i, rel.parent))
                break
            else:
                return unsupported()
    if not headers:
        return design
    args = [f"-Iofcdc_inc/{i}" if i in roots else arg for i, arg in enumerate(design.slang_args)]
    return replace(design, slang_args=args, headers=headers)


def sv_value(v: Any) -> str:
    """Parameter value for the yosys-slang -G option."""
    if isinstance(v, bool):
        return "1" if v else "0"
    return str(v)


def source_names(design: Design) -> list[str]:
    names = []
    for i, path in enumerate(design.files):
        name = path.name
        while name in names:
            name = f"{i}_{name}"
        names.append(name)
    return names


def copy_sources(design: Design, dest: Path) -> list[str]:
    """Copy design sources to dest with unique names; return the file names."""
    dest.mkdir(parents=True, exist_ok=True)
    if design.headers:
        # An old header under an earlier -I root could silently shadow the
        # new selection in Yosys. SBY only sees the explicitly listed files.
        for path in (dest / "ofcdc_inc").rglob("*"):
            if path.is_file() and path.relative_to(dest).as_posix() not in design.headers:
                raise ValueError(f"stale header {path}, use a new output directory")
    names = source_names(design)
    for name, f in zip(names, design.files):
        if not f.is_file():
            raise FileNotFoundError(f"design file not found: {f}")
        shutil.copy2(f, dest / name)
    for name, path in design.headers.items():
        target = dest / name
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(path, target)
    return names


def read_commands(design: Design, files: list[str]) -> list[str]:
    """Yosys commands from reading the sources to a flat top module."""
    params = " ".join(f"-G {k}={sv_value(v)}" for k, v in design.params.items())
    args = design.slang_args
    if design.headers:
        # The frontend reads ../rtl, SBY reads from a task's own src directory.
        prefix = Path(files[0]).parent
        args = [f"-I{prefix / arg[2:]}" if arg.startswith("-Iofcdc_inc/") else arg for arg in args]
    extra = " ".join(args)
    read = " ".join(x for x in ["read_slang", " ".join(files), f"--top {design.top}", params, extra] if x)
    return [read, f"hierarchy -top {design.top}", "proc", "flatten", "opt_clean"]


def frontend_script(design: Design, files: list[str], keep: list[str] | None = None) -> str:
    """Netlist for the structural analysis; modules in 'keep' (synchronizer cells) stay
    as black-box cells. Formal jobs still read the full design."""
    cmds = read_commands(design, files)
    if keep:     # yosys-slang elaborates flat; black-box the cells for the structure only
        cmds[0] += "".join(f" --blackboxed-module {m}" for m in keep)
    # same commands as the formal jobs: net names match (needed to place models)
    return "\n".join(cmds + ["write_json netlist.json", ""])
