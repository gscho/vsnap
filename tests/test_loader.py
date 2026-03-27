"""Tests for .snap file loading via Starlark."""

from pathlib import Path

import pytest

from vsnap.errors import ParseError
from vsnap.loader import _reset_load_cache, load_snap_file, load_snap_source
from vsnap.models import (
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
)

FIXTURES = Path(__file__).parent / "fixtures"


class TestLoadSnapSource:
    def test_minimal(self):
        plan = load_snap_source('source("node22")')
        assert plan.config.source is not None
        assert plan.config.source.type == "node22"
        assert plan.steps == []

    def test_source_with_all_options(self):
        source = """
source("node22",
    env={"NODE_ENV": "dev"},
    ports=[3000, 9229],
    network_policy="allow-all",
    timeout=600000,
    vcpus=2,
)
"""
        plan = load_snap_source(source)
        src = plan.config.source
        assert src is not None
        assert src.env == {"NODE_ENV": "dev"}
        assert src.ports == [3000, 9229]
        assert src.network_policy == "allow-all"
        assert src.timeout == 600000
        assert src.vcpus == 2

    def test_run_with_options(self):
        source = """
source("node22")
run("npm run build", env={"NODE_ENV": "production"})
run("systemctl start nginx", sudo=True)
run("ls", cwd="/tmp")
"""
        plan = load_snap_source(source)
        assert len(plan.steps) == 3
        assert isinstance(plan.steps[0], RunStep)
        assert plan.steps[0].env == {"NODE_ENV": "production"}
        assert plan.steps[1].sudo is True
        assert plan.steps[2].cwd == "/tmp"

    def test_env_step(self):
        source = """
source("node22")
env("MY_VAR", "hello")
env("OTHER", "world")
"""
        plan = load_snap_source(source)
        assert len(plan.steps) == 2
        assert isinstance(plan.steps[0], EnvStep)
        assert plan.steps[0].key == "MY_VAR"
        assert plan.steps[0].value == "hello"

    def test_starlark_variables(self):
        source = """
source("node22")
deps = ["git", "curl"]
package("install", deps)
"""
        plan = load_snap_source(source)
        step = plan.steps[0]
        assert isinstance(step, PackageStep)
        assert step.packages == ["git", "curl"]

    def test_starlark_loops(self):
        source = """
source("node22")
for cmd in ["echo a", "echo b", "echo c"]:
    run(cmd)
"""
        plan = load_snap_source(source)
        assert len(plan.steps) == 3
        assert all(isinstance(s, RunStep) for s in plan.steps)

    def test_starlark_functions(self):
        source = """
source("node22")
def install_and_verify(pkg):
    package("install", [pkg])
    run("which " + pkg)

install_and_verify("git")
install_and_verify("curl")
"""
        plan = load_snap_source(source)
        assert len(plan.steps) == 4

    def test_source_snapshot(self):
        source = """
source("snapshot", snapshot_id="snap_abc123")
"""
        plan = load_snap_source(source)
        assert plan.config.source is not None
        assert plan.config.source.type == "snapshot"
        assert plan.config.source.snapshot_id == "snap_abc123"

    def test_source_git(self):
        source = """
source("git", url="https://github.com/user/repo.git", runtime="node22", depth=1)
"""
        plan = load_snap_source(source)
        src = plan.config.source
        assert src is not None
        assert src.type == "git"
        assert src.runtime == "node22"

    def test_network_policy_custom(self):
        source = """
source("node22", network_policy={"allow": ["example.com"], "subnet_deny": ["10.0.0.0/8"]})
"""
        plan = load_snap_source(source)
        src = plan.config.source
        assert src is not None
        assert isinstance(src.network_policy, NetworkPolicyCustomConfig)
        assert src.network_policy.allow == ["example.com"]


class TestLoadSnapFile:
    def test_load_basic(self):
        plan = load_snap_file(FIXTURES / "basic.snap")
        assert plan.config.source is not None
        assert plan.config.source.type == "node22"
        assert plan.config.source.env == {"NODE_ENV": "development"}
        assert plan.config.source.ports == [3000]
        assert len(plan.steps) == 2

    def test_load_advanced(self):
        plan = load_snap_file(FIXTURES / "advanced.snap")
        src = plan.config.source
        assert src is not None
        assert src.type == "node22"
        assert src.vcpus == 2
        assert src.network_policy == "allow-all"
        assert src.env == {"NODE_ENV": "production", "CI": "true"}
        assert src.ports == [3000, 9229]
        assert len(plan.steps) >= 6

    def test_load_minimal(self):
        plan = load_snap_file(FIXTURES / "minimal.snap")
        assert plan.config.source is not None
        assert plan.steps == []

    def test_load_network_policy_custom(self):
        plan = load_snap_file(FIXTURES / "network_policy_custom.snap")
        src = plan.config.source
        assert src is not None
        assert isinstance(src.network_policy, NetworkPolicyCustomConfig)
        assert src.network_policy.allow == ["example.com", "api.github.com"]

    def test_load_download(self):
        plan = load_snap_file(FIXTURES / "download.snap")
        assert len(plan.steps) == 2
        assert isinstance(plan.steps[0], DownloadStep)
        assert plan.steps[0].extract is True

    def test_load_cwd(self):
        plan = load_snap_file(FIXTURES / "cwd.snap")
        assert isinstance(plan.steps[0], CwdStep)
        assert plan.steps[0].path == "/vercel/sandbox/my-app"

    def test_load_mkdir(self):
        plan = load_snap_file(FIXTURES / "mkdir.snap")
        assert isinstance(plan.steps[0], MkdirStep)
        assert plan.steps[0].path == "/vercel/sandbox/assets"

    def test_load_source_snapshot(self):
        plan = load_snap_file(FIXTURES / "source_snapshot.snap")
        assert plan.config.source is not None
        assert plan.config.source.type == "snapshot"

    def test_load_source_git(self):
        plan = load_snap_file(FIXTURES / "source_git.snap")
        src = plan.config.source
        assert src is not None
        assert src.type == "git"
        assert src.runtime == "node22"

    def test_load_full_featured(self):
        plan = load_snap_file(FIXTURES / "full_featured.snap")
        src = plan.config.source
        assert src is not None
        assert src.type == "snapshot"
        assert src.runtime == "node22"
        assert src.vcpus == 2
        assert src.env == {"NODE_ENV": "production", "CI": "true"}
        # env + cwd + package + download + mkdir + file + 3 run + cwd + run
        assert len(plan.steps) >= 9
        # Check that run steps have options
        run_steps = [s for s in plan.steps if isinstance(s, RunStep)]
        sudo_steps = [s for s in run_steps if s.sudo]
        env_steps = [s for s in run_steps if s.env]
        assert len(sudo_steps) >= 1
        assert len(env_steps) >= 1

    def test_load_copy(self):
        plan = load_snap_file(FIXTURES / "copy_test.snap")
        assert plan.snap_dir is not None
        copy_steps = [s for s in plan.steps if isinstance(s, CopyStep)]
        assert len(copy_steps) == 3
        assert copy_steps[0].src == "./assets/hello.txt"
        assert copy_steps[0].dest == "/vercel/sandbox/hello.txt"
        assert copy_steps[1].src == "./assets/config/"
        assert copy_steps[2].mode == 0o755

    def test_load_script(self):
        plan = load_snap_file(FIXTURES / "script_test.snap")
        script_steps = [s for s in plan.steps if isinstance(s, ScriptStep)]
        assert len(script_steps) == 5
        # Inline
        assert script_steps[0].content == "echo hello\necho world"
        assert script_steps[0].sudo is False
        # Inline with sudo
        assert script_steps[1].sudo is True
        # From file
        assert script_steps[2].src == "./assets/scripts/setup.sh"
        # Different shell
        assert script_steps[3].shell == "python3"
        # With options
        assert script_steps[4].cwd == "/tmp"
        assert script_steps[4].env == {"CI": "true"}

    def test_snap_dir_set_on_file_load(self):
        plan = load_snap_file(FIXTURES / "minimal.snap")
        assert plan.snap_dir is not None
        assert plan.snap_dir.endswith("fixtures")

    def test_snap_dir_none_on_source_load(self):
        plan = load_snap_source('source("node22")')
        assert plan.snap_dir is None

    def test_file_not_found(self):
        with pytest.raises(FileNotFoundError):
            load_snap_file("/nonexistent/path.snap")


class TestErrorHandling:
    def test_syntax_error(self):
        with pytest.raises(ParseError) as exc_info:
            load_snap_file(FIXTURES / "invalid_syntax.snap")
        assert exc_info.value.line is not None

    def test_invalid_runtime_error(self):
        with pytest.raises(ParseError, match="invalid source"):
            load_snap_file(FIXTURES / "invalid_runtime.snap")

    def test_undefined_name_error(self):
        with pytest.raises(ParseError, match="unresolved"):
            load_snap_file(FIXTURES / "undefined_name.snap")

    def test_validation_error_has_location(self):
        with pytest.raises(ParseError) as exc_info:
            load_snap_source('source("node99")', filename="test.snap")
        err = exc_info.value
        assert err.filename == "test.snap"
        assert err.line is not None

    def test_error_in_function(self):
        source = """
def bad():
    source("invalid_rt")
bad()
"""
        with pytest.raises(ParseError, match="invalid source"):
            load_snap_source(source)


class TestLoad:
    """Tests for load() statement support."""

    def setup_method(self):
        """Reset the library load cache before each test."""
        _reset_load_cache()

    def test_load_library_functions(self):
        """Loaded functions are callable and append steps correctly."""
        plan = load_snap_file(FIXTURES / "load_test.snap")
        assert plan.config.source is not None
        assert plan.config.source.type == "node22"
        # package("install", STANDARD_PACKAGES) -> PackageStep
        pkg_steps = [s for s in plan.steps if isinstance(s, PackageStep)]
        assert len(pkg_steps) == 1
        assert pkg_steps[0].packages == ["git", "curl", "jq"]
        # install_tool("gh", "...") -> DownloadStep + RunStep
        dl_steps = [s for s in plan.steps if isinstance(s, DownloadStep)]
        assert len(dl_steps) == 1
        assert dl_steps[0].dest == "/usr/local/bin/gh"
        # run("echo done") -> RunStep
        run_steps = [s for s in plan.steps if isinstance(s, RunStep)]
        assert any(s.command == "echo done" for s in run_steps)

    def test_load_library_variables(self):
        """Loaded constants are accessible in main file."""
        plan = load_snap_file(FIXTURES / "load_test.snap")
        pkg_steps = [s for s in plan.steps if isinstance(s, PackageStep)]
        assert pkg_steps[0].packages == ["git", "curl", "jq"]

    def test_load_recursive(self):
        """Library loading another library works."""
        plan = load_snap_file(FIXTURES / "load_recursive.snap")
        pkg_steps = [s for s in plan.steps if isinstance(s, PackageStep)]
        assert len(pkg_steps) == 1
        # EXTENDED_PACKAGES = STANDARD_PACKAGES + ["vim", "tree"]
        assert pkg_steps[0].packages == ["git", "curl", "jq", "vim", "tree"]

    def test_load_cycle(self):
        """Circular load detected and reported."""
        with pytest.raises(ParseError, match="circular load detected"):
            load_snap_file(FIXTURES / "load_cycle.snap")

    def test_load_bad_toplevel(self):
        """Top-level DSL call in library errors with clear message."""
        with pytest.raises(ParseError, match="top-level DSL calls"):
            load_snap_file(FIXTURES / "load_bad.snap")

    def test_load_nonexistent_file(self):
        """Loading a nonexistent library file errors."""
        with pytest.raises(ParseError, match="loaded file not found"):
            load_snap_source(
                'load("./nonexistent.snap", "foo")\nsource("node22")',
                filename="test.snap",
                snap_dir=str(FIXTURES),
            )

    def test_load_requires_snap_dir(self):
        """load() without snap_dir (inline source) errors gracefully."""
        with pytest.raises(ParseError, match="requires a file-based"):
            load_snap_source(
                'load("./lib/utils.snap", "STANDARD_PACKAGES")\nsource("node22")',
            )

    def test_print_to_stderr(self, capsys):
        """Starlark print() writes to stderr."""
        load_snap_source('source("node22")\nprint("hello from starlark")')
        captured = capsys.readouterr()
        assert "hello from starlark" in captured.err

    def test_load_dry_run(self):
        """Dry-run with loaded libraries shows correct plan."""
        plan = load_snap_file(FIXTURES / "load_test.snap")
        # Should have: PackageStep + DownloadStep + RunStep(chmod) + RunStep(echo done)
        assert len(plan.steps) >= 4
