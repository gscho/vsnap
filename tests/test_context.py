"""Tests for SnapContext DSL function validation."""

import pytest

from vsnap.context import SnapContext
from vsnap.errors import ValidationError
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
    SourceConfig,
)


class TestSource:
    def test_bare_runtime(self):
        for rt in ["node22", "node24", "python3.13"]:
            ctx = SnapContext()
            ctx.source(rt)
            src = ctx.build_plan().config.source
            assert src is not None
            assert src.type == rt

    def test_with_env(self):
        ctx = SnapContext()
        ctx.source("node22", env={"NODE_ENV": "dev", "CI": "true"})
        src = ctx.build_plan().config.source
        assert src is not None
        assert src.env == {"NODE_ENV": "dev", "CI": "true"}

    def test_with_ports(self):
        ctx = SnapContext()
        ctx.source("node22", ports=[3000, 9229])
        src = ctx.build_plan().config.source
        assert src is not None
        assert src.ports == [3000, 9229]

    def test_with_network_policy_string(self):
        ctx = SnapContext()
        ctx.source("node22", network_policy="allow-all")
        src = ctx.build_plan().config.source
        assert src is not None
        assert src.network_policy == "allow-all"

    def test_with_network_policy_dict(self):
        ctx = SnapContext()
        ctx.source(
            "node22",
            network_policy={
                "allow": ["example.com"],
                "subnet_deny": ["10.0.0.0/8"],
            },
        )
        src = ctx.build_plan().config.source
        assert src is not None
        assert isinstance(src.network_policy, NetworkPolicyCustomConfig)
        assert src.network_policy.allow == ["example.com"]

    def test_with_all_options(self):
        ctx = SnapContext()
        ctx.source(
            "node22",
            timeout=600000,
            vcpus=4,
            env={"K": "V"},
            ports=[3000],
            network_policy="deny-all",
        )
        src = ctx.build_plan().config.source
        assert src is not None
        assert src.timeout == 600000
        assert src.vcpus == 4
        assert src.env == {"K": "V"}
        assert src.ports == [3000]
        assert src.network_policy == "deny-all"

    def test_invalid_runtime(self):
        ctx = SnapContext()
        with pytest.raises(ValidationError, match="invalid source"):
            ctx.source("node99")

    def test_snapshot(self):
        ctx = SnapContext()
        ctx.source("snapshot", snapshot_id="snap_abc123")
        src = ctx.build_plan().config.source
        assert src is not None
        assert src.type == "snapshot"
        assert src.snapshot_id == "snap_abc123"

    def test_snapshot_missing_id(self):
        ctx = SnapContext()
        with pytest.raises(ValidationError, match="requires snapshot_id"):
            ctx.source("snapshot")

    def test_git(self):
        ctx = SnapContext()
        ctx.source(
            "git", url="https://github.com/user/repo.git", runtime="node22", depth=1
        )
        src = ctx.build_plan().config.source
        assert src is not None
        assert src.type == "git"
        assert src.url == "https://github.com/user/repo.git"
        assert src.runtime == "node22"

    def test_git_missing_url(self):
        ctx = SnapContext()
        with pytest.raises(ValidationError, match="requires url"):
            ctx.source("git")

    def test_tarball(self):
        ctx = SnapContext()
        ctx.source("tarball", url="https://example.com/repo.tar.gz")
        src = ctx.build_plan().config.source
        assert src is not None
        assert src.type == "tarball"

    def test_tarball_missing_url(self):
        ctx = SnapContext()
        with pytest.raises(ValidationError, match="requires url"):
            ctx.source("tarball")

    def test_source_only_set_once(self):
        ctx = SnapContext()
        ctx.source("node22")
        with pytest.raises(ValidationError, match="can only be called once"):
            ctx.source("node22")

    def test_invalid_env_type(self):
        ctx = SnapContext()
        with pytest.raises(ValidationError, match="env must be a dict"):
            ctx.source("node22", env="bad")  # type: ignore

    def test_invalid_ports_type(self):
        ctx = SnapContext()
        with pytest.raises(ValidationError, match="ports must be a list"):
            ctx.source("node22", ports=3000)  # type: ignore

    def test_invalid_port_range(self):
        ctx = SnapContext()
        with pytest.raises(ValidationError, match="between 1 and 65535"):
            ctx.source("node22", ports=[0])

    def test_invalid_network_policy(self):
        ctx = SnapContext()
        with pytest.raises(ValidationError, match="invalid network_policy"):
            ctx.source("node22", network_policy="bogus")


class TestEnv:
    def test_env_step(self):
        ctx = SnapContext()
        ctx.env("MY_VAR", "hello")
        steps = ctx.build_plan().steps
        assert len(steps) == 1
        assert isinstance(steps[0], EnvStep)
        assert steps[0].key == "MY_VAR"
        assert steps[0].value == "hello"

    def test_env_key_must_be_string(self):
        ctx = SnapContext()
        with pytest.raises(ValidationError, match="key must be a string"):
            ctx.env(123, "value")  # type: ignore

    def test_env_empty_key(self):
        ctx = SnapContext()
        with pytest.raises(ValidationError, match="cannot be empty"):
            ctx.env("", "value")


class TestRun:
    def test_basic_run(self):
        ctx = SnapContext()
        ctx.run("npm install")
        step = ctx.build_plan().steps[0]
        assert isinstance(step, RunStep)
        assert step.command == "npm install"
        assert step.sudo is False
        assert step.cwd is None
        assert step.env is None

    def test_run_with_sudo(self):
        ctx = SnapContext()
        ctx.run("systemctl start nginx", sudo=True)
        step = ctx.build_plan().steps[0]
        assert isinstance(step, RunStep)
        assert step.sudo is True

    def test_run_with_cwd(self):
        ctx = SnapContext()
        ctx.run("ls", cwd="/tmp")
        step = ctx.build_plan().steps[0]
        assert isinstance(step, RunStep)
        assert step.cwd == "/tmp"

    def test_run_with_env(self):
        ctx = SnapContext()
        ctx.run("npm run build", env={"NODE_ENV": "production"})
        step = ctx.build_plan().steps[0]
        assert isinstance(step, RunStep)
        assert step.env == {"NODE_ENV": "production"}

    def test_run_with_all_options(self):
        ctx = SnapContext()
        ctx.run("make install", sudo=True, cwd="/opt/build", env={"CC": "gcc"})
        step = ctx.build_plan().steps[0]
        assert isinstance(step, RunStep)
        assert step.sudo is True
        assert step.cwd == "/opt/build"
        assert step.env == {"CC": "gcc"}

    def test_empty_command(self):
        ctx = SnapContext()
        with pytest.raises(ValidationError, match="cannot be empty"):
            ctx.run("")

    def test_invalid_env_type(self):
        ctx = SnapContext()
        with pytest.raises(ValidationError, match="env must be a dict"):
            ctx.run("echo", env="bad")  # type: ignore


class TestPackage:
    def test_install(self):
        ctx = SnapContext()
        ctx.package("install", ["git", "curl"])
        step = ctx.build_plan().steps[0]
        assert isinstance(step, PackageStep)
        assert step.action == "install"
        assert step.packages == ["git", "curl"]

    def test_invalid_action(self):
        ctx = SnapContext()
        with pytest.raises(ValidationError, match="invalid package action"):
            ctx.package("purge", ["git"])

    def test_empty_names(self):
        ctx = SnapContext()
        with pytest.raises(ValidationError, match="cannot be empty"):
            ctx.package("install", [])


class TestDownload:
    def test_basic_download(self):
        ctx = SnapContext()
        ctx.download("https://example.com/file", dest="/tmp/file")
        step = ctx.build_plan().steps[0]
        assert isinstance(step, DownloadStep)
        assert step.url == "https://example.com/file"
        assert step.dest == "/tmp/file"

    def test_download_with_options(self):
        ctx = SnapContext()
        ctx.download(
            "https://example.com/a.tar.gz",
            dest="/opt",
            extract=True,
            checksum="sha256:abc",
        )
        step = ctx.build_plan().steps[0]
        assert isinstance(step, DownloadStep)
        assert step.extract is True
        assert step.checksum == "sha256:abc"

    def test_download_requires_dest(self):
        ctx = SnapContext()
        with pytest.raises(ValidationError, match="dest.*required"):
            ctx.download("https://example.com/file")


class TestFile:
    def test_basic_file(self):
        ctx = SnapContext()
        ctx.file("/etc/config.json", content='{"key": "value"}')
        step = ctx.build_plan().steps[0]
        assert isinstance(step, FileStep)
        assert step.path == "/etc/config.json"
        assert step.mode == 0o644

    def test_file_with_mode(self):
        ctx = SnapContext()
        ctx.file("/usr/local/bin/script.sh", content="#!/bin/bash", mode=0o755)
        step = ctx.build_plan().steps[0]
        assert isinstance(step, FileStep)
        assert step.mode == 0o755


class TestMkdir:
    def test_valid_mkdir(self):
        ctx = SnapContext()
        ctx.mkdir("/vercel/sandbox/assets")
        step = ctx.build_plan().steps[0]
        assert isinstance(step, MkdirStep)
        assert step.path == "/vercel/sandbox/assets"

    def test_mkdir_empty_path(self):
        ctx = SnapContext()
        with pytest.raises(ValidationError, match="cannot be empty"):
            ctx.mkdir("")


class TestCwd:
    def test_valid_cwd(self):
        ctx = SnapContext()
        ctx.cwd("/vercel/sandbox/my-app")
        step = ctx.build_plan().steps[0]
        assert isinstance(step, CwdStep)
        assert step.path == "/vercel/sandbox/my-app"

    def test_cwd_empty_path(self):
        ctx = SnapContext()
        with pytest.raises(ValidationError, match="cannot be empty"):
            ctx.cwd("")


class TestStepOrdering:
    def test_steps_in_source_order(self):
        ctx = SnapContext()
        ctx.env("K", "V")
        ctx.package("install", ["git"])
        ctx.run("echo hello")
        ctx.cwd("/app")
        ctx.run("npm install", sudo=True, env={"CI": "1"})

        steps = ctx.build_plan().steps
        assert len(steps) == 5
        assert isinstance(steps[0], EnvStep)
        assert isinstance(steps[1], PackageStep)
        assert isinstance(steps[2], RunStep)
        assert isinstance(steps[3], CwdStep)
        assert isinstance(steps[4], RunStep)
        assert steps[4].sudo is True


class TestCopy:
    def test_basic_copy(self):
        ctx = SnapContext()
        ctx.copy("./assets/hello.txt", dest="/vercel/sandbox/hello.txt")
        step = ctx.build_plan().steps[0]
        assert isinstance(step, CopyStep)
        assert step.src == "./assets/hello.txt"
        assert step.dest == "/vercel/sandbox/hello.txt"
        assert step.mode is None

    def test_copy_with_mode(self):
        ctx = SnapContext()
        ctx.copy("./scripts/setup.sh", dest="/usr/local/bin/setup.sh", mode=0o755)
        step = ctx.build_plan().steps[0]
        assert isinstance(step, CopyStep)
        assert step.mode == 0o755

    def test_copy_requires_dest(self):
        ctx = SnapContext()
        with pytest.raises(ValidationError, match="dest.*required"):
            ctx.copy("./file.txt")

    def test_copy_empty_src(self):
        ctx = SnapContext()
        with pytest.raises(ValidationError, match="cannot be empty"):
            ctx.copy("", dest="/tmp/file")

    def test_snap_dir_set(self):
        ctx = SnapContext(snap_dir="/some/dir")
        assert ctx.build_plan().snap_dir == "/some/dir"


class TestScript:
    def test_inline_content(self):
        ctx = SnapContext()
        ctx.script("echo hello\necho world")
        step = ctx.build_plan().steps[0]
        assert isinstance(step, ScriptStep)
        assert step.content == "echo hello\necho world"
        assert step.src is None
        assert step.sudo is False
        assert step.shell == "bash"

    def test_from_file(self):
        ctx = SnapContext()
        ctx.script(src="./scripts/setup.sh")
        step = ctx.build_plan().steps[0]
        assert isinstance(step, ScriptStep)
        assert step.content is None
        assert step.src == "./scripts/setup.sh"

    def test_with_sudo(self):
        ctx = SnapContext()
        ctx.script("echo privileged", sudo=True)
        step = ctx.build_plan().steps[0]
        assert step.sudo is True

    def test_with_shell(self):
        ctx = SnapContext()
        ctx.script("print('hello')", shell="python3")
        step = ctx.build_plan().steps[0]
        assert step.shell == "python3"

    def test_with_cwd_and_env(self):
        ctx = SnapContext()
        ctx.script("npm run build", cwd="/app", env={"CI": "true"})
        step = ctx.build_plan().steps[0]
        assert step.cwd == "/app"
        assert step.env == {"CI": "true"}

    def test_cannot_have_both_content_and_src(self):
        ctx = SnapContext()
        with pytest.raises(ValidationError, match="cannot have both"):
            ctx.script("echo hello", src="./script.sh")

    def test_requires_content_or_src(self):
        ctx = SnapContext()
        with pytest.raises(ValidationError, match="requires either"):
            ctx.script()
