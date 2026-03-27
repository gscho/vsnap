"""SnapContext: collects DSL directive calls during Starlark execution."""

from __future__ import annotations

from vsnap.errors import ValidationError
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

VALID_RUNTIMES = {"node24", "node22", "python3.13"}
VALID_PACKAGE_ACTIONS = {"install", "update", "remove"}
VALID_NETWORK_POLICIES = {"allow-all", "deny-all"}
VALID_SOURCE_TYPES = {"snapshot", "git", "tarball"}


def _validate_network_policy(policy: object) -> str | NetworkPolicyCustomConfig:
    """Validate and return a network policy value."""
    if isinstance(policy, str):
        if policy not in VALID_NETWORK_POLICIES:
            raise ValidationError(
                f"invalid network_policy '{policy}', "
                f"must be one of: {', '.join(sorted(VALID_NETWORK_POLICIES))} "
                f"or a dict with 'allow', 'subnet_allow', 'subnet_deny' keys"
            )
        return policy
    elif isinstance(policy, dict):
        allow = policy.get("allow")
        subnet_allow = policy.get("subnet_allow")
        subnet_deny = policy.get("subnet_deny")

        if allow is not None:
            if not isinstance(allow, list) or not all(
                isinstance(d, str) for d in allow
            ):
                raise ValidationError(
                    "network_policy 'allow' must be a list of strings"
                )
        if subnet_allow is not None:
            if not isinstance(subnet_allow, list) or not all(
                isinstance(s, str) for s in subnet_allow
            ):
                raise ValidationError(
                    "network_policy 'subnet_allow' must be a list of strings"
                )
        if subnet_deny is not None:
            if not isinstance(subnet_deny, list) or not all(
                isinstance(s, str) for s in subnet_deny
            ):
                raise ValidationError(
                    "network_policy 'subnet_deny' must be a list of strings"
                )

        return NetworkPolicyCustomConfig(
            allow=allow,
            subnet_allow=subnet_allow,
            subnet_deny=subnet_deny,
        )
    else:
        raise ValidationError(
            f"network_policy must be a string or dict, got {type(policy).__name__}"
        )


class SnapContext:
    """Collects DSL calls made during .snap file execution and builds a BuildPlan.

    Each public method corresponds to a DSL function injected into Starlark.
    Methods are called in source order by the Starlark interpreter.
    """

    def __init__(self, snap_dir: str | None = None) -> None:
        self._config = SandboxConfig()
        self._steps: list[Step] = []
        self._snap_dir = snap_dir

    def build_plan(self) -> BuildPlan:
        """Return the collected build plan."""
        return BuildPlan(
            config=self._config,
            steps=list(self._steps),
            snap_dir=self._snap_dir,
        )

    # -- Configuration directive --

    def source(self, type_or_runtime: str, **kwargs: object) -> None:
        """Configure the sandbox source.

        Usage:
            source("node22")
            source("node22", timeout=600000, vcpus=2, env={"K": "V"}, ports=[3000])
            source("snapshot", snapshot_id="snap_abc", network_policy="allow-all")
            source("git", url="...", runtime="node22", depth=1)
            source("tarball", url="...", runtime="node22")
        """
        if not isinstance(type_or_runtime, str):
            raise ValidationError(
                f"source type must be a string, got {type(type_or_runtime).__name__}"
            )
        if self._config.source is not None:
            raise ValidationError("source() can only be called once")

        # -- Validate common kwargs --
        timeout = kwargs.get("timeout")
        if timeout is not None:
            if not isinstance(timeout, int):
                raise ValidationError(
                    f"source timeout must be an integer, got {type(timeout).__name__}"
                )
            if timeout <= 0:
                raise ValidationError(f"source timeout must be positive, got {timeout}")

        vcpus = kwargs.get("vcpus")
        if vcpus is not None:
            if not isinstance(vcpus, int):
                raise ValidationError(
                    f"source vcpus must be an integer, got {type(vcpus).__name__}"
                )
            if vcpus <= 0:
                raise ValidationError(f"source vcpus must be positive, got {vcpus}")

        env_val: dict[str, str] = {}
        env_raw = kwargs.get("env")
        if env_raw is not None:
            if not isinstance(env_raw, dict):
                raise ValidationError(
                    f"source env must be a dict, got {type(env_raw).__name__}"
                )
            for k, v in env_raw.items():
                if not isinstance(k, str) or not isinstance(v, str):
                    raise ValidationError("source env keys and values must be strings")
            env_val = dict(env_raw)

        ports_val: list[int] = []
        ports_raw = kwargs.get("ports")
        if ports_raw is not None:
            if not isinstance(ports_raw, list):
                raise ValidationError(
                    f"source ports must be a list, got {type(ports_raw).__name__}"
                )
            for p in ports_raw:
                if not isinstance(p, int):
                    raise ValidationError(
                        f"source port must be an integer, got {type(p).__name__}"
                    )
                if not (1 <= p <= 65535):
                    raise ValidationError(
                        f"source port must be between 1 and 65535, got {p}"
                    )
            ports_val = list(ports_raw)

        np_val: str | NetworkPolicyCustomConfig | None = None
        np_raw = kwargs.get("network_policy")
        if np_raw is not None:
            np_val = _validate_network_policy(np_raw)

        # -- Validate runtime kwarg (for non-runtime source types) --
        def _validate_runtime_kwarg() -> str | None:
            runtime = kwargs.get("runtime")
            if runtime is not None:
                if not isinstance(runtime, str) or runtime not in VALID_RUNTIMES:
                    raise ValidationError(
                        f"source runtime must be one of: {', '.join(sorted(VALID_RUNTIMES))}"
                    )
            return runtime

        # -- Build SourceConfig based on type --
        if type_or_runtime in VALID_RUNTIMES:
            self._config.source = SourceConfig(
                type=type_or_runtime,
                timeout=timeout,
                vcpus=vcpus,
                env=env_val,
                ports=ports_val,
                network_policy=np_val,
            )

        elif type_or_runtime == "snapshot":
            snapshot_id = kwargs.get("snapshot_id")
            if not snapshot_id or not isinstance(snapshot_id, str):
                raise ValidationError(
                    "source('snapshot') requires snapshot_id as a string"
                )
            self._config.source = SourceConfig(
                type="snapshot",
                snapshot_id=snapshot_id,
                runtime=_validate_runtime_kwarg(),
                timeout=timeout,
                vcpus=vcpus,
                env=env_val,
                ports=ports_val,
                network_policy=np_val,
            )

        elif type_or_runtime == "git":
            url = kwargs.get("url")
            if not url or not isinstance(url, str):
                raise ValidationError("source('git') requires url as a string")
            depth = kwargs.get("depth")
            if depth is not None and not isinstance(depth, int):
                raise ValidationError("source('git') depth must be an integer")
            revision = kwargs.get("revision")
            if revision is not None and not isinstance(revision, str):
                raise ValidationError("source('git') revision must be a string")
            username = kwargs.get("username")
            if username is not None and not isinstance(username, str):
                raise ValidationError("source('git') username must be a string")
            password = kwargs.get("password")
            if password is not None and not isinstance(password, str):
                raise ValidationError("source('git') password must be a string")
            self._config.source = SourceConfig(
                type="git",
                url=url,
                runtime=_validate_runtime_kwarg(),
                depth=depth,
                revision=revision,
                username=username,
                password=password,
                timeout=timeout,
                vcpus=vcpus,
                env=env_val,
                ports=ports_val,
                network_policy=np_val,
            )

        elif type_or_runtime == "tarball":
            url = kwargs.get("url")
            if not url or not isinstance(url, str):
                raise ValidationError("source('tarball') requires url as a string")
            self._config.source = SourceConfig(
                type="tarball",
                url=url,
                runtime=_validate_runtime_kwarg(),
                timeout=timeout,
                vcpus=vcpus,
                env=env_val,
                ports=ports_val,
                network_policy=np_val,
            )

        else:
            raise ValidationError(
                f"invalid source '{type_or_runtime}', must be a runtime "
                f"({', '.join(sorted(VALID_RUNTIMES))}) or one of: "
                f"{', '.join(sorted(VALID_SOURCE_TYPES))}"
            )

    # -- Build step directives (appended in source order) --

    def env(self, key: str, value: str) -> None:
        """Persist an environment variable in the sandbox filesystem.

        Writes to /etc/environment so it survives snapshot restore.
        Different from source(env=...) which sets creation-time env vars.
        """
        if not isinstance(key, str):
            raise ValidationError(f"env key must be a string, got {type(key).__name__}")
        if not isinstance(value, str):
            raise ValidationError(
                f"env value must be a string, got {type(value).__name__}"
            )
        if not key.strip():
            raise ValidationError("env key cannot be empty")
        self._steps.append(EnvStep(key=key, value=value))

    def package(self, action: str, names: list) -> None:  # type: ignore[type-arg]
        if not isinstance(action, str):
            raise ValidationError(
                f"package action must be a string, got {type(action).__name__}"
            )
        if action not in VALID_PACKAGE_ACTIONS:
            raise ValidationError(
                f"invalid package action '{action}', "
                f"must be one of: {', '.join(sorted(VALID_PACKAGE_ACTIONS))}"
            )
        if not isinstance(names, list):
            raise ValidationError(
                f"package names must be a list, got {type(names).__name__}"
            )
        if not names:
            raise ValidationError("package names list cannot be empty")
        if not all(isinstance(n, str) for n in names):
            raise ValidationError("all package names must be strings")
        self._steps.append(PackageStep(action=action, packages=list(names)))

    def run(
        self,
        command: str,
        sudo: bool = False,
        cwd: str = "",
        env: dict = None,  # type: ignore[type-arg]
    ) -> None:
        if not isinstance(command, str):
            raise ValidationError(
                f"run command must be a string, got {type(command).__name__}"
            )
        if not command.strip():
            raise ValidationError("run command cannot be empty")
        if not isinstance(sudo, bool):
            raise ValidationError(f"run sudo must be a bool, got {type(sudo).__name__}")

        cwd_val: str | None = cwd if cwd else None
        if cwd_val is not None and not isinstance(cwd, str):
            raise ValidationError(f"run cwd must be a string, got {type(cwd).__name__}")

        env_val: dict[str, str] | None = None
        if env is not None:
            if not isinstance(env, dict):
                raise ValidationError(
                    f"run env must be a dict, got {type(env).__name__}"
                )
            for k, v in env.items():
                if not isinstance(k, str) or not isinstance(v, str):
                    raise ValidationError("run env keys and values must be strings")
            env_val = dict(env)

        self._steps.append(
            RunStep(command=command, sudo=sudo, cwd=cwd_val, env=env_val)
        )

    def download(
        self,
        url: str,
        dest: str = "",
        extract: bool = False,
        checksum: str = "",
    ) -> None:
        if not isinstance(url, str):
            raise ValidationError(
                f"download url must be a string, got {type(url).__name__}"
            )
        if not url.strip():
            raise ValidationError("download url cannot be empty")
        if not dest:
            raise ValidationError("download 'dest' is required")
        if not isinstance(dest, str):
            raise ValidationError(
                f"download dest must be a string, got {type(dest).__name__}"
            )
        if not isinstance(extract, bool):
            raise ValidationError(
                f"download extract must be a bool, got {type(extract).__name__}"
            )

        checksum_val: str | None = checksum if checksum else None
        if checksum_val is not None:
            if not isinstance(checksum, str):
                raise ValidationError(
                    f"download checksum must be a string, got {type(checksum).__name__}"
                )
            if ":" not in checksum_val:
                raise ValidationError(
                    f"download checksum must be in 'algorithm:hash' format, got '{checksum_val}'"
                )

        self._steps.append(
            DownloadStep(url=url, dest=dest, extract=extract, checksum=checksum_val)
        )

    def file(self, path: str, content: str = "", mode: int = 0o644) -> None:
        if not isinstance(path, str):
            raise ValidationError(
                f"file path must be a string, got {type(path).__name__}"
            )
        if not path.strip():
            raise ValidationError("file path cannot be empty")
        if not isinstance(content, str):
            raise ValidationError(
                f"file content must be a string, got {type(content).__name__}"
            )
        if not isinstance(mode, int):
            raise ValidationError(
                f"file mode must be an integer, got {type(mode).__name__}"
            )
        self._steps.append(FileStep(path=path, content=content, mode=mode))

    def mkdir(self, path: str) -> None:
        if not isinstance(path, str):
            raise ValidationError(
                f"mkdir path must be a string, got {type(path).__name__}"
            )
        if not path.strip():
            raise ValidationError("mkdir path cannot be empty")
        self._steps.append(MkdirStep(path=path))

    def cwd(self, path: str) -> None:
        if not isinstance(path, str):
            raise ValidationError(
                f"cwd path must be a string, got {type(path).__name__}"
            )
        if not path.strip():
            raise ValidationError("cwd path cannot be empty")
        self._steps.append(CwdStep(path=path))

    def copy(self, src: str, dest: str = "", mode: int = 0) -> None:
        """Copy a local file or directory into the sandbox.

        Args:
            src: Local path, relative to the .snap file's directory.
            dest: Destination path in the sandbox.
            mode: Optional file permissions (0 means don't change).
        """
        if not isinstance(src, str):
            raise ValidationError(
                f"copy src must be a string, got {type(src).__name__}"
            )
        if not src.strip():
            raise ValidationError("copy src cannot be empty")
        if not dest:
            raise ValidationError("copy 'dest' is required")
        if not isinstance(dest, str):
            raise ValidationError(
                f"copy dest must be a string, got {type(dest).__name__}"
            )
        if mode and not isinstance(mode, int):
            raise ValidationError(
                f"copy mode must be an integer, got {type(mode).__name__}"
            )
        self._steps.append(CopyStep(src=src, dest=dest, mode=mode if mode else None))

    def script(
        self,
        content: str = "",
        src: str = "",
        sudo: bool = False,
        shell: str = "bash",
        cwd: str = "",
        env: dict = None,  # type: ignore[type-arg]
    ) -> None:
        """Execute a multi-line shell script in the sandbox.

        Either `content` (inline script) or `src` (local file) must be provided.

        Args:
            content: Inline script content.
            src: Local script file path, relative to the .snap file's directory.
            sudo: Whether to run with sudo.
            shell: Shell to execute with (default: "bash").
            cwd: Working directory override for this script.
            env: Per-script environment variables.
        """
        content_val = content if content else None
        src_val = src if src else None

        if content_val and src_val:
            raise ValidationError("script() cannot have both content and src")
        if not content_val and not src_val:
            raise ValidationError("script() requires either content or src")

        if not isinstance(sudo, bool):
            raise ValidationError(
                f"script sudo must be a bool, got {type(sudo).__name__}"
            )
        if not isinstance(shell, str) or not shell.strip():
            raise ValidationError(f"script shell must be a non-empty string")

        cwd_val: str | None = cwd if cwd else None
        if cwd_val is not None and not isinstance(cwd, str):
            raise ValidationError(
                f"script cwd must be a string, got {type(cwd).__name__}"
            )

        env_val: dict[str, str] | None = None
        if env is not None:
            if not isinstance(env, dict):
                raise ValidationError(
                    f"script env must be a dict, got {type(env).__name__}"
                )
            for k, v in env.items():
                if not isinstance(k, str) or not isinstance(v, str):
                    raise ValidationError("script env keys and values must be strings")
            env_val = dict(env)

        self._steps.append(
            ScriptStep(
                content=content_val,
                src=src_val,
                sudo=sudo,
                shell=shell,
                cwd=cwd_val,
                env=env_val,
            )
        )
