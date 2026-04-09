"""Tests for the .snap file parser."""

import pytest

from vsnap.errors import ParseError
from vsnap.parser import Directive, parse


class TestBasicParsing:
    def test_empty_source(self):
        assert parse("") == []

    def test_blank_lines_and_comments(self):
        source = """
        # comment
        
        # another comment
        """
        assert parse(source) == []

    def test_simple_directive(self):
        result = parse("runtime node22")
        assert len(result) == 1
        assert result[0].name == "runtime"
        assert result[0].args == ["node22"]
        assert result[0].block is None
        assert result[0].heredoc is None
        assert result[0].line == 1

    def test_directive_with_multiple_args(self):
        result = parse("install git jq curl")
        assert len(result) == 1
        assert result[0].name == "install"
        assert result[0].args == ["git", "jq", "curl"]

    def test_multiple_directives(self):
        source = """runtime node22
install git jq
run "npm install"
"""
        result = parse(source)
        assert len(result) == 3
        assert result[0].name == "runtime"
        assert result[1].name == "install"
        assert result[2].name == "run"

    def test_line_numbers(self):
        source = """# comment
runtime node22

install git
"""
        result = parse(source)
        assert result[0].line == 2
        assert result[1].line == 4


class TestQuoting:
    def test_double_quoted_arg(self):
        result = parse('run "npm install"')
        assert result[0].args == ["npm install"]

    def test_single_quoted_arg(self):
        result = parse("run 'npm install'")
        assert result[0].args == ["npm install"]

    def test_quoted_with_spaces(self):
        result = parse('run "echo hello world"')
        assert result[0].args == ["echo hello world"]

    def test_escape_newline(self):
        result = parse('script "echo hello\\necho world"')
        assert result[0].args == ["echo hello\necho world"]

    def test_escape_tab(self):
        result = parse('script "col1\\tcol2"')
        assert result[0].args == ["col1\tcol2"]

    def test_escape_backslash(self):
        result = parse('run "echo \\\\"')
        assert result[0].args == ["echo \\"]

    def test_escape_quote(self):
        result = parse('run "echo \\"hello\\""')
        assert result[0].args == ['echo "hello"']

    def test_mixed_quoted_and_bare(self):
        result = parse('env NODE_ENV "production value"')
        assert result[0].args == ["NODE_ENV", "production value"]


class TestComments:
    def test_inline_comment(self):
        result = parse("runtime node22 # this is a comment")
        assert result[0].name == "runtime"
        assert result[0].args == ["node22"]

    def test_comment_respects_quotes(self):
        result = parse('run "echo # not a comment"')
        assert result[0].args == ["echo # not a comment"]

    def test_comment_only_line(self):
        result = parse("# just a comment")
        assert result == []


class TestBlocks:
    def test_simple_block(self):
        source = """runtime node22 {
    vcpus 2
    timeout 300000
}"""
        result = parse(source)
        assert len(result) == 1
        d = result[0]
        assert d.name == "runtime"
        assert d.args == ["node22"]
        assert d.block is not None
        assert len(d.block) == 2
        assert d.block[0].name == "vcpus"
        assert d.block[0].args == ["2"]
        assert d.block[1].name == "timeout"
        assert d.block[1].args == ["300000"]

    def test_nested_block(self):
        source = """runtime node22 {
    network {
        allow example.com api.github.com
        subnet_deny 10.0.0.0/8
    }
}"""
        result = parse(source)
        d = result[0]
        assert d.block is not None
        net = d.block[0]
        assert net.name == "network"
        assert net.block is not None
        assert len(net.block) == 2
        assert net.block[0].name == "allow"
        assert net.block[0].args == ["example.com", "api.github.com"]

    def test_empty_block(self):
        source = """runtime node22 {
}"""
        result = parse(source)
        assert result[0].block is not None
        assert len(result[0].block) == 0

    def test_unclosed_block_error(self):
        source = """runtime node22 {
    vcpus 2
"""
        with pytest.raises(ParseError, match="unclosed block"):
            parse(source)

    def test_block_with_comments(self):
        source = """runtime node22 {
    # a comment
    vcpus 2
    # another comment
}"""
        result = parse(source)
        assert len(result[0].block) == 1
        assert result[0].block[0].name == "vcpus"


class TestContentBlocks:
    def test_run_content_block(self):
        source = """run {
    npm install
    npm run build
    npm prune --production
}"""
        result = parse(source)
        d = result[0]
        assert d.name == "run"
        assert d.args == []
        assert d.body is not None
        assert d.body == ["npm install", "npm run build", "npm prune --production"]
        assert d.block is None

    def test_run_with_arg_is_option_block(self):
        source = """run "npm install" {
    sudo
}"""
        result = parse(source)
        d = result[0]
        assert d.name == "run"
        assert d.args == ["npm install"]
        assert d.block is not None
        assert d.body is None
        assert len(d.block) == 1
        assert d.block[0].name == "sudo"

    def test_run_content_block_skips_blank_lines(self):
        source = """run {

    npm install

    npm run build

}"""
        result = parse(source)
        assert result[0].body == ["npm install", "npm run build"]


class TestHeredocs:
    def test_basic_heredoc(self):
        source = """file /path <<EOF
hello world
second line
EOF"""
        result = parse(source)
        d = result[0]
        assert d.name == "file"
        assert d.args == ["/path"]
        assert d.heredoc == "hello world\nsecond line"

    def test_heredoc_custom_marker(self):
        source = """file /path <<JSON
{"key": "value"}
JSON"""
        result = parse(source)
        assert result[0].heredoc == '{"key": "value"}'

    def test_heredoc_preserves_indentation(self):
        source = """script <<SCRIPT
if [ -f /etc/config ]; then
    echo "found"
fi
SCRIPT"""
        result = parse(source)
        assert "    echo" in result[0].heredoc

    def test_heredoc_empty_marker_error(self):
        with pytest.raises(ParseError, match="heredoc marker cannot be empty"):
            parse("file /path <<")

    def test_unclosed_heredoc_error(self):
        source = """file /path <<EOF
hello world
"""
        with pytest.raises(ParseError, match="unclosed heredoc"):
            parse(source)

    def test_heredoc_empty_content(self):
        source = """file /path <<EOF
EOF"""
        result = parse(source)
        assert result[0].heredoc == ""

    def test_directive_after_heredoc(self):
        source = """file /path <<EOF
content
EOF
run "echo done"
"""
        result = parse(source)
        assert len(result) == 2
        assert result[0].name == "file"
        assert result[0].heredoc == "content"
        assert result[1].name == "run"

    def test_heredoc_with_block_after_terminator(self):
        source = """script <<EOF
import sys
print(sys.version)
EOF {
    shell python3
    sudo
}"""
        result = parse(source)
        d = result[0]
        assert d.name == "script"
        assert d.heredoc == "import sys\nprint(sys.version)"
        assert d.block is not None
        assert len(d.block) == 2
        assert d.block[0].name == "shell"
        assert d.block[0].args == ["python3"]
        assert d.block[1].name == "sudo"

    def test_heredoc_with_block_on_separate_line(self):
        source = """file /etc/config.json <<EOF
{"port": 3000}
EOF
{
    mode 0755
}"""
        result = parse(source)
        d = result[0]
        assert d.heredoc == '{"port": 3000}'
        assert d.block is not None
        assert len(d.block) == 1
        assert d.block[0].name == "mode"
        assert d.block[0].args == ["0755"]

    def test_heredoc_with_block_then_more_directives(self):
        source = """script <<SCRIPT
echo hello
SCRIPT {
    shell sh
}
run "echo done"
"""
        result = parse(source)
        assert len(result) == 2
        assert result[0].heredoc == "echo hello"
        assert result[0].block is not None
        assert result[0].block[0].name == "shell"
        assert result[1].name == "run"

    def test_heredoc_without_block_still_works(self):
        """Ensure plain heredocs without trailing block are not broken."""
        source = """file /path <<EOF
content
EOF
run "next"
"""
        result = parse(source)
        assert len(result) == 2
        assert result[0].heredoc == "content"
        assert result[0].block is None
        assert result[1].name == "run"


class TestFilenameTracking:
    def test_filename_on_directives(self):
        result = parse("runtime node22", filename="test.snap")
        assert result[0].filename == "test.snap"

    def test_filename_on_block_children(self):
        source = """runtime node22 {
    vcpus 2
}"""
        result = parse(source, filename="my.snap")
        assert result[0].filename == "my.snap"
        assert result[0].block[0].filename == "my.snap"

    def test_default_filename(self):
        result = parse("runtime node22")
        assert result[0].filename == "<snap>"
