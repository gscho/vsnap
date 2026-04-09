"""Load and parse .snap files using the Caddyfile-style parser."""

from __future__ import annotations

import os
from pathlib import Path

from vsnap.builder import build
from vsnap.models import BuildPlan
from vsnap.parser import parse


def load_snap_file(path: str | os.PathLike[str]) -> BuildPlan:
    """Load a .snap file, parse it, and return the resulting BuildPlan.

    Args:
        path: Path to the .snap file.

    Returns:
        A BuildPlan containing sandbox config and ordered build steps.

    Raises:
        ParseError: If the .snap file has syntax or validation errors.
        FileNotFoundError: If the .snap file does not exist.
    """
    filepath = Path(path)
    if not filepath.exists():
        raise FileNotFoundError(f"snap file not found: {filepath}")

    source = filepath.read_text(encoding="utf-8")
    filename = str(filepath)
    snap_dir = str(filepath.parent.resolve())

    return load_snap_source(source, filename=filename, snap_dir=snap_dir)


def load_snap_source(
    source: str,
    filename: str = "<snap>",
    snap_dir: str | None = None,
) -> BuildPlan:
    """Parse .snap source code and return a BuildPlan.

    Args:
        source: The .snap file contents.
        filename: Filename for error messages.
        snap_dir: Directory containing the .snap file, for resolving copy/script paths.

    Returns:
        A BuildPlan containing sandbox config and ordered build steps.

    Raises:
        ParseError: If the source has syntax or validation errors.
    """
    directives = parse(source, filename=filename)
    return build(directives, snap_dir=snap_dir)
