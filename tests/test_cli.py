"""Tests for the vsnap CLI."""

import json
from pathlib import Path

import pytest

from vsnap.cli import main

FIXTURES = Path(__file__).parent / "fixtures"


class TestBuildDryRun:
    def test_dry_run_text(self, capsys):
        main(["build", str(FIXTURES / "basic.snap"), "--dry-run"])
        out = capsys.readouterr().out
        assert "Build Plan" in out
        assert "Runtime:" in out
        assert "node22" in out
        assert "package install" in out

    def test_dry_run_invalid_file(self, capsys):
        with pytest.raises(SystemExit) as exc_info:
            main(["build", str(FIXTURES / "invalid_runtime.snap"), "--dry-run"])
        assert exc_info.value.code == 1

    def test_dry_run_nonexistent_file(self, capsys):
        with pytest.raises(SystemExit) as exc_info:
            main(["build", "/nonexistent.snap", "--dry-run"])
        assert exc_info.value.code == 1

    def test_dry_run_invalid_file_json(self, capsys):
        with pytest.raises(SystemExit) as exc_info:
            main(
                [
                    "build",
                    str(FIXTURES / "invalid_runtime.snap"),
                    "--dry-run",
                    "--output",
                    "json",
                ]
            )
        assert exc_info.value.code == 1
        out = capsys.readouterr().out
        data = json.loads(out)
        assert data["error"] is True

    def test_dry_run_json(self, capsys):
        main(
            [
                "build",
                str(FIXTURES / "basic.snap"),
                "--dry-run",
                "--output",
                "json",
            ]
        )
        out = capsys.readouterr().out
        data = json.loads(out)
        assert data["config"]["source"]["type"] == "node22"
        assert data["config"]["source"]["env"] == {"NODE_ENV": "development"}

    def test_dry_run_with_env_override(self, capsys):
        main(
            [
                "build",
                str(FIXTURES / "basic.snap"),
                "--dry-run",
                "--env",
                "EXTRA=hello",
                "--output",
                "json",
            ]
        )
        out = capsys.readouterr().out
        data = json.loads(out)
        assert data["config"]["source"]["env"]["EXTRA"] == "hello"
        # Original env should still be there
        assert data["config"]["source"]["env"]["NODE_ENV"] == "development"

    def test_dry_run_invalid_env_format(self, capsys):
        with pytest.raises(SystemExit) as exc_info:
            main(
                [
                    "build",
                    str(FIXTURES / "basic.snap"),
                    "--dry-run",
                    "--env",
                    "BADFORMAT",
                ]
            )
        assert exc_info.value.code == 1


class TestBuildDryRunNewFeatures:
    def test_dry_run_cwd(self, capsys):
        main(["build", str(FIXTURES / "cwd.snap"), "--dry-run"])
        out = capsys.readouterr().out
        assert "cwd:" in out

    def test_dry_run_mkdir(self, capsys):
        main(["build", str(FIXTURES / "mkdir.snap"), "--dry-run"])
        out = capsys.readouterr().out
        assert "mkdir:" in out

    def test_dry_run_source_snapshot(self, capsys):
        main(["build", str(FIXTURES / "source_snapshot.snap"), "--dry-run"])
        out = capsys.readouterr().out
        assert "Source:" in out
        assert "snapshot" in out

    def test_dry_run_source_git(self, capsys):
        main(["build", str(FIXTURES / "source_git.snap"), "--dry-run"])
        out = capsys.readouterr().out
        assert "Source:" in out
        assert "git" in out

    def test_dry_run_full_featured_json(self, capsys):
        main(
            [
                "build",
                str(FIXTURES / "full_featured.snap"),
                "--dry-run",
                "--output",
                "json",
            ]
        )
        out = capsys.readouterr().out
        data = json.loads(out)
        assert data["config"]["source"]["type"] == "snapshot"
        assert data["config"]["source"]["snapshot_id"] == "snap_base123"
        assert data["config"]["source"]["runtime"] == "node22"
        assert data["config"]["source"]["env"]["NODE_ENV"] == "production"
        assert len(data["steps"]) >= 9

    def test_dry_run_run_with_options(self, capsys):
        main(
            [
                "build",
                str(FIXTURES / "full_featured.snap"),
                "--dry-run",
            ]
        )
        out = capsys.readouterr().out
        assert "sudo" in out
        assert "env=" in out


class TestBuildDryRunCopyScript:
    def test_dry_run_copy(self, capsys):
        main(["build", str(FIXTURES / "copy_test.snap"), "--dry-run"])
        out = capsys.readouterr().out
        assert "copy:" in out
        assert "./assets/hello.txt" in out
        assert "mode=" in out

    def test_dry_run_script(self, capsys):
        main(["build", str(FIXTURES / "script_test.snap"), "--dry-run"])
        out = capsys.readouterr().out
        assert "script:" in out
        assert "sudo" in out
        assert "shell=python3" in out

    def test_dry_run_copy_json(self, capsys):
        main(
            [
                "build",
                str(FIXTURES / "copy_test.snap"),
                "--dry-run",
                "--output",
                "json",
            ]
        )
        out = capsys.readouterr().out
        data = json.loads(out)
        copy_steps = [
            s for s in data["steps"] if "src" in s and "dest" in s and "mode" in s
        ]
        assert len(copy_steps) >= 1


class TestVersion:
    def test_version(self, capsys):
        with pytest.raises(SystemExit) as exc_info:
            main(["--version"])
        assert exc_info.value.code == 0
        out = capsys.readouterr().out
        assert "vsnap" in out
