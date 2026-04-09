"""Output formatters for vsnap build results."""

from __future__ import annotations

import json
import sys
from dataclasses import asdict

from vsnap.models import BuildPlan, BuildResult, StepResult


def format_build_result_text(result: BuildResult) -> str:
    """Format a build result as human-readable text."""
    lines: list[str] = []

    if result.error:
        lines.append(f"Build failed: {result.error}")
        lines.append("")

    if result.step_results:
        lines.append("Steps:")
        for i, sr in enumerate(result.step_results):
            status = (
                "ok"
                if sr.exit_code == 0 or sr.exit_code is None
                else f"FAILED (exit {sr.exit_code})"
            )
            duration = f" ({sr.duration_ms}ms)" if sr.duration_ms is not None else ""
            lines.append(
                f"  [{i + 1}] {sr.step_type}: {sr.detail} -> {status}{duration}"
            )
        lines.append("")

    if result.snapshot_id:
        lines.append(f"Snapshot ID: {result.snapshot_id}")
        lines.append(f"Status:      {result.status}")
        if result.size_bytes is not None:
            size_mb = result.size_bytes / (1024 * 1024)
            lines.append(f"Size:        {size_mb:.1f} MB ({result.size_bytes} bytes)")
    if result.sandbox_id:
        lines.append(f"Sandbox ID:  {result.sandbox_id}")

    return "\n".join(lines)


def format_build_result_json(result: BuildResult) -> str:
    """Format a build result as JSON."""
    data: dict[str, object] = {}

    if result.error:
        data["error"] = True
        data["message"] = result.error

    if result.snapshot_id:
        data["snapshot_id"] = result.snapshot_id
    if result.sandbox_id:
        data["sandbox_id"] = result.sandbox_id
    data["status"] = result.status

    if result.size_bytes is not None:
        data["size_bytes"] = result.size_bytes

    if result.step_results:
        data["steps"] = [_step_result_to_dict(sr) for sr in result.step_results]

    return json.dumps(data, indent=2)


def _step_result_to_dict(sr: StepResult) -> dict[str, object]:
    d: dict[str, object] = {"type": sr.step_type, "detail": sr.detail}
    if sr.exit_code is not None:
        d["exit_code"] = sr.exit_code
    if sr.duration_ms is not None:
        d["duration_ms"] = sr.duration_ms
    if sr.error:
        d["error"] = sr.error
    return d


def format_plan_text(plan: BuildPlan) -> str:
    """Format a build plan as human-readable text (for the plan command)."""
    lines: list[str] = []
    lines.append("Build Plan")
    lines.append("=" * 40)

    # Config
    cfg = plan.config
    lines.append("")
    lines.append("Sandbox Configuration:")
    if cfg.source:
        src = cfg.source
        if src.type in ("snapshot", "git", "tarball"):
            if src.type == "snapshot":
                lines.append(f"  Source:         snapshot ({src.snapshot_id})")
            elif src.type == "git":
                detail = src.url or ""
                if src.revision:
                    detail += f" @ {src.revision}"
                if src.depth:
                    detail += f" (depth={src.depth})"
                lines.append(f"  Source:         git ({detail})")
            elif src.type == "tarball":
                lines.append(f"  Source:         tarball ({src.url})")
            if src.runtime:
                lines.append(f"  Runtime:        {src.runtime}")
        else:
            # Source type IS the runtime
            lines.append(f"  Runtime:        {src.type}")
        if src.timeout:
            lines.append(f"  Timeout:        {src.timeout}ms")
        if src.vcpus:
            lines.append(f"  vCPUs:          {src.vcpus}")
        if src.env:
            lines.append(f"  Env vars:       {len(src.env)}")
            for k, v in src.env.items():
                lines.append(f"    {k}={v}")
        if src.ports:
            lines.append(f"  Ports:          {', '.join(str(p) for p in src.ports)}")
        if src.network_policy:
            lines.append(f"  Network policy: {src.network_policy}")

    # Steps
    if plan.steps:
        lines.append("")
        lines.append(f"Steps ({len(plan.steps)}):")
        for i, step in enumerate(plan.steps):
            lines.append(f"  [{i + 1}] {_describe_step(step)}")
    else:
        lines.append("")
        lines.append("Steps: (none)")

    return "\n".join(lines)


def format_plan_json(plan: BuildPlan) -> str:
    """Format a build plan as JSON (for plan --output json)."""
    data = asdict(plan)
    return json.dumps(data, indent=2)


def _describe_step(step: object) -> str:
    """Return a one-line description of a step."""
    from vsnap.models import (
        CopyStep,
        CwdStep,
        DownloadStep,
        EnvStep,
        FileStep,
        MkdirStep,
        PackageStep,
        RunStep,
        ScriptStep,
    )

    if isinstance(step, PackageStep):
        return f"package {step.action}: {', '.join(step.packages)}"
    elif isinstance(step, RunStep):
        cmd = step.command if len(step.command) <= 60 else step.command[:57] + "..."
        extras = []
        if step.sudo:
            extras.append("sudo")
        if step.cwd:
            extras.append(f"cwd={step.cwd}")
        if step.env:
            extras.append(f"env={list(step.env.keys())}")
        suffix = f" ({', '.join(extras)})" if extras else ""
        return f"run: {cmd}{suffix}"
    elif isinstance(step, DownloadStep):
        extras = []
        if step.extract:
            extras.append("extract")
        if step.checksum:
            extras.append("checksum")
        if step.headers:
            extras.append(f"{len(step.headers)} headers")
        suffix = f" ({', '.join(extras)})" if extras else ""
        return f"download: {step.url} -> {step.dest}{suffix}"
    elif isinstance(step, FileStep):
        return f"file: {step.path} (mode {oct(step.mode)})"
    elif isinstance(step, MkdirStep):
        return f"mkdir: {step.path}"
    elif isinstance(step, CwdStep):
        return f"cwd: {step.path}"
    elif isinstance(step, EnvStep):
        return f"env: {step.key}={step.value}"
    elif isinstance(step, CopyStep):
        extras = []
        if step.mode:
            extras.append(f"mode={oct(step.mode)}")
        suffix = f" ({', '.join(extras)})" if extras else ""
        return f"copy: {step.src} -> {step.dest}{suffix}"
    elif isinstance(step, ScriptStep):
        extras = []
        if step.sudo:
            extras.append("sudo")
        if step.shell != "bash":
            extras.append(f"shell={step.shell}")
        if step.cwd:
            extras.append(f"cwd={step.cwd}")
        if step.env:
            extras.append(f"env={list(step.env.keys())}")
        suffix = f" ({', '.join(extras)})" if extras else ""
        if step.src:
            return f"script: {step.src}{suffix}"
        else:
            first_line = (step.content or "").strip().split("\n")[0]
            if len(first_line) > 50:
                first_line = first_line[:47] + "..."
            return f"script: {first_line}{suffix}"
    else:
        return f"unknown: {step}"


def format_error_json(error: Exception) -> str:
    """Format an error as JSON for agent-friendly output."""
    from vsnap.errors import BuildError, ParseError

    data: dict[str, object] = {"error": True}

    if isinstance(error, ParseError):
        data["type"] = "parse_error"
        data["message"] = str(error)
        if error.filename:
            data["filename"] = error.filename
        if error.line is not None:
            data["line"] = error.line
        if error.column is not None:
            data["column"] = error.column
    elif isinstance(error, BuildError):
        data["type"] = "build_error"
        data["message"] = str(error)
        if error.step_index is not None:
            data["step"] = error.step_index
        if error.step_type:
            data["step_type"] = error.step_type
        if error.exit_code is not None:
            data["exit_code"] = error.exit_code
        if error.stderr:
            data["stderr"] = error.stderr
    else:
        data["type"] = "error"
        data["message"] = str(error)

    return json.dumps(data, indent=2)
