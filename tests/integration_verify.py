"""End-to-end integration test: build a snapshot, restore it, verify contents."""

from __future__ import annotations

import json
import sys
import time
from pathlib import Path

from vercel.sandbox import Sandbox

from vsnap.executor import execute_build
from vsnap.loader import load_snap_file


def main() -> None:
    # Load .env.local for credentials
    from dotenv import load_dotenv

    load_dotenv(Path(__file__).parent.parent / ".env.local", override=False)

    snap_file = Path(__file__).parent / "integration_test.snap"

    # ── Phase 1: Build the snapshot ────────────────────────────
    print("=== Phase 1: Building snapshot ===")
    plan = load_snap_file(snap_file)

    print(f"  Source:  {plan.config.source.type}")
    print(f"  Steps:   {len(plan.steps)}")

    def on_step_start(i: int, step: object) -> None:
        from vsnap.output import _describe_step

        print(f"  [{i + 1}/{len(plan.steps)}] {_describe_step(step)}...")

    result = execute_build(
        plan,
        on_step_start=on_step_start,
    )

    print(f"\n  Snapshot ID: {result.snapshot_id}")
    print(f"  Status:      {result.status}")
    if result.size_bytes:
        print(f"  Size:        {result.size_bytes / (1024 * 1024):.1f} MB")
    print()

    if not result.snapshot_id:
        print("FAIL: No snapshot ID returned")
        sys.exit(1)

    # ── Phase 2: Restore from snapshot and verify ──────────────
    print("=== Phase 2: Restoring snapshot and verifying contents ===")

    sandbox = Sandbox.create(
        source={"type": "snapshot", "snapshot_id": result.snapshot_id},
        timeout=300_000,
    )

    try:
        failures: list[str] = []

        # Check 1: jq is installed
        print("  [1/6] Checking jq is installed...")
        r = sandbox.run_command("bash", ["-lc", "jq --version"])
        if r.exit_code != 0:
            failures.append(f"jq not found (exit {r.exit_code})")
        else:
            print(f"         jq version: {r.stdout().strip()}")

        # Check 2: marker.txt exists with correct content
        print("  [2/6] Checking marker.txt...")
        r = sandbox.run_command(
            "bash", ["-lc", "cat /vercel/sandbox/test-project/marker.txt"]
        )
        content = r.stdout().strip()
        if content != "snapshot-verified":
            failures.append(
                f"marker.txt content: expected 'snapshot-verified', got '{content}'"
            )
        else:
            print(f"         content: {content}")

        # Check 3: config/app.json exists with correct content
        print("  [3/6] Checking config/app.json...")
        r = sandbox.run_command(
            "bash", ["-lc", "cat /vercel/sandbox/test-project/config/app.json"]
        )
        try:
            data = json.loads(r.stdout())
            if data.get("name") != "vsnap-integration-test":
                failures.append(
                    f"app.json name: expected 'vsnap-integration-test', got '{data.get('name')}'"
                )
            else:
                print(f"         name: {data['name']}, version: {data['version']}")
        except json.JSONDecodeError as e:
            failures.append(f"app.json not valid JSON: {e}")

        # Check 4: build.log exists (created by run command)
        print("  [4/6] Checking build.log...")
        r = sandbox.run_command(
            "bash", ["-lc", "cat /vercel/sandbox/test-project/build.log"]
        )
        content = r.stdout().strip()
        if content != "build complete":
            failures.append(
                f"build.log content: expected 'build complete', got '{content}'"
            )
        else:
            print(f"         content: {content}")

        # Check 5: env var persisted in /etc/environment
        print("  [5/6] Checking persisted env var...")
        r = sandbox.run_command("bash", ["-lc", "grep VSNAP_TEST /etc/environment"])
        content = r.stdout().strip()
        if "built-with-new-dsl" not in content:
            failures.append(
                f"VSNAP_TEST env var: expected 'built-with-new-dsl' in '{content}'"
            )
        else:
            print(f"         {content}")

        # Check 6: directory structure exists
        print("  [6/6] Checking directory structure...")
        r = sandbox.run_command("bash", ["-lc", "ls /vercel/sandbox/test-project/"])
        output = r.stdout().strip()
        for expected in ["config", "marker.txt", "build.log"]:
            if expected not in output:
                failures.append(f"missing in test-project/: {expected}")
        print(f"         contents: {output}")

        # ── Results ────────────────────────────────────────────
        print()
        if failures:
            print(f"=== FAIL: {len(failures)} check(s) failed ===")
            for f in failures:
                print(f"  - {f}")
            sys.exit(1)
        else:
            print("=== ALL CHECKS PASSED ===")

    finally:
        print("\nCleaning up sandbox...")
        try:
            sandbox.stop()
        except Exception:
            pass


if __name__ == "__main__":
    main()
