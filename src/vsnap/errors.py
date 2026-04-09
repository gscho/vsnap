"""Error types for vsnap."""

from __future__ import annotations


class VsnapError(Exception):
    """Base error for all vsnap errors."""


class ParseError(VsnapError):
    """Error parsing a .snap file (syntax, validation, or structural error)."""

    def __init__(
        self,
        message: str,
        filename: str | None = None,
        line: int | None = None,
        column: int | None = None,
        backtrace: str | None = None,
    ):
        self.filename = filename
        self.line = line
        self.column = column
        self.backtrace = backtrace

        parts: list[str] = []
        if filename:
            loc = filename
            if line is not None:
                loc += f":{line}"
                if column is not None:
                    loc += f":{column}"
            parts.append(loc)
        parts.append(message)
        full = ": ".join(parts)

        if backtrace:
            full += f"\n{backtrace}"

        super().__init__(full)


class ValidationError(VsnapError):
    """Error validating a DSL directive (wrong type, invalid value, etc.)."""


class BuildError(VsnapError):
    """Error during snapshot build execution."""

    def __init__(
        self,
        message: str,
        step_index: int | None = None,
        step_type: str | None = None,
        exit_code: int | None = None,
        stderr: str | None = None,
    ):
        self.step_index = step_index
        self.step_type = step_type
        self.exit_code = exit_code
        self.stderr = stderr
        super().__init__(message)
