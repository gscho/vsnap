"""Print the current version from pyproject.toml."""

import re
from pathlib import Path

pyproject = Path(__file__).resolve().parent.parent / "pyproject.toml"
match = re.search(r'^version\s*=\s*"(.+?)"', pyproject.read_text(), re.MULTILINE)
if not match:
    raise SystemExit("Could not find version in pyproject.toml")
print(match.group(1))
