"""Execute a BuildPlan against the Vercel Sandbox SDK to produce a snapshot."""

from __future__ import annotations

import dataclasses
import os
import re
import time
from pathlib import Path, PurePosixPath
from typing import Callable

from vercel.sandbox import Sandbox

from vsnap.errors import BuildError
from vsnap.models import (
    BuildPlan,
    BuildResult,
    CopyStep,
    CwdStep,
    DownloadStep,
    EnvStep,
    FileStep,
    MkdirStep,
    NetworkPolicyCustomConfig,
    PackageStep,
    RunStep,
    ScriptStep,
    SourceConfig,
    Step,
    StepResult,
)

# Type for the streaming output callback: (stream: "stdout"|"stderr", data: str) -> None
OutputCallback = Callable[[str, str], None]

# Pattern for ${VAR_NAME} interpolation.
# Matches:
#   $${  -> escape, produces literal ${
#   ${IDENTIFIER} -> resolve from os.environ
# Does NOT match plain $VAR, $1, $(cmd), etc.
_ENV_VAR_PATTERN = re.compile(r"\$\$\{" r"|" r"\$\{([A-Za-z_][A-Za-z0-9_]*)\}")


def _resolve_env(value: str) -> str:
    """Resolve ${VAR_NAME} patterns in a string from os.environ.

    - ${VAR} is resolved from the host environment (os.environ).
    - $${...} is an escape sequence that produces a literal ${...}.
    - All other $ patterns (e.g. $HOME, $1, $(cmd)) pass through unchanged.

    Raises BuildError if a referenced variable is not defined.
    """

    def _replace(match: re.Match[str]) -> str:
        full = match.group(0)
        if full == "$${":
            return "${"
        var_name = match.group(1)
        value = os.environ.get(var_name)
        if value is None:
            raise BuildError(
                f"undefined environment variable '${{{var_name}}}'; "
                f"add it to .env.local or set it in the host environment"
            )
        return value

    return _ENV_VAR_PATTERN.sub(_replace, value)


def _resolve_str_or_none(value: str | None) -> str | None:
    """Resolve env vars in an optional string."""
    if value is None:
        return None
    return _resolve_env(value)


def _resolve_dict_or_none(d: dict[str, str] | None) -> dict[str, str] | None:
    """Resolve env vars in all values of an optional dict."""
    if d is None:
        return None
    return {k: _resolve_env(v) for k, v in d.items()}


def _resolve_source_config(source: SourceConfig | None) -> SourceConfig | None:
    """Resolve ${VAR} patterns in all string fields of a SourceConfig."""
    if source is None:
        return None
    return SourceConfig(
        type=source.type,
        runtime=_resolve_str_or_none(source.runtime),
        timeout=source.timeout,
        vcpus=source.vcpus,
        env={k: _resolve_env(v) for k, v in source.env.items()} if source.env else {},
        ports=list(source.ports),
        network_policy=source.network_policy,
        snapshot_id=_resolve_str_or_none(source.snapshot_id),
        url=_resolve_str_or_none(source.url),
        depth=source.depth,
        revision=_resolve_str_or_none(source.revision),
        username=_resolve_str_or_none(source.username),
        password=_resolve_str_or_none(source.password),
    )


def _resolve_step(step: Step) -> Step:
    """Resolve ${VAR} patterns in all string fields of a build step.

    Returns a new step instance with resolved values. Non-string fields
    (bools, ints, None) are copied as-is. Dict[str, str] fields (env, headers)
    have their values resolved.
    """
    if isinstance(step, RunStep):
        return RunStep(
            command=_resolve_env(step.command),
            sudo=step.sudo,
            cwd=_resolve_str_or_none(step.cwd),
            env=_resolve_dict_or_none(step.env),
        )
    elif isinstance(step, ScriptStep):
        return ScriptStep(
            content=_resolve_str_or_none(step.content),
            src=_resolve_str_or_none(step.src),
            sudo=step.sudo,
            shell=step.shell,
            cwd=_resolve_str_or_none(step.cwd),
            env=_resolve_dict_or_none(step.env),
        )
    elif isinstance(step, DownloadStep):
        return DownloadStep(
            url=_resolve_env(step.url),
            dest=_resolve_env(step.dest),
            extract=step.extract,
            checksum=_resolve_str_or_none(step.checksum),
            headers=_resolve_dict_or_none(step.headers),
        )
    elif isinstance(step, FileStep):
        return FileStep(
            path=_resolve_env(step.path),
            content=_resolve_env(step.content),
            mode=step.mode,
        )
    elif isinstance(step, EnvStep):
        return EnvStep(
            key=_resolve_env(step.key),
            value=_resolve_env(step.value),
        )
    elif isinstance(step, CopyStep):
        return CopyStep(
            src=_resolve_env(step.src),
            dest=_resolve_env(step.dest),
            mode=step.mode,
        )
    elif isinstance(step, CwdStep):
        return CwdStep(path=_resolve_env(step.path))
    elif isinstance(step, MkdirStep):
        return MkdirStep(path=_resolve_env(step.path))
    elif isinstance(step, PackageStep):
        return PackageStep(
            action=step.action,
            packages=[_resolve_env(p) for p in step.packages],
        )
    else:
        return step


def _build_network_policy(
    policy: str | NetworkPolicyCustomConfig | None,
) -> str | dict | None:  # type: ignore[type-arg]
    """Convert our config model to what the SDK expects."""
    if policy is None:
        return None
    if isinstance(policy, str):
        return policy
    result: dict[str, object] = {}
    if policy.allow is not None:
        result["allow"] = policy.allow
    subnets: dict[str, list[str]] = {}
    if policy.subnet_allow is not None:
        subnets["allow"] = policy.subnet_allow
    if policy.subnet_deny is not None:
        subnets["deny"] = policy.subnet_deny
    if subnets:
        result["subnets"] = subnets
    return result if result else None


def _build_source(source: SourceConfig | None) -> dict | None:  # type: ignore[type-arg]
    """Convert our SourceConfig model to the SDK's source dict.

    Returns None for runtime sources (runtime is passed separately to Sandbox.create).
    """
    if source is None:
        return None

    if source.type == "snapshot":
        return {"type": "snapshot", "snapshot_id": source.snapshot_id}
    elif source.type == "git":
        d: dict[str, object] = {"type": "git", "url": source.url}
        if source.depth is not None:
            d["depth"] = source.depth
        if source.revision is not None:
            d["revision"] = source.revision
        if source.username is not None:
            d["username"] = source.username
        if source.password is not None:
            d["password"] = source.password
        return d
    elif source.type == "tarball":
        return {"type": "tarball", "url": source.url}

    # Runtime sources (e.g., "node22") don't use the SDK source param
    return None


def _run_streaming(
    sandbox: Sandbox,
    cmd: str,
    args: list[str] | None = None,
    *,
    cwd: str | None = None,
    env: dict[str, str] | None = None,
    sudo: bool = False,
    on_output: OutputCallback | None = None,
) -> tuple[int, str, str]:
    """Run a command with optional streaming output.

    Uses run_command_detached + logs() for real-time streaming when
    on_output is provided. Falls back to run_command when not streaming.

    Returns:
        (exit_code, stdout, stderr)
    """
    if on_output is not None:
        command = sandbox.run_command_detached(cmd, args, cwd=cwd, env=env, sudo=sudo)
        stdout_parts: list[str] = []
        stderr_parts: list[str] = []

        for log_line in command.logs():
            on_output(log_line.stream, log_line.data)
            if log_line.stream == "stdout":
                stdout_parts.append(log_line.data)
            else:
                stderr_parts.append(log_line.data)

        finished = command.wait()
        return finished.exit_code, "".join(stdout_parts), "".join(stderr_parts)
    else:
        result = sandbox.run_command(cmd, args, cwd=cwd, env=env, sudo=sudo)
        return result.exit_code, result.stdout(), result.stderr()


def _execute_package_step(
    sandbox: Sandbox,
    step: PackageStep,
    on_output: OutputCallback | None = None,
) -> StepResult:
    """Execute a package install/update/remove step."""
    args = [step.action, "-y"] + step.packages
    t0 = time.monotonic()
    exit_code, stdout, stderr = _run_streaming(
        sandbox,
        "dnf",
        args,
        sudo=True,
        on_output=on_output,
    )
    duration = int((time.monotonic() - t0) * 1000)

    detail = f"package {step.action}: {', '.join(step.packages)}"
    if exit_code != 0:
        raise BuildError(
            f"package {step.action} failed (exit code {exit_code}): {stderr}",
            step_type=f"package_{step.action}",
            exit_code=exit_code,
            stderr=stderr,
        )
    return StepResult(
        step_type=f"package_{step.action}",
        detail=detail,
        exit_code=exit_code,
        duration_ms=duration,
    )


def _execute_run_step(
    sandbox: Sandbox,
    step: RunStep,
    current_cwd: str | None = None,
    on_output: OutputCallback | None = None,
) -> StepResult:
    """Execute a shell command step."""
    # Per-command cwd overrides global cwd
    effective_cwd = step.cwd if step.cwd else current_cwd

    t0 = time.monotonic()
    exit_code, stdout, stderr = _run_streaming(
        sandbox,
        "bash",
        ["-lc", step.command],
        cwd=effective_cwd,
        env=step.env,
        sudo=step.sudo,
        on_output=on_output,
    )
    duration = int((time.monotonic() - t0) * 1000)

    if exit_code != 0:
        raise BuildError(
            f"command failed (exit code {exit_code}): {step.command}\n{stderr}",
            step_type="run",
            exit_code=exit_code,
            stderr=stderr,
        )
    return StepResult(
        step_type="run",
        detail=step.command,
        exit_code=exit_code,
        duration_ms=duration,
    )


def _execute_download_step(
    sandbox: Sandbox,
    step: DownloadStep,
    current_cwd: str | None = None,
    on_output: OutputCallback | None = None,
) -> StepResult:
    """Execute a download step using curl inside the sandbox."""
    t0 = time.monotonic()

    download_target = step.dest
    if step.extract:
        download_target = "/tmp/_vsnap_download"

    cmd = f"curl -fsSL '{step.url}' -o '{download_target}'"
    if step.headers:
        for name, value in step.headers.items():
            # Escape single quotes in value for safe shell embedding
            safe_value = value.replace("'", "'\\''")
            cmd += f" -H '{name}: {safe_value}'"
    exit_code, stdout, stderr = _run_streaming(
        sandbox,
        "bash",
        ["-lc", cmd],
        cwd=current_cwd,
        on_output=on_output,
    )
    if exit_code != 0:
        raise BuildError(
            f"download failed (exit code {exit_code}): {step.url}\n{stderr}",
            step_type="download",
            exit_code=exit_code,
            stderr=stderr,
        )

    if step.checksum:
        algo, expected_hash = step.checksum.split(":", 1)
        verify_cmd = f"{algo}sum '{download_target}' | awk '{{print $1}}'"
        vc_exit, vc_stdout, vc_stderr = _run_streaming(
            sandbox,
            "bash",
            ["-lc", verify_cmd],
            cwd=current_cwd,
            on_output=on_output,
        )
        if vc_exit != 0:
            raise BuildError(
                f"checksum verification failed: {vc_stderr}",
                step_type="download",
                exit_code=vc_exit,
                stderr=vc_stderr,
            )
        actual_hash = vc_stdout.strip()
        if actual_hash != expected_hash:
            raise BuildError(
                f"checksum mismatch for {step.url}: expected {expected_hash}, got {actual_hash}",
                step_type="download",
            )

    if step.extract:
        _run_streaming(
            sandbox,
            "bash",
            ["-lc", f"mkdir -p '{step.dest}'"],
            cwd=current_cwd,
            on_output=on_output,
        )
        extract_cmd = (
            f"tar xf '{download_target}' -C '{step.dest}' 2>/dev/null || "
            f"unzip -o '{download_target}' -d '{step.dest}' 2>/dev/null"
        )
        ex_exit, ex_stdout, ex_stderr = _run_streaming(
            sandbox,
            "bash",
            ["-lc", extract_cmd],
            cwd=current_cwd,
            on_output=on_output,
        )
        if ex_exit != 0:
            raise BuildError(
                f"extraction failed for {step.url}\n{ex_stderr}",
                step_type="download",
                exit_code=ex_exit,
                stderr=ex_stderr,
            )
        _run_streaming(
            sandbox,
            "bash",
            ["-lc", f"rm -f '{download_target}'"],
            cwd=current_cwd,
            on_output=on_output,
        )

    duration = int((time.monotonic() - t0) * 1000)
    return StepResult(
        step_type="download", detail=step.url, exit_code=0, duration_ms=duration
    )


def _execute_file_step(
    sandbox: Sandbox,
    step: FileStep,
    current_cwd: str | None = None,
    on_output: OutputCallback | None = None,
) -> StepResult:
    """Execute a file write step."""
    t0 = time.monotonic()

    _run_streaming(
        sandbox,
        "bash",
        ["-lc", f"mkdir -p \"$(dirname '{step.path}')\""],
        cwd=current_cwd,
        on_output=on_output,
    )
    sandbox.write_files([{"path": step.path, "content": step.content.encode("utf-8")}])

    if step.mode != 0o644:
        _run_streaming(
            sandbox,
            "bash",
            ["-lc", f"chmod {oct(step.mode)[2:]} '{step.path}'"],
            cwd=current_cwd,
            on_output=on_output,
        )

    duration = int((time.monotonic() - t0) * 1000)
    return StepResult(
        step_type="file", detail=step.path, exit_code=0, duration_ms=duration
    )


def _execute_mkdir_step(
    sandbox: Sandbox,
    step: MkdirStep,
    current_cwd: str | None = None,
    on_output: OutputCallback | None = None,
) -> StepResult:
    """Execute a mkdir step using the SDK's mk_dir."""
    t0 = time.monotonic()
    sandbox.mk_dir(step.path, cwd=current_cwd)
    duration = int((time.monotonic() - t0) * 1000)
    return StepResult(
        step_type="mkdir", detail=step.path, exit_code=0, duration_ms=duration
    )


def _execute_cwd_step(
    sandbox: Sandbox,
    step: CwdStep,
    on_output: OutputCallback | None = None,
) -> StepResult:
    """Execute a cwd step: implicitly creates the directory, returns new cwd."""
    t0 = time.monotonic()
    try:
        sandbox.mk_dir(step.path)
    except Exception:
        # Directory may already exist (e.g. from a git clone source).
        # Verify it exists by running a quick check; if not, re-raise.
        exit_code, _, _ = _run_streaming(
            sandbox, "test", ["-d", step.path], on_output=on_output
        )
        if exit_code != 0:
            raise BuildError(
                f"workdir failed: directory '{step.path}' does not exist and could not be created",
                step_type="cwd",
            )
    duration = int((time.monotonic() - t0) * 1000)
    return StepResult(
        step_type="cwd", detail=step.path, exit_code=0, duration_ms=duration
    )


def _execute_env_step(
    sandbox: Sandbox,
    step: EnvStep,
    on_output: OutputCallback | None = None,
) -> StepResult:
    """Execute an env step: persist KEY=VALUE in /etc/environment."""
    t0 = time.monotonic()
    # Append to /etc/environment so it persists across snapshot restore
    line = f"{step.key}={step.value}"
    cmd = f"echo '{line}' | sudo tee -a /etc/environment > /dev/null"
    exit_code, stdout, stderr = _run_streaming(
        sandbox,
        "bash",
        ["-lc", cmd],
        sudo=False,
        on_output=on_output,
    )
    if exit_code != 0:
        raise BuildError(
            f"env persist failed (exit code {exit_code}): {step.key}\n{stderr}",
            step_type="env",
            exit_code=exit_code,
            stderr=stderr,
        )
    duration = int((time.monotonic() - t0) * 1000)
    return StepResult(
        step_type="env",
        detail=f"{step.key}={step.value}",
        exit_code=0,
        duration_ms=duration,
    )


def _execute_copy_step(
    sandbox: Sandbox,
    step: CopyStep,
    snap_dir: str | None = None,
    current_cwd: str | None = None,
    on_output: OutputCallback | None = None,
) -> StepResult:
    """Execute a copy step: upload local files/directories to the sandbox."""
    t0 = time.monotonic()

    src_path = Path(step.src)
    if not src_path.is_absolute() and snap_dir:
        src_path = Path(snap_dir) / src_path

    if not src_path.exists():
        raise BuildError(
            f"copy source not found: {src_path}",
            step_type="copy",
        )

    if src_path.is_dir():
        # Recursively read all files and upload as a batch
        files = []
        for f in sorted(src_path.rglob("*")):
            if f.is_file():
                rel = f.relative_to(src_path)
                files.append(
                    {
                        "path": str(PurePosixPath(step.dest) / rel),
                        "content": f.read_bytes(),
                    }
                )
        if files:
            sandbox.write_files(files)
        detail = f"{step.src} -> {step.dest} ({len(files)} files)"
    else:
        # Single file
        content = src_path.read_bytes()
        sandbox.write_files([{"path": step.dest, "content": content}])
        detail = f"{step.src} -> {step.dest}"

    # Set permissions if specified
    if step.mode is not None:
        mode_str = oct(step.mode)[2:]
        if src_path.is_dir():
            _run_streaming(
                sandbox,
                "chmod",
                ["-R", mode_str, step.dest],
                sudo=True,
                on_output=on_output,
            )
        else:
            _run_streaming(
                sandbox,
                "chmod",
                [mode_str, step.dest],
                sudo=True,
                on_output=on_output,
            )

    duration = int((time.monotonic() - t0) * 1000)
    return StepResult(
        step_type="copy", detail=detail, exit_code=0, duration_ms=duration
    )


def _execute_script_step(
    sandbox: Sandbox,
    step: ScriptStep,
    snap_dir: str | None = None,
    current_cwd: str | None = None,
    on_output: OutputCallback | None = None,
) -> StepResult:
    """Execute a script step: inline content or local file."""
    t0 = time.monotonic()
    effective_cwd = step.cwd or current_cwd

    if step.src:
        # Read local file, upload to sandbox, execute, clean up
        src_path = Path(step.src)
        if not src_path.is_absolute() and snap_dir:
            src_path = Path(snap_dir) / src_path
        if not src_path.exists():
            raise BuildError(
                f"script source not found: {src_path}",
                step_type="script",
            )
        content = src_path.read_bytes()
        tmp_path = "/tmp/_vsnap_script"
        sandbox.write_files([{"path": tmp_path, "content": content}])
        _run_streaming(sandbox, "chmod", ["+x", tmp_path], on_output=on_output)
        exit_code, stdout, stderr = _run_streaming(
            sandbox,
            step.shell,
            [tmp_path],
            cwd=effective_cwd,
            env=step.env,
            sudo=step.sudo,
            on_output=on_output,
        )
        _run_streaming(sandbox, "rm", ["-f", tmp_path], on_output=on_output)
        detail = step.src
    else:
        # Inline content -- pass via -c flag
        exit_code, stdout, stderr = _run_streaming(
            sandbox,
            step.shell,
            ["-c", step.content],
            cwd=effective_cwd,
            env=step.env,
            sudo=step.sudo,
            on_output=on_output,
        )
        first_line = (step.content or "").strip().split("\n")[0]
        detail = first_line if len(first_line) <= 60 else first_line[:57] + "..."

    if exit_code != 0:
        raise BuildError(
            f"script failed (exit code {exit_code}): {detail}\n{stderr}",
            step_type="script",
            exit_code=exit_code,
            stderr=stderr,
        )

    duration = int((time.monotonic() - t0) * 1000)
    return StepResult(
        step_type="script",
        detail=detail,
        exit_code=exit_code,
        duration_ms=duration,
    )


def execute_build(
    plan: BuildPlan,
    *,
    token: str | None = None,
    project_id: str | None = None,
    team_id: str | None = None,
    on_output: OutputCallback | None = None,
    on_step_start: Callable | None = None,
    on_step_complete: Callable | None = None,
) -> BuildResult:
    """Execute a build plan and return the result.

    Creates a sandbox, executes all steps in order, then snapshots.
    On failure, the sandbox is stopped and a BuildError is raised.
    """
    build_result = BuildResult()
    sandbox = None

    try:
        # Build sandbox creation kwargs from SourceConfig
        # Resolve ${VAR} patterns from os.environ before using any values
        create_kwargs: dict[str, object] = {}
        source_cfg = _resolve_source_config(plan.config.source)

        if source_cfg is not None:
            # Runtime
            if source_cfg.type in ("snapshot", "git", "tarball"):
                if source_cfg.runtime:
                    create_kwargs["runtime"] = source_cfg.runtime
            else:
                create_kwargs["runtime"] = source_cfg.type

            # SDK source dict
            sdk_source = _build_source(source_cfg)
            if sdk_source is not None:
                create_kwargs["source"] = sdk_source

            # Timeout (default 30 min safety net)
            create_kwargs["timeout"] = source_cfg.timeout or 1_800_000

            # vCPUs
            if source_cfg.vcpus:
                create_kwargs["resources"] = {"vcpus": source_cfg.vcpus}

            # Env, ports, network_policy
            if source_cfg.env:
                create_kwargs["env"] = source_cfg.env
            if source_cfg.ports:
                create_kwargs["ports"] = source_cfg.ports

            np = _build_network_policy(source_cfg.network_policy)
            if np is not None:
                create_kwargs["network_policy"] = np
        else:
            create_kwargs["timeout"] = 1_800_000

        if token:
            create_kwargs["token"] = token
        if project_id:
            create_kwargs["project_id"] = project_id
        if team_id:
            create_kwargs["team_id"] = team_id

        # Create the sandbox
        sandbox = Sandbox.create(**create_kwargs)  # type: ignore[arg-type]
        build_result.sandbox_id = sandbox.sandbox_id

        # Track current working directory across steps
        current_cwd: str | None = None

        # Execute steps in order
        for i, step in enumerate(plan.steps):
            if on_step_start:
                on_step_start(i, step)

            # Resolve ${VAR} patterns from os.environ in all string fields
            step = _resolve_step(step)

            try:
                if isinstance(step, CwdStep):
                    step_result = _execute_cwd_step(sandbox, step, on_output)
                    current_cwd = step.path
                elif isinstance(step, MkdirStep):
                    step_result = _execute_mkdir_step(
                        sandbox, step, current_cwd, on_output
                    )
                elif isinstance(step, PackageStep):
                    step_result = _execute_package_step(sandbox, step, on_output)
                elif isinstance(step, RunStep):
                    step_result = _execute_run_step(
                        sandbox, step, current_cwd, on_output
                    )
                elif isinstance(step, DownloadStep):
                    step_result = _execute_download_step(
                        sandbox, step, current_cwd, on_output
                    )
                elif isinstance(step, FileStep):
                    step_result = _execute_file_step(
                        sandbox, step, current_cwd, on_output
                    )
                elif isinstance(step, EnvStep):
                    step_result = _execute_env_step(sandbox, step, on_output)
                elif isinstance(step, CopyStep):
                    step_result = _execute_copy_step(
                        sandbox, step, plan.snap_dir, current_cwd, on_output
                    )
                elif isinstance(step, ScriptStep):
                    step_result = _execute_script_step(
                        sandbox, step, plan.snap_dir, current_cwd, on_output
                    )
                else:
                    raise BuildError(f"unknown step type: {type(step).__name__}")
            except BuildError as e:
                e.step_index = i
                build_result.error = str(e)
                build_result.status = "failed"
                raise

            build_result.step_results.append(step_result)

            if on_step_complete:
                on_step_complete(i, step_result)

        # Snapshot the sandbox
        snapshot = sandbox.snapshot()
        sandbox = None

        build_result.snapshot_id = snapshot.snapshot_id
        build_result.status = snapshot.status
        build_result.size_bytes = snapshot.size_bytes

        return build_result

    except BuildError:
        if sandbox is not None:
            try:
                sandbox.stop()
            except Exception:
                pass
        raise

    except Exception as e:
        if sandbox is not None:
            try:
                sandbox.stop()
            except Exception:
                pass
        raise BuildError(f"unexpected error: {e}") from e
