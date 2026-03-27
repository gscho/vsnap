"""Load and execute .snap files using the Starlark interpreter."""

from __future__ import annotations

import os
import re
import sys
from pathlib import Path

from starlark_go import Starlark, configure_starlark
from starlark_go import EvalError, ResolveError
from starlark_go import SyntaxError as StarlarkSyntaxError

from vsnap.context import SnapContext
from vsnap.errors import ParseError
from vsnap.models import BuildPlan

# Configure Starlark features globally (once per process).
# allow_global_reassign: let users reassign top-level variables
# allow_recursion: let users use while loops and recursive functions
configure_starlark(allow_global_reassign=True, allow_recursion=True)


def load_snap_file(path: str | os.PathLike[str]) -> BuildPlan:
    """Load a .snap file, execute it, and return the resulting BuildPlan.

    Args:
        path: Path to the .snap file.

    Returns:
        A BuildPlan containing sandbox config and ordered build steps.

    Raises:
        ParseError: If the .snap file has syntax, resolution, or evaluation errors.
        ValidationError: If a DSL directive receives invalid arguments.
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
    """Execute Starlark source code with vsnap DSL builtins and return a BuildPlan.

    Args:
        source: Starlark source code.
        filename: Filename for error messages.
        snap_dir: Directory containing the .snap file, for resolving copy/script/load paths.

    Returns:
        A BuildPlan containing sandbox config and ordered build steps.

    Raises:
        ParseError: If the source has syntax, resolution, or evaluation errors.
        ValidationError: If a DSL directive receives invalid arguments.
    """
    ctx = SnapContext(snap_dir=snap_dir)

    s = Starlark()
    # Wire Starlark print() to stderr so users can debug .snap files.
    s.print = lambda *args: print(*args, file=sys.stderr)

    # Inject DSL builtins as Python callables.
    _inject_dsl_builtins(s, ctx)

    # Process load() statements: resolve, validate, and exec libraries
    # before executing the main source.
    loads, stripped_source = _extract_loads(source)
    if loads:
        if snap_dir is None:
            raise ParseError(
                message="load() requires a file-based .snap (snap_dir must be set)",
                filename=filename,
            )
        # Track loaded files for cycle detection (ordered for error messages)
        loading_stack: dict[str, None] = {}
        for module_path, _names in loads:
            _load_library(module_path, s, ctx, snap_dir, loading_stack)
    else:
        stripped_source = source

    # Execute the main .snap file (with load() lines stripped)
    _exec_starlark(s, stripped_source, filename)

    return ctx.build_plan()


def _inject_dsl_builtins(s: Starlark, ctx: SnapContext) -> None:
    """Inject vsnap DSL functions as Starlark builtins."""
    s.set(
        source=ctx.source,
        env=ctx.env,
        package=ctx.package,
        run=ctx.run,
        download=ctx.download,
        file=ctx.file,
        mkdir=ctx.mkdir,
        cwd=ctx.cwd,
        copy=ctx.copy,
        script=ctx.script,
    )


# -- load() statement parsing --

# Matches: load("./path.snap", "name1", "name2", ...)
_LOAD_RE = re.compile(
    r'^\s*load\(\s*"([^"]+)"\s*'  # load("module"
    r"((?:,\s*\"[^\"]+\"\s*)*)"  # , "name1", "name2", ...
    r"\)\s*$"  # )
)
_LOAD_NAME_RE = re.compile(r'"([^"]+)"')


def _extract_loads(source: str) -> tuple[list[tuple[str, list[str]]], str]:
    """Extract load() statements from source.

    Returns:
        A tuple of (loads, stripped_source) where loads is a list of
        (module_path, [imported_names]) tuples and stripped_source has
        the load() lines removed.
    """
    loads: list[tuple[str, list[str]]] = []
    lines: list[str] = []

    for line in source.splitlines():
        m = _LOAD_RE.match(line)
        if m:
            module_path = m.group(1)
            names_str = m.group(2)
            names = _LOAD_NAME_RE.findall(names_str) if names_str else []
            loads.append((module_path, names))
        else:
            lines.append(line)

    return loads, "\n".join(lines)


def _resolve_load_path(module_path: str, snap_dir: str) -> str:
    """Resolve a load() module path to an absolute file path.

    Args:
        module_path: Relative path from the load() statement (e.g., "./lib/utils.snap").
        snap_dir: Directory of the file containing the load() statement.

    Returns:
        Absolute path to the library file.

    Raises:
        ParseError: If the file does not exist.
    """
    resolved = Path(snap_dir) / module_path
    resolved = resolved.resolve()
    if not resolved.exists():
        raise ParseError(
            message=f"loaded file not found: {module_path} (resolved to {resolved})",
        )
    return str(resolved)


# -- Library loading with validation --


def _load_library(
    module_path: str,
    main_starlark: Starlark,
    ctx: SnapContext,
    snap_dir: str,
    loading_stack: dict[str, None],
) -> None:
    """Load a library .snap file into the main Starlark instance.

    Executes the library in the main Starlark instance (which has real DSL
    builtins) so function definitions capture the correct references. Then
    checks that no steps were added during library loading -- if any were,
    the library had top-level DSL calls which are not allowed.

    Args:
        module_path: Relative path from the load() statement.
        main_starlark: The main Starlark instance to exec the library into.
        ctx: The SnapContext -- used to detect top-level DSL calls.
        snap_dir: Directory of the file containing the load() statement.
        loading_stack: Ordered set of absolute paths currently being loaded (cycle detection).

    Raises:
        ParseError: On syntax/resolution errors, top-level DSL calls, or circular loads.
    """
    resolved = _resolve_load_path(module_path, snap_dir)

    # Cycle detection
    if resolved in loading_stack:
        chain = " -> ".join(loading_stack) + " -> " + resolved
        raise ParseError(message=f"circular load detected: {chain}")

    # Already loaded (skip duplicate loads)
    if resolved in _loaded_libraries:
        return

    loading_stack[resolved] = None

    try:
        lib_source = Path(resolved).read_text(encoding="utf-8")
        lib_dir = str(Path(resolved).parent)

        # Recursively handle load() statements in the library
        lib_loads, stripped_lib_source = _extract_loads(lib_source)
        for dep_path, _dep_names in lib_loads:
            _load_library(dep_path, main_starlark, ctx, lib_dir, loading_stack)

        # Record step count before library exec
        steps_before = len(ctx._steps)
        source_before = ctx._config.source

        # Exec in the main Starlark instance.
        # Functions defined here will capture the real DSL builtins.
        _exec_starlark(main_starlark, stripped_lib_source, resolved)

        # Check for top-level DSL calls: if any steps were added or
        # source() was called, the library has side effects.
        steps_added = len(ctx._steps) - steps_before
        source_changed = ctx._config.source is not source_before

        if steps_added > 0 or source_changed:
            # Discard the side effects
            ctx._steps = ctx._steps[:steps_before]
            ctx._config.source = source_before
            raise ParseError(
                message=(
                    f"library file has top-level DSL calls, which are not allowed. "
                    f"Library files may only define functions and variables. "
                    f"({steps_added} step(s) discarded)"
                ),
                filename=resolved,
            )

        _loaded_libraries.add(resolved)

    finally:
        loading_stack.pop(resolved, None)


# Cache of already-loaded library paths (avoid duplicate loading)
_loaded_libraries: set[str] = set()


def _reset_load_cache() -> None:
    """Reset the library load cache. Useful for testing."""
    _loaded_libraries.clear()


# -- Starlark execution with error handling --


def _exec_starlark(s: Starlark, source: str, filename: str) -> None:
    """Execute Starlark source with standard vsnap error handling.

    Raises:
        ParseError: On syntax, resolution, or evaluation errors.
    """
    try:
        s.exec(source, filename=filename)
    except StarlarkSyntaxError as e:
        raise ParseError(
            message=e.msg,
            filename=e.filename,
            line=e.line,
            column=e.column,
        ) from e
    except ResolveError as e:
        messages = [f"  line {item.line}: {item.msg}" for item in e.errors]
        detail = "\n".join(messages)
        raise ParseError(
            message=f"unresolved references:\n{detail}",
            filename=filename,
        ) from e
    except EvalError as e:
        err_filename = e.filename
        err_line = e.line
        err_column = e.column

        if err_filename == "<builtin>" and e.backtrace:
            loc = _parse_backtrace_location(e.backtrace)
            if loc:
                err_filename, err_line, err_column = loc

        error_msg = e.error
        if error_msg.startswith("<builtin>"):
            parts = error_msg.split(": ", 1)
            if len(parts) == 2:
                error_msg = parts[1]

        raise ParseError(
            message=error_msg,
            filename=err_filename,
            line=err_line,
            column=err_column,
        ) from e


# -- Backtrace parsing --

# Pattern matching backtrace lines like "  test.snap:1:8: in <toplevel>"
_BACKTRACE_LINE_RE = re.compile(r"^\s+(.+?):(\d+):(\d+): in ")


def _parse_backtrace_location(backtrace: str) -> tuple[str, int, int] | None:
    """Extract the first non-builtin call location from a Starlark backtrace.

    Returns (filename, line, column) or None if not found.
    """
    for line in backtrace.splitlines():
        m = _BACKTRACE_LINE_RE.match(line)
        if m:
            fname = m.group(1)
            if fname != "<builtin>":
                return fname, int(m.group(2)), int(m.group(3))
    return None
