"""Builder: validates parsed directives and produces a BuildPlan.

Takes the IR from parser.py (list of Directive objects) and applies all
semantic validation rules, producing the same BuildPlan/models that the
executor expects.
"""

from __future__ import annotations

from vsnap.errors import ParseError
from vsnap.models import (
    BuildPlan,
    CopyStep,
    CwdStep,
    DownloadStep,
    EnvStep,
    FileStep,
    MkdirStep,
    NetworkPolicyCustomConfig,
    PackageStep,
    RunStep,
    SandboxConfig,
    ScriptStep,
    SourceConfig,
    Step,
)
from vsnap.parser import Directive

VALID_RUNTIMES = {"node24", "node22", "python3.13"}
VALID_NETWORK_POLICIES = {"allow-all", "deny-all"}
_VALID_RUNTIMES_STR = ", ".join(sorted(VALID_RUNTIMES))


def _parse_env_arg(d: Directive, context: str = "") -> tuple[str, str]:
    """Parse a single KEY=VALUE argument from an env directive.

    Returns (key, value). Raises ParseError if the format is wrong.
    """
    ctx = f" inside {context}" if context else ""
    if len(d.args) != 1:
        raise ParseError(
            message=f"env{ctx} requires KEY=VALUE format",
            filename=d.filename,
            line=d.line,
        )
    arg = d.args[0]
    if "=" not in arg:
        raise ParseError(
            message=f"env{ctx} requires KEY=VALUE format, got '{arg}'",
            filename=d.filename,
            line=d.line,
        )
    key, value = arg.split("=", 1)
    if not key.strip():
        raise ParseError(
            message="env key cannot be empty",
            filename=d.filename,
            line=d.line,
        )
    return key, value


# Source directives (exactly one required, must appear before steps)
_SOURCE_DIRECTIVES = {"runtime", "snapshot", "git", "tarball"}

# Step directives (in order, after source)
_STEP_DIRECTIVES = {
    "env",
    "install",
    "remove",
    "update",
    "workdir",
    "mkdir",
    "run",
    "script",
    "copy",
    "file",
    "download",
}

_ALL_DIRECTIVES = _SOURCE_DIRECTIVES | _STEP_DIRECTIVES


def build(
    directives: list[Directive],
    snap_dir: str | None = None,
) -> BuildPlan:
    """Validate directives and produce a BuildPlan.

    Args:
        directives: Parsed directives from parser.parse().
        snap_dir: Directory containing the .snap file, for resolving relative paths.

    Returns:
        A fully validated BuildPlan.

    Raises:
        ParseError: On unknown directives or structural issues (with line info).
        ValidationError: On semantic validation failures.
    """
    config = SandboxConfig()
    steps: list[Step] = []

    for d in directives:
        if d.name not in _ALL_DIRECTIVES:
            raise ParseError(
                message=f"unknown directive '{d.name}'",
                filename=d.filename,
                line=d.line,
            )

        # Source directives
        if d.name in _SOURCE_DIRECTIVES:
            if config.source is not None:
                raise ParseError(
                    message="source already defined"
                    " (only one of runtime/snapshot/git/tarball allowed)",
                    filename=d.filename,
                    line=d.line,
                )
            config.source = _build_source(d)
            continue

        # Step directives
        new_steps = _build_step(d)
        steps.extend(new_steps)

    return BuildPlan(config=config, steps=steps, snap_dir=snap_dir)


# -- Source directive builders --


def _build_source(d: Directive) -> SourceConfig:
    """Build a SourceConfig from a source directive."""
    if d.name == "runtime":
        return _build_runtime_source(d)
    elif d.name == "snapshot":
        return _build_snapshot_source(d)
    elif d.name == "git":
        return _build_git_source(d)
    elif d.name == "tarball":
        return _build_tarball_source(d)
    else:
        raise ParseError(
            message=f"unknown source directive '{d.name}'",
            filename=d.filename,
            line=d.line,
        )


def _build_runtime_source(d: Directive) -> SourceConfig:
    """Build SourceConfig for `runtime <name> { ... }`."""
    if len(d.args) != 1:
        raise ParseError(
            message="runtime requires exactly one argument (the runtime name)",
            filename=d.filename,
            line=d.line,
        )

    runtime_name = d.args[0]
    if runtime_name not in VALID_RUNTIMES:
        raise ParseError(
            message=f"invalid runtime '{runtime_name}', must be one of: {_VALID_RUNTIMES_STR}",
            filename=d.filename,
            line=d.line,
        )

    env, ports, network_policy, timeout, vcpus = _parse_source_block(d)

    return SourceConfig(
        type=runtime_name,
        timeout=timeout,
        vcpus=vcpus,
        env=env,
        ports=ports,
        network_policy=network_policy,
    )


def _build_snapshot_source(d: Directive) -> SourceConfig:
    """Build SourceConfig for `snapshot <id> { ... }`."""
    if len(d.args) < 1:
        raise ParseError(
            message="snapshot requires a snapshot ID argument",
            filename=d.filename,
            line=d.line,
        )

    snapshot_id = d.args[0]
    env, ports, network_policy, timeout, vcpus = _parse_source_block(d)
    runtime = _extract_block_string(d, "runtime")

    if runtime is not None and runtime not in VALID_RUNTIMES:
        raise ParseError(
            message=f"invalid runtime '{runtime}', must be one of: {_VALID_RUNTIMES_STR}",
            filename=d.filename,
            line=d.line,
        )

    return SourceConfig(
        type="snapshot",
        snapshot_id=snapshot_id,
        runtime=runtime,
        timeout=timeout,
        vcpus=vcpus,
        env=env,
        ports=ports,
        network_policy=network_policy,
    )


def _build_git_source(d: Directive) -> SourceConfig:
    """Build SourceConfig for `git <url> { ... }`."""
    if len(d.args) < 1:
        raise ParseError(
            message="git requires a URL argument",
            filename=d.filename,
            line=d.line,
        )

    url = d.args[0]
    env, ports, network_policy, timeout, vcpus = _parse_source_block(d)
    runtime = _extract_block_string(d, "runtime")
    depth = _extract_block_int(d, "depth")
    revision = _extract_block_string(d, "revision")
    username = _extract_block_string(d, "username")
    password = _extract_block_string(d, "password")

    if runtime is not None and runtime not in VALID_RUNTIMES:
        raise ParseError(
            message=f"invalid runtime '{runtime}', must be one of: {_VALID_RUNTIMES_STR}",
            filename=d.filename,
            line=d.line,
        )

    return SourceConfig(
        type="git",
        url=url,
        runtime=runtime,
        depth=depth,
        revision=revision,
        username=username,
        password=password,
        timeout=timeout,
        vcpus=vcpus,
        env=env,
        ports=ports,
        network_policy=network_policy,
    )


def _build_tarball_source(d: Directive) -> SourceConfig:
    """Build SourceConfig for `tarball <url> { ... }`."""
    if len(d.args) < 1:
        raise ParseError(
            message="tarball requires a URL argument",
            filename=d.filename,
            line=d.line,
        )

    url = d.args[0]
    env, ports, network_policy, timeout, vcpus = _parse_source_block(d)
    runtime = _extract_block_string(d, "runtime")

    if runtime is not None and runtime not in VALID_RUNTIMES:
        raise ParseError(
            message=f"invalid runtime '{runtime}', must be one of: {_VALID_RUNTIMES_STR}",
            filename=d.filename,
            line=d.line,
        )

    return SourceConfig(
        type="tarball",
        url=url,
        runtime=runtime,
        timeout=timeout,
        vcpus=vcpus,
        env=env,
        ports=ports,
        network_policy=network_policy,
    )


# -- Source block parsing helpers --


def _parse_source_block(
    d: Directive,
) -> tuple[
    dict[str, str],
    list[int],
    str | NetworkPolicyCustomConfig | None,
    int | None,
    int | None,
]:
    """Extract common source-block sub-directives.

    Returns (env, ports, network_policy, timeout, vcpus).
    """
    env: dict[str, str] = {}
    ports: list[int] = []
    network_policy: str | NetworkPolicyCustomConfig | None = None
    timeout: int | None = None
    vcpus: int | None = None

    if d.block is None:
        return env, ports, network_policy, timeout, vcpus

    for sub in d.block:
        if sub.name == "env":
            key, value = _parse_env_arg(sub, context="source block")
            env[key] = value

        elif sub.name == "expose":
            if not sub.args:
                raise ParseError(
                    message="expose requires at least one port number",
                    filename=sub.filename,
                    line=sub.line,
                )
            for port_str in sub.args:
                try:
                    port = int(port_str)
                except ValueError:
                    raise ParseError(
                        message=f"expose port must be an integer, got '{port_str}'",
                        filename=sub.filename,
                        line=sub.line,
                    ) from None
                if not (1 <= port <= 65535):
                    raise ParseError(
                        message=f"expose port must be between 1 and 65535, got {port}",
                        filename=sub.filename,
                        line=sub.line,
                    )
                ports.append(port)

        elif sub.name == "network":
            network_policy = _parse_network_policy(sub)

        elif sub.name == "timeout":
            if len(sub.args) != 1:
                raise ParseError(
                    message="timeout requires exactly one argument",
                    filename=sub.filename,
                    line=sub.line,
                )
            try:
                timeout = int(sub.args[0])
            except ValueError:
                raise ParseError(
                    message=f"timeout must be an integer, got '{sub.args[0]}'",
                    filename=sub.filename,
                    line=sub.line,
                ) from None
            if timeout <= 0:
                raise ParseError(
                    message=f"timeout must be positive, got {timeout}",
                    filename=sub.filename,
                    line=sub.line,
                )

        elif sub.name == "vcpus":
            if len(sub.args) != 1:
                raise ParseError(
                    message="vcpus requires exactly one argument",
                    filename=sub.filename,
                    line=sub.line,
                )
            try:
                vcpus = int(sub.args[0])
            except ValueError:
                raise ParseError(
                    message=f"vcpus must be an integer, got '{sub.args[0]}'",
                    filename=sub.filename,
                    line=sub.line,
                ) from None
            if vcpus <= 0:
                raise ParseError(
                    message=f"vcpus must be positive, got {vcpus}",
                    filename=sub.filename,
                    line=sub.line,
                )

        elif sub.name in ("runtime", "depth", "revision", "username", "password"):
            # These are handled by the specific source builder via
            # _extract_block_string / _extract_block_int. Skip here.
            pass

        else:
            raise ParseError(
                message=f"unknown sub-directive '{sub.name}' inside {d.name} block",
                filename=sub.filename,
                line=sub.line,
            )

    return env, ports, network_policy, timeout, vcpus


def _parse_network_policy(
    sub: Directive,
) -> str | NetworkPolicyCustomConfig:
    """Parse a network sub-directive."""
    # Simple string form: network allow-all
    if sub.args and not sub.block:
        policy = sub.args[0]
        if policy not in VALID_NETWORK_POLICIES:
            raise ParseError(
                message=f"invalid network policy '{policy}', must be one of:"
                f" {', '.join(sorted(VALID_NETWORK_POLICIES))}"
                " or a block with allow/subnet_allow/subnet_deny",
                filename=sub.filename,
                line=sub.line,
            )
        return policy

    # Block form: network { allow ...; subnet_allow ...; subnet_deny ... }
    if sub.block is not None:
        allow: list[str] | None = None
        subnet_allow: list[str] | None = None
        subnet_deny: list[str] | None = None

        for item in sub.block:
            if item.name == "allow":
                allow = list(item.args)
            elif item.name == "subnet_allow":
                subnet_allow = list(item.args)
            elif item.name == "subnet_deny":
                subnet_deny = list(item.args)
            else:
                raise ParseError(
                    message=f"unknown network sub-directive '{item.name}',"
                    " expected allow/subnet_allow/subnet_deny",
                    filename=item.filename,
                    line=item.line,
                )

        return NetworkPolicyCustomConfig(
            allow=allow,
            subnet_allow=subnet_allow,
            subnet_deny=subnet_deny,
        )

    raise ParseError(
        message="network requires either a policy name or a block",
        filename=sub.filename,
        line=sub.line,
    )


def _extract_block_string(d: Directive, name: str) -> str | None:
    """Extract a single string sub-directive from a block."""
    if d.block is None:
        return None
    for sub in d.block:
        if sub.name == name:
            if len(sub.args) != 1:
                raise ParseError(
                    message=f"{name} requires exactly one argument",
                    filename=sub.filename,
                    line=sub.line,
                )
            return sub.args[0]
    return None


def _extract_block_int(d: Directive, name: str) -> int | None:
    """Extract a single integer sub-directive from a block."""
    val = _extract_block_string(d, name)
    if val is None:
        return None
    try:
        return int(val)
    except ValueError:
        # Find the sub-directive for error location
        if d.block:
            for sub in d.block:
                if sub.name == name:
                    raise ParseError(
                        message=f"{name} must be an integer, got '{val}'",
                        filename=sub.filename,
                        line=sub.line,
                    ) from None
        raise  # shouldn't reach here


# -- Step directive builders --


def _build_step(d: Directive) -> list[Step]:
    """Build Step object(s) from a step directive.

    Most directives produce a single step. `run { ... }` with a content
    block produces multiple RunSteps.
    """
    if d.name == "env":
        return [_build_env_step(d)]
    elif d.name in ("install", "remove", "update"):
        return [_build_package_step(d)]
    elif d.name == "workdir":
        return [_build_cwd_step(d)]
    elif d.name == "mkdir":
        return [_build_mkdir_step(d)]
    elif d.name == "run":
        return _build_run_steps(d)
    elif d.name == "script":
        return [_build_script_step(d)]
    elif d.name == "copy":
        return [_build_copy_step(d)]
    elif d.name == "file":
        return [_build_file_step(d)]
    elif d.name == "download":
        return [_build_download_step(d)]
    else:
        raise ParseError(
            message=f"unknown step directive '{d.name}'",
            filename=d.filename,
            line=d.line,
        )


def _build_env_step(d: Directive) -> EnvStep:
    """Build an EnvStep from `env KEY=VALUE`."""
    key, value = _parse_env_arg(d)
    return EnvStep(key=key, value=value)


def _build_package_step(d: Directive) -> PackageStep:
    """Build a PackageStep from `install/remove/update <pkg> ...`."""
    # Map directive name to package action
    action = d.name  # install, remove, update
    if not d.args:
        raise ParseError(
            message=f"{d.name} requires at least one package name",
            filename=d.filename,
            line=d.line,
        )
    return PackageStep(action=action, packages=list(d.args))


def _build_cwd_step(d: Directive) -> CwdStep:
    """Build a CwdStep from `workdir <path>`."""
    if len(d.args) != 1:
        raise ParseError(
            message="workdir requires exactly one argument (the path)",
            filename=d.filename,
            line=d.line,
        )
    path = d.args[0]
    if not path.strip():
        raise ParseError(
            message="workdir path cannot be empty",
            filename=d.filename,
            line=d.line,
        )
    return CwdStep(path=path)


def _build_mkdir_step(d: Directive) -> MkdirStep:
    """Build a MkdirStep from `mkdir <path>`."""
    if len(d.args) != 1:
        raise ParseError(
            message="mkdir requires exactly one argument (the path)",
            filename=d.filename,
            line=d.line,
        )
    path = d.args[0]
    if not path.strip():
        raise ParseError(
            message="mkdir path cannot be empty",
            filename=d.filename,
            line=d.line,
        )
    return MkdirStep(path=path)


def _build_run_steps(d: Directive) -> list[Step]:
    """Build RunStep(s) from `run "cmd"` or `run "cmd" { options }`.

    - `run "command"` -> single RunStep
    - `run "command" { sudo; cwd ...; env ... }` -> single RunStep with options
    """
    # Multi-command content blocks are no longer supported
    if d.body is not None:
        raise ParseError(
            message="multi-line run blocks are not supported;"
            " use 'script' with a heredoc or file instead",
            filename=d.filename,
            line=d.line,
        )

    # Single command: run "command" or run "command" { options }
    if not d.args:
        # Detect run { ... } (no command arg, but has a block) and give a helpful message
        if d.block is not None:
            raise ParseError(
                message="multi-line run blocks are not supported;"
                " use 'script' with a heredoc or file instead",
                filename=d.filename,
                line=d.line,
            )
        raise ParseError(
            message="run requires a command argument",
            filename=d.filename,
            line=d.line,
        )

    command = d.args[0]
    if not command.strip():
        raise ParseError(
            message="run command cannot be empty",
            filename=d.filename,
            line=d.line,
        )

    sudo = False
    cwd: str | None = None
    env: dict[str, str] | None = None

    if d.block is not None:
        for sub in d.block:
            if sub.name == "sudo":
                sudo = True
            elif sub.name == "cwd":
                if len(sub.args) != 1:
                    raise ParseError(
                        message="cwd requires exactly one argument",
                        filename=sub.filename,
                        line=sub.line,
                    )
                cwd = sub.args[0]
            elif sub.name == "env":
                key, value = _parse_env_arg(sub, context="run block")
                if env is None:
                    env = {}
                env[key] = value
            else:
                raise ParseError(
                    message=f"unknown sub-directive '{sub.name}' inside run block",
                    filename=sub.filename,
                    line=sub.line,
                )

    return [RunStep(command=command, sudo=sudo, cwd=cwd, env=env)]


def _build_script_step(d: Directive) -> ScriptStep:
    """Build a ScriptStep from script directives.

    Forms:
    - script ./file.sh                -> from file
    - script "inline code"            -> inline content
    - script <<EOF ... EOF            -> heredoc content
    - script ... { sudo; shell ...; } -> with options
    """
    content: str | None = None
    src: str | None = None

    # Heredoc takes priority
    if d.heredoc is not None:
        content = d.heredoc
    elif d.args:
        arg = d.args[0]
        # Heuristic: if it starts with ./ or / and has no spaces, it's a file path
        if (arg.startswith("./") or arg.startswith("/")) and " " not in arg:
            src = arg
        else:
            content = arg
    elif d.body is not None:
        # script block treated as inline content
        content = "\n".join(d.body)

    if content is None and src is None:
        raise ParseError(
            message="script requires content (inline, heredoc, or file path)",
            filename=d.filename,
            line=d.line,
        )

    # Parse options from block
    sudo = False
    shell = "bash"
    cwd: str | None = None
    env: dict[str, str] | None = None

    if d.block is not None:
        for sub in d.block:
            if sub.name == "sudo":
                sudo = True
            elif sub.name == "shell":
                if len(sub.args) != 1:
                    raise ParseError(
                        message="shell requires exactly one argument",
                        filename=sub.filename,
                        line=sub.line,
                    )
                shell = sub.args[0]
            elif sub.name == "cwd":
                if len(sub.args) != 1:
                    raise ParseError(
                        message="cwd requires exactly one argument",
                        filename=sub.filename,
                        line=sub.line,
                    )
                cwd = sub.args[0]
            elif sub.name == "env":
                key, value = _parse_env_arg(sub, context="script block")
                if env is None:
                    env = {}
                env[key] = value
            else:
                raise ParseError(
                    message=f"unknown sub-directive '{sub.name}' inside script block",
                    filename=sub.filename,
                    line=sub.line,
                )

    return ScriptStep(
        content=content,
        src=src,
        sudo=sudo,
        shell=shell,
        cwd=cwd,
        env=env,
    )


def _build_copy_step(d: Directive) -> CopyStep:
    """Build a CopyStep from `copy <src> <dest> [{ mode ... }]`."""
    if len(d.args) < 2:
        raise ParseError(
            message="copy requires two arguments: <src> <dest>",
            filename=d.filename,
            line=d.line,
        )

    src = d.args[0]
    dest = d.args[1]

    if not src.strip():
        raise ParseError(
            message="copy src cannot be empty",
            filename=d.filename,
            line=d.line,
        )
    if not dest.strip():
        raise ParseError(
            message="copy dest cannot be empty",
            filename=d.filename,
            line=d.line,
        )

    mode: int | None = None
    if d.block is not None:
        for sub in d.block:
            if sub.name == "mode":
                if len(sub.args) != 1:
                    raise ParseError(
                        message="mode requires exactly one argument",
                        filename=sub.filename,
                        line=sub.line,
                    )
                mode = _parse_mode(sub.args[0], sub)
            else:
                raise ParseError(
                    message=f"unknown sub-directive '{sub.name}' inside copy block",
                    filename=sub.filename,
                    line=sub.line,
                )

    return CopyStep(src=src, dest=dest, mode=mode)


def _build_file_step(d: Directive) -> FileStep:
    """Build a FileStep from file directives.

    Forms:
    - file /path "content"          -> inline
    - file /path <<EOF ... EOF      -> heredoc
    - file /path ... { mode ... }   -> with mode
    """
    if not d.args:
        raise ParseError(
            message="file requires at least a path argument",
            filename=d.filename,
            line=d.line,
        )

    path = d.args[0]
    if not path.strip():
        raise ParseError(
            message="file path cannot be empty",
            filename=d.filename,
            line=d.line,
        )

    content: str = ""
    mode: int = 0o644

    # Content from heredoc
    if d.heredoc is not None:
        content = d.heredoc
    elif len(d.args) >= 2:
        # Inline content as second arg
        content = d.args[1]

    # Parse block for mode
    if d.block is not None:
        for sub in d.block:
            if sub.name == "mode":
                if len(sub.args) != 1:
                    raise ParseError(
                        message="mode requires exactly one argument",
                        filename=sub.filename,
                        line=sub.line,
                    )
                mode = _parse_mode(sub.args[0], sub)
            else:
                raise ParseError(
                    message=f"unknown sub-directive '{sub.name}' inside file block",
                    filename=sub.filename,
                    line=sub.line,
                )

    return FileStep(path=path, content=content, mode=mode)


def _build_download_step(d: Directive) -> DownloadStep:
    """Build a DownloadStep from `download <url> { dest ...; extract; checksum ... }`."""
    if not d.args:
        raise ParseError(
            message="download requires a URL argument",
            filename=d.filename,
            line=d.line,
        )

    url = d.args[0]
    if not url.strip():
        raise ParseError(
            message="download URL cannot be empty",
            filename=d.filename,
            line=d.line,
        )

    dest: str | None = None
    extract = False
    checksum: str | None = None
    headers: dict[str, str] | None = None

    if d.block is not None:
        for sub in d.block:
            if sub.name == "dest":
                if len(sub.args) != 1:
                    raise ParseError(
                        message="dest requires exactly one argument",
                        filename=sub.filename,
                        line=sub.line,
                    )
                dest = sub.args[0]
            elif sub.name == "extract":
                extract = True
            elif sub.name == "checksum":
                if len(sub.args) != 1:
                    raise ParseError(
                        message="checksum requires exactly one argument",
                        filename=sub.filename,
                        line=sub.line,
                    )
                checksum = sub.args[0]
                if ":" not in checksum:
                    raise ParseError(
                        message=f"checksum must be in 'algorithm:hash' format, got '{checksum}'",
                        filename=sub.filename,
                        line=sub.line,
                    )
            elif sub.name == "headers":
                if sub.block is None:
                    raise ParseError(
                        message="headers requires a block { ... }",
                        filename=sub.filename,
                        line=sub.line,
                    )
                headers = {}
                for header_dir in sub.block:
                    if len(header_dir.args) != 1:
                        raise ParseError(
                            message=f"header '{header_dir.name}'"
                            " requires exactly one value argument",
                            filename=header_dir.filename,
                            line=header_dir.line,
                        )
                    headers[header_dir.name] = header_dir.args[0]
            else:
                raise ParseError(
                    message=f"unknown sub-directive '{sub.name}' inside download block",
                    filename=sub.filename,
                    line=sub.line,
                )

    if dest is None:
        raise ParseError(
            message="download requires a 'dest' sub-directive",
            filename=d.filename,
            line=d.line,
        )

    return DownloadStep(url=url, dest=dest, extract=extract, checksum=checksum, headers=headers)


# -- Helpers --


def _parse_mode(value: str, d: Directive) -> int:
    """Parse a file mode string (e.g. '0755', '0o644') into an integer."""
    try:
        return int(value, 8)
    except ValueError:
        try:
            return int(value, 0)  # handles 0o644, 0x1a4, 420, etc.
        except ValueError:
            raise ParseError(
                message=f"invalid file mode '{value}', expected octal (e.g. 0755)",
                filename=d.filename,
                line=d.line,
            ) from None
