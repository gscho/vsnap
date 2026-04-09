"""Tests for executor environment variable resolution."""

import os

import pytest

from vsnap.errors import BuildError
from vsnap.executor import _resolve_env, _resolve_source_config, _resolve_step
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
    SourceConfig,
)


class TestResolveEnv:
    def test_no_pattern(self):
        assert _resolve_env("hello world") == "hello world"

    def test_simple_interpolation(self, monkeypatch):
        monkeypatch.setenv("MY_TOKEN", "secret123")
        assert _resolve_env("Bearer ${MY_TOKEN}") == "Bearer secret123"

    def test_multiple_vars(self, monkeypatch):
        monkeypatch.setenv("A", "alpha")
        monkeypatch.setenv("B", "beta")
        assert _resolve_env("${A}-${B}") == "alpha-beta"

    def test_escape_produces_literal(self):
        assert _resolve_env("$${NOT_RESOLVED}") == "${NOT_RESOLVED}"

    def test_undefined_var_raises_error(self, monkeypatch):
        monkeypatch.delenv("MISSING_VAR", raising=False)
        with pytest.raises(BuildError, match="undefined environment variable"):
            _resolve_env("${MISSING_VAR}")

    def test_plain_dollar_untouched(self):
        assert _resolve_env("$HOME") == "$HOME"
        assert _resolve_env("$1") == "$1"
        assert _resolve_env("$(cmd)") == "$(cmd)"
        assert _resolve_env("price is $5") == "price is $5"

    def test_dollar_brace_without_var_prefix_untouched(self, monkeypatch):
        # ${HOME} without it being set should raise since it matches the pattern
        monkeypatch.setenv("HOME", "/users/test")
        assert _resolve_env("${HOME}") == "/users/test"

    def test_empty_string(self):
        assert _resolve_env("") == ""

    def test_var_at_start(self, monkeypatch):
        monkeypatch.setenv("PREFIX", "hello")
        assert _resolve_env("${PREFIX} world") == "hello world"

    def test_var_at_end(self, monkeypatch):
        monkeypatch.setenv("SUFFIX", "world")
        assert _resolve_env("hello ${SUFFIX}") == "hello world"

    def test_adjacent_to_text(self, monkeypatch):
        monkeypatch.setenv("VER", "1.0")
        assert _resolve_env("app-${VER}-release") == "app-1.0-release"

    def test_underscore_in_name(self, monkeypatch):
        monkeypatch.setenv("MY_LONG_VAR_NAME", "val")
        assert _resolve_env("${MY_LONG_VAR_NAME}") == "val"

    def test_escape_followed_by_real_var(self, monkeypatch):
        monkeypatch.setenv("REAL", "resolved")
        assert _resolve_env("$${ESCAPED} ${REAL}") == "${ESCAPED} resolved"


class TestResolveStep:
    def test_run_step(self, monkeypatch):
        monkeypatch.setenv("CMD", "build")
        monkeypatch.setenv("DIR", "/opt")
        monkeypatch.setenv("VAL", "1")
        step = RunStep(command="npm ${CMD}", cwd="${DIR}", env={"K": "${VAL}"})
        resolved = _resolve_step(step)
        assert isinstance(resolved, RunStep)
        assert resolved.command == "npm build"
        assert resolved.cwd == "/opt"
        assert resolved.env == {"K": "1"}

    def test_download_step_with_headers(self, monkeypatch):
        monkeypatch.setenv("TOKEN", "abc")
        step = DownloadStep(
            url="https://example.com/${TOKEN}/file",
            dest="/tmp/file",
            headers={"Authorization": "Bearer ${TOKEN}"},
        )
        resolved = _resolve_step(step)
        assert isinstance(resolved, DownloadStep)
        assert resolved.url == "https://example.com/abc/file"
        assert resolved.headers == {"Authorization": "Bearer abc"}

    def test_file_step(self, monkeypatch):
        monkeypatch.setenv("PORT", "3000")
        step = FileStep(path="/etc/config.json", content='{"port": ${PORT}}')
        resolved = _resolve_step(step)
        assert resolved.content == '{"port": 3000}'

    def test_env_step(self, monkeypatch):
        monkeypatch.setenv("SECRET", "s3cr3t")
        step = EnvStep(key="API_KEY", value="${SECRET}")
        resolved = _resolve_step(step)
        assert resolved.value == "s3cr3t"

    def test_script_step(self, monkeypatch):
        monkeypatch.setenv("URL", "https://example.com")
        step = ScriptStep(content="curl ${URL}", cwd=None, env={"K": "${URL}"})
        resolved = _resolve_step(step)
        assert resolved.content == "curl https://example.com"
        assert resolved.env == {"K": "https://example.com"}

    def test_copy_step(self, monkeypatch):
        monkeypatch.setenv("APP", "myapp")
        step = CopyStep(src="./dist/${APP}", dest="/opt/${APP}")
        resolved = _resolve_step(step)
        assert resolved.src == "./dist/myapp"
        assert resolved.dest == "/opt/myapp"

    def test_cwd_step(self, monkeypatch):
        monkeypatch.setenv("DIR", "/app")
        step = CwdStep(path="${DIR}")
        resolved = _resolve_step(step)
        assert resolved.path == "/app"

    def test_mkdir_step(self, monkeypatch):
        monkeypatch.setenv("DIR", "/data")
        step = MkdirStep(path="${DIR}/logs")
        resolved = _resolve_step(step)
        assert resolved.path == "/data/logs"

    def test_package_step(self, monkeypatch):
        monkeypatch.setenv("PKG", "curl")
        step = PackageStep(action="install", packages=["git", "${PKG}"])
        resolved = _resolve_step(step)
        assert resolved.packages == ["git", "curl"]

    def test_no_vars_passthrough(self):
        step = RunStep(command="echo hello")
        resolved = _resolve_step(step)
        assert resolved.command == "echo hello"

    def test_step_with_none_fields(self):
        step = RunStep(command="echo hello", cwd=None, env=None)
        resolved = _resolve_step(step)
        assert resolved.cwd is None
        assert resolved.env is None


class TestResolveSourceConfig:
    def test_basic_source(self, monkeypatch):
        monkeypatch.setenv("RT", "node22")
        source = SourceConfig(type="node22")
        resolved = _resolve_source_config(source)
        assert resolved.type == "node22"

    def test_git_source_with_vars(self, monkeypatch):
        monkeypatch.setenv("REPO_URL", "https://github.com/user/repo.git")
        monkeypatch.setenv("GIT_USER", "deploy")
        monkeypatch.setenv("GIT_PASS", "token123")
        source = SourceConfig(
            type="git",
            runtime="node22",
            url="${REPO_URL}",
            username="${GIT_USER}",
            password="${GIT_PASS}",
            revision="main",
        )
        resolved = _resolve_source_config(source)
        assert resolved.url == "https://github.com/user/repo.git"
        assert resolved.username == "deploy"
        assert resolved.password == "token123"
        assert resolved.revision == "main"

    def test_env_values_resolved(self, monkeypatch):
        monkeypatch.setenv("SECRET", "s3cr3t")
        source = SourceConfig(
            type="node22",
            env={"API_KEY": "${SECRET}", "PLAIN": "literal"},
        )
        resolved = _resolve_source_config(source)
        assert resolved.env == {"API_KEY": "s3cr3t", "PLAIN": "literal"}

    def test_none_source(self):
        assert _resolve_source_config(None) is None
