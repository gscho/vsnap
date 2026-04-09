"""Tests for the builder (directive validation and BuildPlan construction)."""

import pytest

from vsnap.builder import build
from vsnap.errors import ParseError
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
from vsnap.parser import Directive


def _d(
    name: str,
    args: list[str] | None = None,
    block=None,
    body=None,
    heredoc=None,
    line=1,
):
    """Helper to create a Directive."""
    return Directive(
        name=name,
        args=args or [],
        block=block,
        body=body,
        heredoc=heredoc,
        line=line,
        filename="test.snap",
    )


class TestSourceDirectives:
    def test_bare_runtime(self):
        for rt in ["node22", "node24", "python3.13"]:
            plan = build([_d("runtime", [rt])])
            assert plan.config.source is not None
            assert plan.config.source.type == rt

    def test_invalid_runtime(self):
        with pytest.raises(ParseError, match="invalid runtime"):
            build([_d("runtime", ["node99"])])

    def test_runtime_requires_arg(self):
        with pytest.raises(ParseError, match="requires exactly one argument"):
            build([_d("runtime", [])])

    def test_runtime_with_block(self):
        plan = build(
            [
                _d(
                    "runtime",
                    ["node22"],
                    block=[
                        _d("vcpus", ["2"]),
                        _d("timeout", ["600000"]),
                        _d("env", ["NODE_ENV=dev"]),
                        _d("env", ["CI=true"]),
                        _d("expose", ["3000", "9229"]),
                        _d("network", ["allow-all"]),
                    ],
                )
            ]
        )
        src = plan.config.source
        assert src.vcpus == 2
        assert src.timeout == 600000
        assert src.env == {"NODE_ENV": "dev", "CI": "true"}
        assert src.ports == [3000, 9229]
        assert src.network_policy == "allow-all"

    def test_duplicate_source_error(self):
        with pytest.raises(ParseError, match="source already defined"):
            build([_d("runtime", ["node22"]), _d("runtime", ["node24"])])

    def test_snapshot(self):
        plan = build([_d("snapshot", ["snap_abc123"])])
        src = plan.config.source
        assert src.type == "snapshot"
        assert src.snapshot_id == "snap_abc123"

    def test_snapshot_with_runtime(self):
        plan = build(
            [
                _d(
                    "snapshot",
                    ["snap_abc123"],
                    block=[
                        _d("runtime", ["node22"]),
                        _d("vcpus", ["2"]),
                    ],
                )
            ]
        )
        src = plan.config.source
        assert src.type == "snapshot"
        assert src.runtime == "node22"
        assert src.vcpus == 2

    def test_snapshot_requires_id(self):
        with pytest.raises(ParseError, match="requires a snapshot ID"):
            build([_d("snapshot", [])])

    def test_git(self):
        plan = build(
            [
                _d(
                    "git",
                    ["https://github.com/user/repo.git"],
                    block=[
                        _d("runtime", ["node22"]),
                        _d("depth", ["1"]),
                        _d("revision", ["main"]),
                    ],
                )
            ]
        )
        src = plan.config.source
        assert src.type == "git"
        assert src.url == "https://github.com/user/repo.git"
        assert src.runtime == "node22"
        assert src.depth == 1
        assert src.revision == "main"

    def test_git_requires_url(self):
        with pytest.raises(ParseError, match="requires a URL"):
            build([_d("git", [])])

    def test_tarball(self):
        plan = build(
            [
                _d(
                    "tarball",
                    ["https://example.com/repo.tar.gz"],
                    block=[
                        _d("runtime", ["node22"]),
                    ],
                )
            ]
        )
        src = plan.config.source
        assert src.type == "tarball"
        assert src.url == "https://example.com/repo.tar.gz"

    def test_tarball_requires_url(self):
        with pytest.raises(ParseError, match="requires a URL"):
            build([_d("tarball", [])])

    def test_invalid_runtime_in_snapshot_block(self):
        with pytest.raises(ParseError, match="invalid runtime"):
            build(
                [
                    _d(
                        "snapshot",
                        ["snap_abc"],
                        block=[
                            _d("runtime", ["node99"]),
                        ],
                    )
                ]
            )


class TestNetworkPolicy:
    def test_string_policy(self):
        plan = build(
            [
                _d(
                    "runtime",
                    ["node22"],
                    block=[
                        _d("network", ["allow-all"]),
                    ],
                )
            ]
        )
        assert plan.config.source.network_policy == "allow-all"

    def test_deny_all(self):
        plan = build(
            [
                _d(
                    "runtime",
                    ["node22"],
                    block=[
                        _d("network", ["deny-all"]),
                    ],
                )
            ]
        )
        assert plan.config.source.network_policy == "deny-all"

    def test_invalid_string_policy(self):
        with pytest.raises(ParseError, match="invalid network policy"):
            build(
                [
                    _d(
                        "runtime",
                        ["node22"],
                        block=[
                            _d("network", ["bogus"]),
                        ],
                    )
                ]
            )

    def test_custom_policy_block(self):
        plan = build(
            [
                _d(
                    "runtime",
                    ["node22"],
                    block=[
                        _d(
                            "network",
                            [],
                            block=[
                                _d("allow", ["example.com", "api.github.com"]),
                                _d("subnet_allow", ["10.0.0.0/8"]),
                                _d("subnet_deny", ["192.168.0.0/16"]),
                            ],
                        ),
                    ],
                )
            ]
        )
        src = plan.config.source
        assert isinstance(src.network_policy, NetworkPolicyCustomConfig)
        assert src.network_policy.allow == ["example.com", "api.github.com"]
        assert src.network_policy.subnet_allow == ["10.0.0.0/8"]
        assert src.network_policy.subnet_deny == ["192.168.0.0/16"]


class TestPortValidation:
    def test_valid_ports(self):
        plan = build(
            [
                _d(
                    "runtime",
                    ["node22"],
                    block=[
                        _d("expose", ["3000", "9229"]),
                    ],
                )
            ]
        )
        assert plan.config.source.ports == [3000, 9229]

    def test_invalid_port_not_integer(self):
        with pytest.raises(ParseError, match="must be an integer"):
            build(
                [
                    _d(
                        "runtime",
                        ["node22"],
                        block=[
                            _d("expose", ["abc"]),
                        ],
                    )
                ]
            )

    def test_invalid_port_range(self):
        with pytest.raises(ParseError, match="between 1 and 65535"):
            build(
                [
                    _d(
                        "runtime",
                        ["node22"],
                        block=[
                            _d("expose", ["0"]),
                        ],
                    )
                ]
            )

    def test_expose_requires_args(self):
        with pytest.raises(ParseError, match="requires at least one port"):
            build(
                [
                    _d(
                        "runtime",
                        ["node22"],
                        block=[
                            _d("expose", []),
                        ],
                    )
                ]
            )


class TestVcpusTimeoutValidation:
    def test_vcpus_must_be_positive(self):
        with pytest.raises(ParseError, match="must be positive"):
            build(
                [
                    _d(
                        "runtime",
                        ["node22"],
                        block=[
                            _d("vcpus", ["0"]),
                        ],
                    )
                ]
            )

    def test_vcpus_must_be_integer(self):
        with pytest.raises(ParseError, match="must be an integer"):
            build(
                [
                    _d(
                        "runtime",
                        ["node22"],
                        block=[
                            _d("vcpus", ["abc"]),
                        ],
                    )
                ]
            )

    def test_timeout_must_be_positive(self):
        with pytest.raises(ParseError, match="must be positive"):
            build(
                [
                    _d(
                        "runtime",
                        ["node22"],
                        block=[
                            _d("timeout", ["0"]),
                        ],
                    )
                ]
            )


class TestEnvStep:
    def test_env_step(self):
        plan = build(
            [
                _d("runtime", ["node22"]),
                _d("env", ["MY_VAR=hello"]),
            ]
        )
        assert len(plan.steps) == 1
        assert isinstance(plan.steps[0], EnvStep)
        assert plan.steps[0].key == "MY_VAR"
        assert plan.steps[0].value == "hello"

    def test_env_requires_key_value_format(self):
        with pytest.raises(ParseError, match="requires KEY=VALUE format"):
            build([_d("runtime", ["node22"]), _d("env", ["KEY"])])

    def test_env_requires_single_arg(self):
        with pytest.raises(ParseError, match="requires KEY=VALUE format"):
            build([_d("runtime", ["node22"]), _d("env", ["KEY", "VALUE"])])

    def test_env_empty_key(self):
        with pytest.raises(ParseError, match="cannot be empty"):
            build([_d("runtime", ["node22"]), _d("env", ["=value"])])


class TestPackageSteps:
    def test_install(self):
        plan = build(
            [
                _d("runtime", ["node22"]),
                _d("install", ["git", "curl"]),
            ]
        )
        step = plan.steps[0]
        assert isinstance(step, PackageStep)
        assert step.action == "install"
        assert step.packages == ["git", "curl"]

    def test_remove(self):
        plan = build(
            [
                _d("runtime", ["node22"]),
                _d("remove", ["old-pkg"]),
            ]
        )
        step = plan.steps[0]
        assert isinstance(step, PackageStep)
        assert step.action == "remove"

    def test_update(self):
        plan = build(
            [
                _d("runtime", ["node22"]),
                _d("update", ["git"]),
            ]
        )
        step = plan.steps[0]
        assert isinstance(step, PackageStep)
        assert step.action == "update"

    def test_install_requires_packages(self):
        with pytest.raises(ParseError, match="requires at least one package"):
            build([_d("runtime", ["node22"]), _d("install", [])])


class TestRunSteps:
    def test_simple_run(self):
        plan = build(
            [
                _d("runtime", ["node22"]),
                _d("run", ["npm install"]),
            ]
        )
        step = plan.steps[0]
        assert isinstance(step, RunStep)
        assert step.command == "npm install"
        assert step.sudo is False
        assert step.cwd is None
        assert step.env is None

    def test_run_with_options(self):
        plan = build(
            [
                _d("runtime", ["node22"]),
                _d(
                    "run",
                    ["systemctl start nginx"],
                    block=[
                        _d("sudo", []),
                        _d("cwd", ["/opt"]),
                        _d("env", ["CI=true"]),
                    ],
                ),
            ]
        )
        step = plan.steps[0]
        assert isinstance(step, RunStep)
        assert step.sudo is True
        assert step.cwd == "/opt"
        assert step.env == {"CI": "true"}

    def test_run_content_block_rejected(self):
        with pytest.raises(ParseError, match="multi-line run blocks are not supported"):
            build(
                [
                    _d("runtime", ["node22"]),
                    _d(
                        "run",
                        [],
                        body=[
                            "npm install",
                            "npm run build",
                            "npm prune --production",
                        ],
                    ),
                ]
            )

    def test_run_empty_command(self):
        with pytest.raises(ParseError, match="cannot be empty"):
            build([_d("runtime", ["node22"]), _d("run", [""])])

    def test_run_no_args_no_body(self):
        with pytest.raises(ParseError, match="requires a command"):
            build([_d("runtime", ["node22"]), _d("run", [])])


class TestWorkdirStep:
    def test_workdir(self):
        plan = build(
            [
                _d("runtime", ["node22"]),
                _d("workdir", ["/vercel/sandbox/my-app"]),
            ]
        )
        step = plan.steps[0]
        assert isinstance(step, CwdStep)
        assert step.path == "/vercel/sandbox/my-app"

    def test_workdir_requires_path(self):
        with pytest.raises(ParseError, match="requires exactly one argument"):
            build([_d("runtime", ["node22"]), _d("workdir", [])])


class TestMkdirStep:
    def test_mkdir(self):
        plan = build(
            [
                _d("runtime", ["node22"]),
                _d("mkdir", ["/vercel/sandbox/assets"]),
            ]
        )
        step = plan.steps[0]
        assert isinstance(step, MkdirStep)
        assert step.path == "/vercel/sandbox/assets"

    def test_mkdir_requires_path(self):
        with pytest.raises(ParseError, match="requires exactly one argument"):
            build([_d("runtime", ["node22"]), _d("mkdir", [])])


class TestScriptStep:
    def test_inline_content(self):
        plan = build(
            [
                _d("runtime", ["node22"]),
                _d("script", ["echo hello\necho world"]),
            ]
        )
        step = plan.steps[0]
        assert isinstance(step, ScriptStep)
        assert step.content == "echo hello\necho world"
        assert step.src is None

    def test_from_file(self):
        plan = build(
            [
                _d("runtime", ["node22"]),
                _d("script", ["./scripts/setup.sh"]),
            ]
        )
        step = plan.steps[0]
        assert step.src == "./scripts/setup.sh"
        assert step.content is None

    def test_heredoc_content(self):
        plan = build(
            [
                _d("runtime", ["node22"]),
                _d("script", [], heredoc="set -e\necho hello"),
            ]
        )
        step = plan.steps[0]
        assert step.content == "set -e\necho hello"

    def test_with_options(self):
        plan = build(
            [
                _d("runtime", ["node22"]),
                _d(
                    "script",
                    ["echo build"],
                    block=[
                        _d("sudo", []),
                        _d("shell", ["python3"]),
                        _d("cwd", ["/tmp"]),
                        _d("env", ["CI=true"]),
                    ],
                ),
            ]
        )
        step = plan.steps[0]
        assert step.sudo is True
        assert step.shell == "python3"
        assert step.cwd == "/tmp"
        assert step.env == {"CI": "true"}

    def test_heredoc_with_options(self):
        plan = build(
            [
                _d("runtime", ["node22"]),
                _d(
                    "script",
                    [],
                    heredoc="import sys\nprint(sys.version)",
                    block=[
                        _d("shell", ["python3"]),
                        _d("sudo", []),
                        _d("cwd", ["/opt"]),
                        _d("env", ["CI=true"]),
                    ],
                ),
            ]
        )
        step = plan.steps[0]
        assert isinstance(step, ScriptStep)
        assert step.content == "import sys\nprint(sys.version)"
        assert step.shell == "python3"
        assert step.sudo is True
        assert step.cwd == "/opt"
        assert step.env == {"CI": "true"}

    def test_script_requires_content(self):
        with pytest.raises(ParseError, match="requires content"):
            build([_d("runtime", ["node22"]), _d("script", [])])


class TestCopyStep:
    def test_basic_copy(self):
        plan = build(
            [
                _d("runtime", ["node22"]),
                _d("copy", ["./assets/hello.txt", "/vercel/sandbox/hello.txt"]),
            ]
        )
        step = plan.steps[0]
        assert isinstance(step, CopyStep)
        assert step.src == "./assets/hello.txt"
        assert step.dest == "/vercel/sandbox/hello.txt"
        assert step.mode is None

    def test_copy_with_mode(self):
        plan = build(
            [
                _d("runtime", ["node22"]),
                _d(
                    "copy",
                    ["./setup.sh", "/opt/setup.sh"],
                    block=[
                        _d("mode", ["0755"]),
                    ],
                ),
            ]
        )
        step = plan.steps[0]
        assert step.mode == 0o755

    def test_copy_requires_two_args(self):
        with pytest.raises(ParseError, match="requires two arguments"):
            build([_d("runtime", ["node22"]), _d("copy", ["./file.txt"])])


class TestFileStep:
    def test_inline_content(self):
        plan = build(
            [
                _d("runtime", ["node22"]),
                _d("file", ["/etc/config.json", '{"key": "value"}']),
            ]
        )
        step = plan.steps[0]
        assert isinstance(step, FileStep)
        assert step.path == "/etc/config.json"
        assert step.content == '{"key": "value"}'
        assert step.mode == 0o644

    def test_heredoc_content(self):
        plan = build(
            [
                _d("runtime", ["node22"]),
                _d("file", ["/etc/config.json"], heredoc='{"key": "value"}'),
            ]
        )
        step = plan.steps[0]
        assert step.content == '{"key": "value"}'

    def test_file_with_mode(self):
        plan = build(
            [
                _d("runtime", ["node22"]),
                _d(
                    "file",
                    ["/opt/script.sh", "#!/bin/bash"],
                    block=[
                        _d("mode", ["0755"]),
                    ],
                ),
            ]
        )
        step = plan.steps[0]
        assert step.mode == 0o755

    def test_heredoc_with_mode(self):
        plan = build(
            [
                _d("runtime", ["node22"]),
                _d(
                    "file",
                    ["/opt/script.sh"],
                    heredoc="#!/bin/bash\necho hi",
                    block=[
                        _d("mode", ["0755"]),
                    ],
                ),
            ]
        )
        step = plan.steps[0]
        assert isinstance(step, FileStep)
        assert step.content == "#!/bin/bash\necho hi"
        assert step.mode == 0o755

    def test_file_requires_path(self):
        with pytest.raises(ParseError, match="requires at least a path"):
            build([_d("runtime", ["node22"]), _d("file", [])])


class TestDownloadStep:
    def test_basic_download(self):
        plan = build(
            [
                _d("runtime", ["node22"]),
                _d(
                    "download",
                    ["https://example.com/file"],
                    block=[
                        _d("dest", ["/tmp/file"]),
                    ],
                ),
            ]
        )
        step = plan.steps[0]
        assert isinstance(step, DownloadStep)
        assert step.url == "https://example.com/file"
        assert step.dest == "/tmp/file"
        assert step.extract is False
        assert step.checksum is None

    def test_download_with_options(self):
        plan = build(
            [
                _d("runtime", ["node22"]),
                _d(
                    "download",
                    ["https://example.com/a.tar.gz"],
                    block=[
                        _d("dest", ["/opt"]),
                        _d("extract", []),
                        _d("checksum", ["sha256:abc123"]),
                    ],
                ),
            ]
        )
        step = plan.steps[0]
        assert step.extract is True
        assert step.checksum == "sha256:abc123"

    def test_download_requires_dest(self):
        with pytest.raises(ParseError, match="requires a 'dest'"):
            build(
                [
                    _d("runtime", ["node22"]),
                    _d("download", ["https://example.com/file"]),
                ]
            )

    def test_download_invalid_checksum_format(self):
        with pytest.raises(ParseError, match="algorithm:hash"):
            build(
                [
                    _d("runtime", ["node22"]),
                    _d(
                        "download",
                        ["https://example.com/file"],
                        block=[
                            _d("dest", ["/tmp/file"]),
                            _d("checksum", ["badformat"]),
                        ],
                    ),
                ]
            )

    def test_download_with_headers(self):
        plan = build(
            [
                _d("runtime", ["node22"]),
                _d(
                    "download",
                    ["https://example.com/file"],
                    block=[
                        _d("dest", ["/tmp/file"]),
                        _d(
                            "headers",
                            [],
                            block=[
                                _d("Authorization", ["Bearer secret123"]),
                                _d("X-Custom", ["value"]),
                            ],
                        ),
                    ],
                ),
            ]
        )
        step = plan.steps[0]
        assert isinstance(step, DownloadStep)
        assert step.headers == {
            "Authorization": "Bearer secret123",
            "X-Custom": "value",
        }

    def test_headers_requires_block(self):
        with pytest.raises(ParseError, match="headers requires a block"):
            build(
                [
                    _d("runtime", ["node22"]),
                    _d(
                        "download",
                        ["https://example.com/file"],
                        block=[
                            _d("dest", ["/tmp/file"]),
                            _d("headers", ["invalid"]),
                        ],
                    ),
                ]
            )

    def test_header_requires_one_value(self):
        with pytest.raises(ParseError, match="requires exactly one value"):
            build(
                [
                    _d("runtime", ["node22"]),
                    _d(
                        "download",
                        ["https://example.com/file"],
                        block=[
                            _d("dest", ["/tmp/file"]),
                            _d(
                                "headers",
                                [],
                                block=[
                                    _d("Authorization", []),
                                ],
                            ),
                        ],
                    ),
                ]
            )

    def test_download_without_headers(self):
        plan = build(
            [
                _d("runtime", ["node22"]),
                _d(
                    "download",
                    ["https://example.com/file"],
                    block=[
                        _d("dest", ["/tmp/file"]),
                    ],
                ),
            ]
        )
        step = plan.steps[0]
        assert step.headers is None


class TestStepOrdering:
    def test_steps_in_source_order(self):
        plan = build(
            [
                _d("runtime", ["node22"]),
                _d("env", ["K=V"]),
                _d("install", ["git"]),
                _d("run", ["echo hello"]),
                _d("workdir", ["/app"]),
                _d("run", ["npm install"]),
            ]
        )
        assert len(plan.steps) == 5
        assert isinstance(plan.steps[0], EnvStep)
        assert isinstance(plan.steps[1], PackageStep)
        assert isinstance(plan.steps[2], RunStep)
        assert isinstance(plan.steps[3], CwdStep)
        assert isinstance(plan.steps[4], RunStep)

    def test_snap_dir_propagated(self):
        plan = build([_d("runtime", ["node22"])], snap_dir="/some/dir")
        assert plan.snap_dir == "/some/dir"


class TestUnknownDirective:
    def test_unknown_toplevel(self):
        with pytest.raises(ParseError, match="unknown directive"):
            build([_d("bogus", ["arg"])])

    def test_unknown_in_source_block(self):
        with pytest.raises(ParseError, match="unknown sub-directive"):
            build(
                [
                    _d(
                        "runtime",
                        ["node22"],
                        block=[
                            _d("bogus", ["value"]),
                        ],
                    )
                ]
            )

    def test_unknown_in_run_block(self):
        with pytest.raises(ParseError, match="unknown sub-directive"):
            build(
                [
                    _d("runtime", ["node22"]),
                    _d(
                        "run",
                        ["echo hi"],
                        block=[
                            _d("bogus", []),
                        ],
                    ),
                ]
            )
