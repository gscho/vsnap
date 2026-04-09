"""Tests for .snap file loading (end-to-end parser + builder pipeline)."""

from pathlib import Path

import pytest

from vsnap.errors import ParseError
from vsnap.loader import load_snap_file, load_snap_source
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
        plan = load_snap_source("runtime node22")
        assert plan.config.source is not None
        assert plan.config.source.type == "node22"
        assert plan.steps == []

    def test_source_with_all_options(self):
        source = """
runtime node22 {
    env NODE_ENV=dev
    expose 3000 9229
    network allow-all
    timeout 600000
    vcpus 2
}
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
runtime node22
run "npm run build" {
    env NODE_ENV=production
}
run "systemctl start nginx" {
    sudo
}
run "ls" {
    cwd /tmp
}
"""
        plan = load_snap_source(source)
        assert len(plan.steps) == 3
        assert isinstance(plan.steps[0], RunStep)
        assert plan.steps[0].env == {"NODE_ENV": "production"}
        assert plan.steps[1].sudo is True
        assert plan.steps[2].cwd == "/tmp"

    def test_env_step(self):
        source = """
runtime node22
env MY_VAR=hello
env OTHER=world
"""
        plan = load_snap_source(source)
        assert len(plan.steps) == 2
        assert isinstance(plan.steps[0], EnvStep)
        assert plan.steps[0].key == "MY_VAR"
        assert plan.steps[0].value == "hello"

    def test_source_snapshot(self):
        plan = load_snap_source("snapshot snap_abc123")
        assert plan.config.source is not None
        assert plan.config.source.type == "snapshot"
        assert plan.config.source.snapshot_id == "snap_abc123"

    def test_source_git(self):
        source = """
git https://github.com/user/repo.git {
    runtime node22
    depth 1
}
"""
        plan = load_snap_source(source)
        src = plan.config.source
        assert src is not None
        assert src.type == "git"
        assert src.runtime == "node22"

    def test_network_policy_custom(self):
        source = """
runtime node22 {
    network {
        allow example.com
        subnet_deny 10.0.0.0/8
    }
}
"""
        plan = load_snap_source(source)
        src = plan.config.source
        assert src is not None
        assert isinstance(src.network_policy, NetworkPolicyCustomConfig)
        assert src.network_policy.allow == ["example.com"]

    def test_download_with_headers(self):
        source = """
runtime node22
download https://example.com/asset.tar.gz {
    dest /usr/local/bin
    extract
    headers {
        Authorization "Bearer ${API_TOKEN}"
        X-Custom static-value
    }
}
"""
        plan = load_snap_source(source)
        assert len(plan.steps) == 1
        step = plan.steps[0]
        assert isinstance(step, DownloadStep)
        assert step.headers == {
            "Authorization": "Bearer ${API_TOKEN}",
            "X-Custom": "static-value",
        }
        assert step.extract is True

    def test_run_content_block_rejected(self):
        source = """
runtime node22
run {
    npm install
    npm run build
    npm prune --production
}
"""
        with pytest.raises(ParseError, match="multi-line run blocks are not supported"):
            load_snap_source(source)

    def test_file_with_heredoc(self):
        source = """runtime node22
file /etc/config.json <<EOF
{"key": "value"}
EOF
"""
        plan = load_snap_source(source)
        assert len(plan.steps) == 1
        assert isinstance(plan.steps[0], FileStep)
        assert plan.steps[0].content == '{"key": "value"}'

    def test_script_with_heredoc(self):
        source = """runtime node22
script <<EOF
set -e
echo hello
EOF
"""
        plan = load_snap_source(source)
        assert len(plan.steps) == 1
        assert isinstance(plan.steps[0], ScriptStep)
        assert plan.steps[0].content == "set -e\necho hello"

    def test_script_heredoc_with_options(self):
        source = """runtime node22
script <<EOF
import sys
print(sys.version)
EOF {
    shell python3
    sudo
}
"""
        plan = load_snap_source(source)
        assert len(plan.steps) == 1
        step = plan.steps[0]
        assert isinstance(step, ScriptStep)
        assert step.content == "import sys\nprint(sys.version)"
        assert step.shell == "python3"
        assert step.sudo is True

    def test_file_heredoc_with_mode(self):
        source = """runtime node22
file /opt/script.sh <<EOF
#!/bin/bash
echo hello
EOF {
    mode 0755
}
"""
        plan = load_snap_source(source)
        assert len(plan.steps) == 1
        step = plan.steps[0]
        assert isinstance(step, FileStep)
        assert step.content == "#!/bin/bash\necho hello"
        assert step.mode == 0o755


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
        # env + workdir + install + download + mkdir + file + 3 run + workdir + run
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
        plan = load_snap_source("runtime node22")
        assert plan.snap_dir is None

    def test_file_not_found(self):
        with pytest.raises(FileNotFoundError):
            load_snap_file("/nonexistent/path.snap")


class TestErrorHandling:
    def test_syntax_error(self):
        with pytest.raises(ParseError) as exc_info:
            load_snap_file(FIXTURES / "invalid_syntax.snap")
        # Should have line info
        assert exc_info.value.line is not None or "unclosed" in str(exc_info.value)

    def test_invalid_runtime_error(self):
        with pytest.raises(ParseError, match="invalid runtime"):
            load_snap_file(FIXTURES / "invalid_runtime.snap")

    def test_validation_error_has_location(self):
        with pytest.raises(ParseError) as exc_info:
            load_snap_source("runtime node99", filename="test.snap")
        err = exc_info.value
        assert err.filename == "test.snap"
        assert err.line is not None

    def test_unknown_directive(self):
        with pytest.raises(ParseError, match="unknown directive"):
            load_snap_source('bogus_function "hello"')
