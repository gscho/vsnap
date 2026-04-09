"""Data models for vsnap build plans."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class NetworkPolicyCustomConfig:
    """Custom network policy configuration."""

    allow: list[str] | None = None
    subnet_allow: list[str] | None = None
    subnet_deny: list[str] | None = None


@dataclass
class SourceConfig:
    """Source to initialize the sandbox from (runtime, snapshot, git, or tarball).

    For runtime sources, `type` is the runtime name (e.g., "node22").
    For other sources, `type` is "snapshot", "git", or "tarball".

    All Sandbox.create() parameters live here.
    """

    type: str  # runtime name (e.g. "node22") | "snapshot" | "git" | "tarball"

    # Sandbox creation options (apply to all source types)
    runtime: str | None = None  # explicit runtime for git/tarball/snapshot sources
    timeout: int | None = None
    vcpus: int | None = None
    env: dict[str, str] = field(default_factory=dict)
    ports: list[int] = field(default_factory=list)
    network_policy: str | NetworkPolicyCustomConfig | None = None

    # snapshot fields
    snapshot_id: str | None = None

    # git / tarball fields
    url: str | None = None

    # git-only fields
    depth: int | None = None
    revision: str | None = None
    username: str | None = None
    password: str | None = None


@dataclass
class SandboxConfig:
    """Top-level sandbox configuration. Everything lives on source."""

    source: SourceConfig | None = None


# -- Step types (executed in source order) --


@dataclass
class PackageStep:
    """Install, update, or remove system packages via dnf."""

    action: str  # "install" | "update" | "remove"
    packages: list[str] = field(default_factory=list)


@dataclass
class RunStep:
    """Run an arbitrary shell command."""

    command: str
    sudo: bool = False
    cwd: str | None = None  # overrides global cwd for this command only
    env: dict[str, str] | None = None  # per-command env vars


@dataclass
class DownloadStep:
    """Download a file into the sandbox."""

    url: str
    dest: str
    extract: bool = False
    checksum: str | None = None
    headers: dict[str, str] | None = None


@dataclass
class FileStep:
    """Write an inline file into the sandbox."""

    path: str
    content: str
    mode: int = 0o644


@dataclass
class MkdirStep:
    """Create a directory in the sandbox."""

    path: str


@dataclass
class CwdStep:
    """Change working directory for subsequent commands (implicitly creates the directory)."""

    path: str


@dataclass
class EnvStep:
    """Persist an environment variable in the sandbox filesystem.

    Writes KEY=VALUE to /etc/environment so it survives snapshot restore.
    """

    key: str
    value: str


@dataclass
class CopyStep:
    """Copy a local file or directory into the sandbox."""

    src: str  # local path (relative to .snap file directory)
    dest: str  # sandbox destination path
    mode: int | None = None  # optional file permissions (None = don't change)


@dataclass
class ScriptStep:
    """Execute a multi-line shell script in the sandbox.

    Either `content` (inline script) or `src` (local file) must be provided.
    """

    content: str | None = None  # inline script content
    src: str | None = None  # local file path (relative to .snap file directory)
    sudo: bool = False
    shell: str = "bash"  # shell to execute with (bash, sh, python3, etc.)
    cwd: str | None = None
    env: dict[str, str] | None = None


Step = (
    PackageStep
    | RunStep
    | DownloadStep
    | FileStep
    | MkdirStep
    | CwdStep
    | EnvStep
    | CopyStep
    | ScriptStep
)


@dataclass
class BuildPlan:
    """A fully resolved build plan ready for execution."""

    config: SandboxConfig = field(default_factory=SandboxConfig)
    steps: list[Step] = field(default_factory=list)
    snap_dir: str | None = (
        None  # directory containing the .snap file, for resolving copy/script paths
    )


@dataclass
class StepResult:
    """Result of executing a single build step."""

    step_type: str
    detail: str
    exit_code: int | None = None
    duration_ms: int | None = None
    error: str | None = None


@dataclass
class BuildResult:
    """Result of a full build execution."""

    snapshot_id: str | None = None
    sandbox_id: str | None = None
    status: str = "unknown"
    size_bytes: int | None = None
    step_results: list[StepResult] = field(default_factory=list)
    error: str | None = None
