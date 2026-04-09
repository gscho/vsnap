"""Tests for vsnap data models."""

from vsnap.models import (
    BuildPlan,
    BuildResult,
    DownloadStep,
    EnvStep,
    PackageStep,
    RunStep,
    SandboxConfig,
    SourceConfig,
    StepResult,
)


class TestSandboxConfig:
    def test_defaults(self):
        cfg = SandboxConfig()
        assert cfg.source is None


class TestSourceConfig:
    def test_runtime_source(self):
        src = SourceConfig(type="node22")
        assert src.type == "node22"
        assert src.env == {}
        assert src.ports == []
        assert src.network_policy is None

    def test_with_all_options(self):
        src = SourceConfig(
            type="node22",
            timeout=600000,
            vcpus=4,
            env={"K": "V"},
            ports=[3000],
        )
        assert src.timeout == 600000
        assert src.env == {"K": "V"}
        assert src.ports == [3000]


class TestRunStep:
    def test_defaults(self):
        step = RunStep(command="echo hello")
        assert step.sudo is False
        assert step.cwd is None
        assert step.env is None

    def test_with_options(self):
        step = RunStep(command="make", sudo=True, cwd="/opt", env={"CC": "gcc"})
        assert step.sudo is True
        assert step.cwd == "/opt"
        assert step.env == {"CC": "gcc"}


class TestEnvStep:
    def test_basic(self):
        step = EnvStep(key="MY_VAR", value="hello")
        assert step.key == "MY_VAR"
        assert step.value == "hello"


class TestDownloadStep:
    def test_defaults(self):
        step = DownloadStep(url="https://example.com/f", dest="/tmp/f")
        assert step.extract is False
        assert step.checksum is None
        assert step.headers is None

    def test_with_headers(self):
        step = DownloadStep(
            url="https://example.com/f",
            dest="/tmp/f",
            headers={"Authorization": "Bearer token", "X-Key": "val"},
        )
        assert step.headers == {"Authorization": "Bearer token", "X-Key": "val"}


class TestBuildPlan:
    def test_empty_plan(self):
        plan = BuildPlan()
        assert plan.config.source is None
        assert plan.steps == []

    def test_plan_with_steps(self):
        plan = BuildPlan(
            config=SandboxConfig(source=SourceConfig(type="node22")),
            steps=[
                PackageStep(action="install", packages=["git"]),
                RunStep(command="echo hello", sudo=True),
                EnvStep(key="K", value="V"),
            ],
        )
        assert len(plan.steps) == 3


class TestBuildResult:
    def test_defaults(self):
        result = BuildResult()
        assert result.snapshot_id is None
        assert result.status == "unknown"

    def test_with_steps(self):
        result = BuildResult(
            snapshot_id="snap_123",
            status="created",
            step_results=[
                StepResult(
                    step_type="run", detail="echo hello", exit_code=0, duration_ms=100
                ),
            ],
        )
        assert result.snapshot_id == "snap_123"
        assert len(result.step_results) == 1
