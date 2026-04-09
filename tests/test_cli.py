"""Tests for the vsnap CLI."""

import json
from pathlib import Path

import pytest

from vsnap.cli import main

FIXTURES = Path(__file__).parent / "fixtures"


class TestPlan:
    def test_plan_text(self, capsys):
        main(["plan", str(FIXTURES / "basic.snap")])
        out = capsys.readouterr().out
        assert "Build Plan" in out
        assert "Runtime:" in out
        assert "node22" in out
        assert "package install" in out

    def test_plan_invalid_file(self, capsys):
        with pytest.raises(SystemExit) as exc_info:
            main(["plan", str(FIXTURES / "invalid_runtime.snap")])
        assert exc_info.value.code == 1

    def test_plan_nonexistent_file(self, capsys):
        with pytest.raises(SystemExit) as exc_info:
            main(["plan", "/nonexistent.snap"])
        assert exc_info.value.code == 1

    def test_plan_invalid_file_json(self, capsys):
        with pytest.raises(SystemExit) as exc_info:
            main(
                [
                    "plan",
                    str(FIXTURES / "invalid_runtime.snap"),
                    "--output",
                    "json",
                ]
            )
        assert exc_info.value.code == 1
        out = capsys.readouterr().out
        data = json.loads(out)
        assert data["error"] is True

    def test_plan_json(self, capsys):
        main(
            [
                "plan",
                str(FIXTURES / "basic.snap"),
                "--output",
                "json",
            ]
        )
        out = capsys.readouterr().out
        data = json.loads(out)
        assert data["config"]["source"]["type"] == "node22"
        assert data["config"]["source"]["env"] == {"NODE_ENV": "development"}

    def test_plan_with_env_override(self, capsys):
        main(
            [
                "plan",
                str(FIXTURES / "basic.snap"),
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

    def test_plan_invalid_env_format(self, capsys):
        with pytest.raises(SystemExit) as exc_info:
            main(
                [
                    "plan",
                    str(FIXTURES / "basic.snap"),
                    "--env",
                    "BADFORMAT",
                ]
            )
        assert exc_info.value.code == 1


class TestPlanNewFeatures:
    def test_plan_cwd(self, capsys):
        main(["plan", str(FIXTURES / "cwd.snap")])
        out = capsys.readouterr().out
        assert "cwd:" in out

    def test_plan_mkdir(self, capsys):
        main(["plan", str(FIXTURES / "mkdir.snap")])
        out = capsys.readouterr().out
        assert "mkdir:" in out

    def test_plan_source_snapshot(self, capsys):
        main(["plan", str(FIXTURES / "source_snapshot.snap")])
        out = capsys.readouterr().out
        assert "Source:" in out
        assert "snapshot" in out

    def test_plan_source_git(self, capsys):
        main(["plan", str(FIXTURES / "source_git.snap")])
        out = capsys.readouterr().out
        assert "Source:" in out
        assert "git" in out

    def test_plan_full_featured_json(self, capsys):
        main(
            [
                "plan",
                str(FIXTURES / "full_featured.snap"),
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

    def test_plan_run_with_options(self, capsys):
        main(
            [
                "plan",
                str(FIXTURES / "full_featured.snap"),
            ]
        )
        out = capsys.readouterr().out
        assert "sudo" in out
        assert "env=" in out


class TestPlanCopyScript:
    def test_plan_copy(self, capsys):
        main(["plan", str(FIXTURES / "copy_test.snap")])
        out = capsys.readouterr().out
        assert "copy:" in out
        assert "./assets/hello.txt" in out
        assert "mode=" in out

    def test_plan_script(self, capsys):
        main(["plan", str(FIXTURES / "script_test.snap")])
        out = capsys.readouterr().out
        assert "script:" in out
        assert "sudo" in out
        assert "shell=python3" in out

    def test_plan_copy_json(self, capsys):
        main(
            [
                "plan",
                str(FIXTURES / "copy_test.snap"),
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


class TestPlanDownloadHeaders:
    def test_plan_download_with_headers_text(self, capsys):
        main(["plan", str(FIXTURES / "download_headers.snap")])
        out = capsys.readouterr().out
        assert "download:" in out
        assert "2 headers" in out

    def test_plan_download_with_headers_json(self, capsys):
        main(
            [
                "plan",
                str(FIXTURES / "download_headers.snap"),
                "--output",
                "json",
            ]
        )
        out = capsys.readouterr().out
        data = json.loads(out)
        dl_steps = [s for s in data["steps"] if "headers" in s and s["headers"]]
        assert len(dl_steps) == 1
        headers = dl_steps[0]["headers"]
        # Plan should show raw ${...} templates, NOT resolved values
        assert headers["Authorization"] == "Bearer ${API_TOKEN}"
        assert headers["X-Custom-Header"] == "static-value"


class TestVersion:
    def test_version(self, capsys):
        with pytest.raises(SystemExit) as exc_info:
            main(["--version"])
        assert exc_info.value.code == 0
        out = capsys.readouterr().out
        assert "vsnap" in out
