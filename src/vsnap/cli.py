"""CLI entry point for vsnap."""

from __future__ import annotations

import argparse
import sys
from typing import TYPE_CHECKING

from vsnap import __version__
from vsnap.errors import BuildError, ParseError

if TYPE_CHECKING:
    from vsnap.models import BuildPlan


def _load_env() -> None:
    """Load .env.local if it exists (for Vercel OIDC tokens).

    Uses python-dotenv (already a transitive dep of vercel SDK).
    Does not override existing environment variables.
    """
    from dotenv import load_dotenv

    # Search upward from cwd for .env.local (standard Vercel convention)
    load_dotenv(".env.local", override=False)


def _load_and_apply_env(args: argparse.Namespace, is_json: bool) -> BuildPlan:
    """Load a .snap file and apply --env overrides. Returns the plan or exits."""
    from vsnap.loader import load_snap_file
    from vsnap.output import format_error_json

    try:
        plan = load_snap_file(args.file)
    except (ParseError, FileNotFoundError) as e:
        if is_json:
            print(format_error_json(e))
        else:
            print(f"Error: {e}", file=sys.stderr)
        sys.exit(1)

    # Apply CLI env overrides to source config
    if args.env:
        # Ensure source config exists for env overrides
        if plan.config.source is None:
            from vsnap.models import SourceConfig

            plan.config.source = SourceConfig(type="node22")
        for env_str in args.env:
            if "=" not in env_str:
                msg = f"invalid --env format, expected KEY=VALUE: {env_str}"
                if is_json:
                    print(format_error_json(ValueError(msg)))
                else:
                    print(f"Error: {msg}", file=sys.stderr)
                sys.exit(1)
            key, value = env_str.split("=", 1)
            plan.config.source.env[key] = value

    return plan


def main(argv: list[str] | None = None) -> None:
    # Load .env.local before anything else so VERCEL_OIDC_TOKEN
    # is available for the SDK's credential resolution.
    _load_env()

    parser = argparse.ArgumentParser(
        prog="vsnap",
        description="Build Vercel Sandbox snapshots from .snap files",
    )
    parser.add_argument("--version", action="version", version=f"vsnap {__version__}")

    subparsers = parser.add_subparsers(dest="command", required=True)

    # -- plan command --
    plan_parser = subparsers.add_parser(
        "plan",
        help="Parse and validate a .snap file, print the build plan without executing",
    )
    plan_parser.add_argument("file", help="Path to the .snap file")
    plan_parser.add_argument(
        "--output",
        choices=["text", "json"],
        default="text",
        help="Output format (default: text)",
    )
    plan_parser.add_argument(
        "--env",
        action="append",
        default=[],
        metavar="KEY=VALUE",
        help="Extra environment variables (repeatable)",
    )

    # -- build command --
    build_parser = subparsers.add_parser(
        "build",
        help="Parse, execute, and snapshot a .snap file",
    )
    build_parser.add_argument("file", help="Path to the .snap file")
    build_parser.add_argument(
        "--output",
        choices=["text", "json"],
        default="text",
        help="Output format (default: text)",
    )
    build_parser.add_argument(
        "--quiet",
        "-q",
        action="store_true",
        help="Suppress streaming command output during build",
    )
    build_parser.add_argument(
        "--env",
        action="append",
        default=[],
        metavar="KEY=VALUE",
        help="Extra environment variables (repeatable)",
    )
    build_parser.add_argument("--token", help="Vercel API token")
    build_parser.add_argument("--project-id", help="Vercel project ID")
    build_parser.add_argument("--team-id", help="Vercel team ID")

    args = parser.parse_args(argv)

    if args.command == "plan":
        _cmd_plan(args)
    elif args.command == "build":
        _cmd_build(args)


def _cmd_plan(args: argparse.Namespace) -> None:
    from vsnap.output import format_plan_json, format_plan_text

    is_json = args.output == "json"
    plan = _load_and_apply_env(args, is_json)

    if is_json:
        print(format_plan_json(plan))
    else:
        print(format_plan_text(plan))


def _cmd_build(args: argparse.Namespace) -> None:
    from vsnap.output import (
        _describe_step,
        format_build_result_json,
        format_build_result_text,
        format_error_json,
    )

    is_json = args.output == "json"
    plan = _load_and_apply_env(args, is_json)

    # Execute the build
    from vsnap.executor import execute_build

    # Streaming output callback (on by default, suppressed by --quiet or --output json)
    on_output = None
    if not args.quiet and not is_json:

        def on_output(stream: str, data: str) -> None:  # type: ignore[no-redef]
            # Write to stderr so it doesn't mix with structured stdout output
            sys.stderr.write(data)
            sys.stderr.flush()

    total_steps = len(plan.steps)

    def on_step_start(i: int, step: object) -> None:
        if not is_json:
            label = _describe_step(step)
            print(f"  [{i + 1}/{total_steps}] {label}...", flush=True)

    def on_step_complete(i: int, result: object) -> None:
        pass

    try:
        result = execute_build(
            plan,
            token=args.token,
            project_id=args.project_id,
            team_id=args.team_id,
            on_output=on_output,
            on_step_start=on_step_start,
            on_step_complete=on_step_complete,
        )
    except BuildError as e:
        if is_json:
            print(format_error_json(e))
        else:
            print(f"Build failed: {e}", file=sys.stderr)
        sys.exit(1)

    if is_json:
        print(format_build_result_json(result))
    else:
        print(format_build_result_text(result))
