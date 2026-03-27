# vsnap

A Starlark DSL and CLI for building Vercel Sandbox snapshots.

`.snap` files are [Starlark](https://github.com/bazelbuild/starlark) scripts with injected DSL functions for configuring and building sandbox images. Starlark is a restricted Python dialect -- you get variables, functions, loops, conditionals, and string operations, but no imports, no I/O, and no side effects outside the DSL.

## Installation

```bash
uv add vsnap
# or: pip install vsnap
```

Requires Python 3.10+ and a Vercel project with sandbox access.

## Quick Start

Create a `.snap` file:

```python
# my-app.snap
source("node22",
    env={"NODE_ENV": "development"},
    ports=[3000],
)

cwd("/vercel/sandbox/my-app")
package("install", ["git", "jq"])
run("npm install")
run("npm run build", env={"NODE_ENV": "production"})
```

Build a snapshot:

```bash
vsnap build my-app.snap
```

The CLI auto-loads `.env.local` for Vercel OIDC credentials. Run `vercel env pull .env.local` once to set up.

## CLI

```bash
vsnap build <file.snap>                    # Build and snapshot (streams output by default)
vsnap build <file.snap> -q                 # Quiet mode (suppress streaming output)
vsnap build <file.snap> --dry-run          # Parse and validate only, print the build plan
vsnap build <file.snap> --dry-run --output json  # Machine-readable build plan
vsnap build <file.snap> --output json      # JSON build result (agent-friendly)
vsnap build <file.snap> --env KEY=VALUE    # Extra env vars (repeatable)
vsnap build <file.snap> --token <token>    # Vercel API token (overrides .env.local)
```

## DSL Reference

### `source()` -- Configure the sandbox

Every `.snap` file starts with a `source()` call that defines where the sandbox comes from and its creation-time settings.

```python
# From a runtime image
source("node22")
source("node22", timeout=600000, vcpus=4)
source("node22",
    env={"NODE_ENV": "development"},
    ports=[3000, 9229],
    network_policy="allow-all",
)

# From an existing snapshot
source("snapshot", snapshot_id="snap_abc123")
source("snapshot", snapshot_id="snap_abc123", runtime="node22", vcpus=2)

# From a git repo
source("git",
    url="https://github.com/user/repo.git",
    runtime="node22",
    depth=1,
    revision="main",
)

# From a tarball
source("tarball", url="https://example.com/archive.tar.gz", runtime="node22")
```

**Parameters:**

| Parameter | Type | Description |
|---|---|---|
| First arg | `str` | Runtime name (`"node22"`, `"node24"`, `"python3.13"`) or source type (`"snapshot"`, `"git"`, `"tarball"`) |
| `timeout` | `int` | Sandbox lifetime in ms (default: 30 min). Safety net only -- sandbox is stopped when build completes. |
| `vcpus` | `int` | Number of vCPUs |
| `env` | `dict` | Environment variables for sandbox creation |
| `ports` | `list[int]` | Ports to expose |
| `network_policy` | `str` or `dict` | `"allow-all"`, `"deny-all"`, or `{"allow": [...], "subnet_deny": [...]}` |
| `snapshot_id` | `str` | Snapshot ID (for `"snapshot"` source) |
| `url` | `str` | Repository/archive URL (for `"git"` and `"tarball"` sources) |
| `runtime` | `str` | Runtime override (for `"snapshot"`, `"git"`, `"tarball"` sources) |
| `depth` | `int` | Git clone depth |
| `revision` | `str` | Git branch/tag/commit |

### `run()` -- Execute a shell command

```python
run("npm install")
run("npm run build", env={"NODE_ENV": "production"})
run("systemctl start nginx", sudo=True)
run("ls /tmp", cwd="/tmp")
run("make install", sudo=True, cwd="/opt/build", env={"CC": "gcc"})
```

| Parameter | Type | Default | Description |
|---|---|---|---|
| First arg | `str` | required | Shell command to run |
| `sudo` | `bool` | `False` | Run with sudo |
| `cwd` | `str` | global cwd | Working directory override (this command only) |
| `env` | `dict` | `None` | Per-command env vars (merged with source env) |

### `script()` -- Execute a multi-line script

```python
# Inline script
script("""
set -e
curl -fsSL https://example.com/install.sh | bash
ln -sf /usr/local/lib/tool /usr/local/bin/tool
""", sudo=True)

# From a local file
script(src="./scripts/setup.sh", sudo=True)

# Different shell
script("import sys; print(sys.version)", shell="python3")
```

| Parameter | Type | Default | Description |
|---|---|---|---|
| First arg | `str` | | Inline script content (mutually exclusive with `src`) |
| `src` | `str` | | Local script file path, relative to `.snap` file |
| `sudo` | `bool` | `False` | Run with sudo |
| `shell` | `str` | `"bash"` | Shell interpreter (`"bash"`, `"sh"`, `"python3"`, etc.) |
| `cwd` | `str` | global cwd | Working directory override |
| `env` | `dict` | `None` | Per-script env vars |

### `package()` -- Install/update/remove system packages

```python
package("install", ["git", "curl", "jq"])
package("update", ["curl"])
package("remove", ["nano"])
```

Uses `dnf` on Amazon Linux 2023 (the sandbox OS). Runs with sudo automatically.

### `copy()` -- Upload local files into the sandbox

```python
copy("./assets/config.json", dest="/vercel/share/config.json")
copy("./scripts/start.sh", dest="/usr/local/bin/start.sh", mode=0o755)
copy("./assets/config/", dest="/vercel/share/.config/")  # recursive directory copy
```

| Parameter | Type | Default | Description |
|---|---|---|---|
| First arg | `str` | required | Local file/directory path, relative to `.snap` file |
| `dest` | `str` | required | Destination path in sandbox |
| `mode` | `int` | `None` | File permissions (e.g., `0o755`). `None` = don't change. |

### `file()` -- Write inline content to a file

```python
file("/etc/config.json", content='{"port": 3000}')
file("/usr/local/bin/start.sh", content="#!/bin/bash\nexec node server.js", mode=0o755)
```

### `download()` -- Download a remote file

```python
download("https://example.com/tool.tar.gz", dest="/usr/local/bin", extract=True)
download("https://example.com/file.bin", dest="/opt/file.bin", checksum="sha256:abc123...")
```

| Parameter | Type | Default | Description |
|---|---|---|---|
| First arg | `str` | required | URL to download |
| `dest` | `str` | required | Destination path in sandbox |
| `extract` | `bool` | `False` | Extract archive (tar/zip) after download |
| `checksum` | `str` | `None` | Verify checksum in `"algorithm:hash"` format |

### `cwd()` -- Set the working directory

```python
cwd("/vercel/sandbox/my-app")   # creates directory implicitly
run("npm install")              # runs in /vercel/sandbox/my-app
run("ls", cwd="/tmp")           # one-off override, global cwd unchanged
run("npm run build")            # still in /vercel/sandbox/my-app
```

### `mkdir()` -- Create a directory

```python
mkdir("/vercel/sandbox/my-app/src")
```

Uses the SDK's `mk_dir()` -- a single API call, no shell spawn.

### `env()` -- Persist an environment variable

```python
env("CUSTOM_VAR", "value")
```

Writes to `/etc/environment` so the variable survives snapshot restore. This is different from `source(env=...)` which sets creation-time env vars that are not persisted in the snapshot.

## Loading Libraries

`.snap` files can import functions and variables from other `.snap` files using Starlark's `load()` statement.

### Library files

Library files contain only function and variable definitions. Top-level DSL calls (`run()`, `package()`, `source()`, etc.) are not allowed and will error at load time.

```python
# lib/tools.snap
STANDARD_PACKAGES = ["git", "curl", "jq", "vim"]

def install_tool(name, url):
    """Download and install a tool binary."""
    download(url, dest="/usr/local/bin/" + name, extract=True)
    run("chmod +x /usr/local/bin/" + name)

def setup_node_project(path):
    """Set up a Node.js project directory."""
    cwd(path)
    run("npm install")
    run("npm run build")
```

### Importing from libraries

```python
# my-app.snap
load("./lib/tools.snap", "install_tool", "STANDARD_PACKAGES", "setup_node_project")

source("node22")
package("install", STANDARD_PACKAGES)
install_tool("gh", "https://github.com/cli/cli/releases/download/v2.67.0/gh_2.67.0_linux_amd64.tar.gz")
setup_node_project("/vercel/sandbox/my-app")
```

### Recursive loading

Libraries can load other libraries:

```python
# lib/base.snap
BASE_PACKAGES = ["git", "curl"]

# lib/extended.snap
load("./base.snap", "BASE_PACKAGES")
EXTENDED_PACKAGES = BASE_PACKAGES + ["jq", "vim", "tree"]

# my-app.snap
load("./lib/extended.snap", "EXTENDED_PACKAGES")
source("node22")
package("install", EXTENDED_PACKAGES)
```

Circular loads are detected and reported with the full dependency chain.

### Rules

- Library files may only contain function definitions (`def`) and variable assignments
- Top-level DSL calls in libraries will error: `"library file has top-level DSL calls"`
- Load paths are relative to the file containing the `load()` statement
- `load()` statements must be at the top of the file, before any other code
- Starlark's `print()` writes to stderr and can be used for debugging in both libraries and main files

## Starlark Features

Since `.snap` files are Starlark, you get:

```python
# Variables
deps = ["git", "curl", "jq"]
package("install", deps)

# String operations
version = "1.3.8"
run("npm install -g bun@" + version)

# Lists and loops
services = ["redis", "nginx"]
for svc in services:
    run("sudo systemctl enable " + svc)

# Conditionals
debug = True
if debug:
    env("DEBUG", "1")
    run("echo 'Debug mode enabled'")

# Functions
def install_from_github(name, org, version):
    url = "https://github.com/" + org + "/" + name + "/releases/download/v" + version
    download(url + "/" + name + "_" + version + "_linux_amd64.tar.gz",
        dest="/usr/local/bin",
        extract=True,
    )

install_from_github("gh", "cli/cli", "2.67.0")

# print() for debugging (writes to stderr)
print("Current packages: " + str(deps))
```

Starlark does **not** support: `import`, `class`, `open()`, `os`, `sys`, or any I/O. This is by design -- `.snap` files are hermetic build recipes.
