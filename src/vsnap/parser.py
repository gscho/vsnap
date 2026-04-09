"""Parser for the vsnap Caddyfile-style .snap format.

Turns raw text into a list of Directive objects (an intermediate representation).
Does NOT validate directive names or argument semantics -- that's the builder's job.

Grammar (informal):
    # Line comment
    directive arg1 arg2 ...                 # simple directive
    directive arg1 {                        # directive with sub-option block
        sub_directive value
        boolean_flag
    }
    directive {                             # directive with content block (e.g. run {})
        line1
        line2
    }
    directive /path <<EOF                   # heredoc
    content here
    EOF
"""

from __future__ import annotations

from dataclasses import dataclass, field

from vsnap.errors import ParseError


@dataclass
class Directive:
    """A single parsed directive from a .snap file."""

    name: str
    args: list[str] = field(default_factory=list)
    block: list[Directive] | None = None  # sub-directives (for option/source blocks)
    body: list[str] | None = None  # raw content lines (for run {} content blocks)
    heredoc: str | None = None
    line: int = 0
    filename: str = "<snap>"


def parse(source: str, filename: str = "<snap>") -> list[Directive]:
    """Parse .snap source into a list of Directive objects.

    Args:
        source: The .snap file contents.
        filename: Filename for error messages.

    Returns:
        A list of top-level Directive objects.

    Raises:
        ParseError: On syntax errors (unclosed blocks, bad heredocs, etc.)
    """
    lines = source.splitlines()
    directives: list[Directive] = []
    i = 0

    while i < len(lines):
        line = lines[i]
        stripped = _strip_comment(line).strip()

        # Skip blank lines and comment-only lines
        if not stripped:
            i += 1
            continue

        directive, i = _parse_directive(lines, i, filename)
        directives.append(directive)

    return directives


def _parse_directive(
    lines: list[str], start: int, filename: str
) -> tuple[Directive, int]:
    """Parse a single directive starting at line index `start`.

    Returns the Directive and the next line index to process.
    """
    line = lines[start]
    stripped = _strip_comment(line).strip()
    lineno = start + 1  # 1-indexed

    tokens = _tokenize_line(stripped)
    if not tokens:
        raise ParseError(
            message="expected a directive",
            filename=filename,
            line=lineno,
        )

    name = tokens[0]
    args = tokens[1:]

    # Check for heredoc in args
    heredoc_idx = None
    for idx, arg in enumerate(args):
        if arg.startswith("<<"):
            heredoc_idx = idx
            break

    heredoc: str | None = None
    heredoc_marker: str | None = None
    if heredoc_idx is not None:
        heredoc_marker = args[heredoc_idx][2:]  # strip "<<"
        if not heredoc_marker:
            raise ParseError(
                message="heredoc marker cannot be empty (use <<EOF, <<SCRIPT, etc.)",
                filename=filename,
                line=lineno,
            )
        args = args[:heredoc_idx]  # keep only args before the heredoc

    # Check if line ends with { (block opener)
    has_block = False
    if args and args[-1] == "{":
        has_block = True
        args = args[:-1]  # remove the { from args
    elif stripped.endswith("{"):
        # edge case: the { is attached to the last token "arg{"
        # This shouldn't happen with proper tokenization, but handle it
        has_block = True

    i = start + 1

    # Parse heredoc content (takes priority, collected before block)
    if heredoc_marker is not None:
        heredoc_lines: list[str] = []
        while i < len(lines):
            stripped_line = lines[i].strip()
            # Match exact terminator or terminator followed by {
            if (
                stripped_line == heredoc_marker
                or stripped_line == heredoc_marker + " {"
            ):
                i += 1
                break
            heredoc_lines.append(lines[i])
            i += 1
        else:
            raise ParseError(
                message=f"unclosed heredoc: expected '{heredoc_marker}' terminator",
                filename=filename,
                line=lineno,
            )
        heredoc = "\n".join(heredoc_lines)

        # After heredoc terminator, check if the terminator line had a trailing {
        # (e.g. "EOF {") or if the next line is just "{"
        if not has_block:
            # Check the terminator line itself: "MARKER {" pattern
            # i was already advanced past the terminator line, so check lines[i-1]
            terminator_line = _strip_comment(lines[i - 1]).strip()
            after_marker = terminator_line[len(heredoc_marker) :].strip()
            if after_marker == "{":
                has_block = True
            # Check if the next line is a standalone "{"
            elif i < len(lines):
                next_stripped = _strip_comment(lines[i]).strip()
                if next_stripped == "{":
                    has_block = True
                    i += 1  # skip the { line

    # Parse block content
    block: list[Directive] | None = None
    body: list[str] | None = None
    if has_block:
        block_or_body, i = _parse_block(lines, i, filename, name, args)
        if isinstance(block_or_body, list) and all(
            isinstance(item, Directive) for item in block_or_body
        ):
            block = block_or_body
        elif isinstance(block_or_body, list) and all(
            isinstance(item, str) for item in block_or_body
        ):
            body = block_or_body
        elif isinstance(block_or_body, list) and len(block_or_body) == 0:
            # Empty block
            block = []

    return (
        Directive(
            name=name,
            args=args,
            block=block,
            body=body,
            heredoc=heredoc,
            line=lineno,
            filename=filename,
        ),
        i,
    )


# Directives that use content blocks (body) when opened with { and no args
# before the {. For these, each line in the block is raw text, not a sub-directive.
_CONTENT_BLOCK_DIRECTIVES: set[str] = set()


def _parse_block(
    lines: list[str],
    start: int,
    filename: str,
    directive_name: str,
    directive_args: list[str],
) -> tuple[list[Directive] | list[str], int]:
    """Parse the contents of a { ... } block starting after the opening {.

    For source directives and option blocks, parses sub-directives.
    For content block directives (e.g. `run { ... }` with no args),
    returns raw lines as body content.

    Returns (block_contents, next_line_index).
    """
    # Determine if this is a content block (raw lines) or a sub-directive block.
    # Rule: if the directive is in _CONTENT_BLOCK_DIRECTIVES and has no args
    # before the {, it's a content block.
    is_content_block = (
        directive_name in _CONTENT_BLOCK_DIRECTIVES and len(directive_args) == 0
    )

    i = start
    block_start_line = start  # line after the {

    if is_content_block:
        body_lines: list[str] = []
        while i < len(lines):
            stripped = lines[i].strip()
            if stripped == "}":
                return body_lines, i + 1
            # Strip comments from body lines but preserve content
            content = _strip_comment(lines[i]).strip()
            if content:
                body_lines.append(content)
            i += 1
        raise ParseError(
            message="unclosed block: expected '}'",
            filename=filename,
            line=block_start_line,
        )

    # Sub-directive block
    sub_directives: list[Directive] = []
    while i < len(lines):
        stripped = _strip_comment(lines[i]).strip()
        if stripped == "}":
            return sub_directives, i + 1
        if not stripped:
            i += 1
            continue
        directive, i = _parse_directive(lines, i, filename)
        sub_directives.append(directive)

    raise ParseError(
        message="unclosed block: expected '}'",
        filename=filename,
        line=block_start_line,
    )


def _tokenize_line(line: str) -> list[str]:
    """Split a line into tokens, respecting quoted strings.

    - Double-quoted strings: "hello world" -> hello world
    - Single-quoted strings: 'hello world' -> hello world
    - Escape sequences within double quotes: \\" \\n \\t \\\\
    - Bare words split on whitespace

    Returns a list of token strings (with quotes stripped).
    """
    tokens: list[str] = []
    i = 0
    n = len(line)

    while i < n:
        # Skip whitespace
        if line[i].isspace():
            i += 1
            continue

        # Double-quoted string
        if line[i] == '"':
            token, i = _read_quoted(line, i, '"')
            tokens.append(token)
            continue

        # Single-quoted string
        if line[i] == "'":
            token, i = _read_quoted(line, i, "'")
            tokens.append(token)
            continue

        # Bare word
        start = i
        while i < n and not line[i].isspace():
            i += 1
        tokens.append(line[start:i])

    return tokens


def _read_quoted(line: str, start: int, quote: str) -> tuple[str, int]:
    """Read a quoted string starting at position `start`.

    Returns (unquoted_content, next_position).
    """
    chars: list[str] = []
    i = start + 1  # skip opening quote
    n = len(line)

    while i < n:
        ch = line[i]
        if ch == "\\" and quote == '"' and i + 1 < n:
            # Escape sequence (only in double quotes)
            next_ch = line[i + 1]
            if next_ch == "n":
                chars.append("\n")
            elif next_ch == "t":
                chars.append("\t")
            elif next_ch == "\\":
                chars.append("\\")
            elif next_ch == '"':
                chars.append('"')
            else:
                # Unknown escape: keep as-is
                chars.append("\\")
                chars.append(next_ch)
            i += 2
            continue
        if ch == quote:
            return "".join(chars), i + 1
        chars.append(ch)
        i += 1

    # Unclosed quote -- return what we have (builder will catch semantic issues)
    return "".join(chars), i


def _strip_comment(line: str) -> str:
    """Strip a trailing # comment from a line, respecting quoted strings.

    Returns the line with the comment removed.
    """
    in_quote: str | None = None
    escape = False

    for i, ch in enumerate(line):
        if escape:
            escape = False
            continue
        if ch == "\\" and in_quote == '"':
            escape = True
            continue
        if ch in ('"', "'") and in_quote is None:
            in_quote = ch
            continue
        if ch == in_quote:
            in_quote = None
            continue
        if ch == "#" and in_quote is None:
            return line[:i]

    return line
