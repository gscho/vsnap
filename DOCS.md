# vsnap DSL Reference

## Source Directives

Every `.snap` file starts with a source directive that defines where the sandbox comes from. Exactly one is required.

### `runtime` -- From a runtime image

```
runtime node22

runtime node22 {
    vcpus 2
    timeout 600000
    env NODE_ENV=production
    env CI=true
    expose 3000 9229
    network allow-all
}
```

Valid runtimes: `node22`, `node24`, `python3.13`

### `snapshot` -- From an existing snapshot

```
snapshot snap_abc123

snapshot snap_abc123 {
    runtime node22
    vcpus 2
}
```

### `git` -- From a git repository

```
git https://github.com/user/repo.git {
    runtime node22
    depth 1
    revision main
}

# With authentication from environment variables
git ${REPO_URL} {
    runtime node22
    username ${GIT_USER}
    password ${GIT_TOKEN}
}
```

### `tarball` -- From an archive

```
tarball https://example.com/archive.tar.gz {
    runtime node22
}
```

### Source block sub-directives

| Sub-directive | Description |
|---|---|
| `vcpus <n>` | Number of vCPUs |
| `timeout <ms>` | Sandbox lifetime in ms (default: 30 min) |
| `env KEY=VALUE` | Creation-time environment variable (repeatable) |
| `expose <port> [<port> ...]` | Ports to expose |
| `network allow-all \| deny-all` | Network policy |
| `network { allow ...; subnet_allow ...; subnet_deny ... }` | Custom network policy |
| `runtime <name>` | Runtime override (snapshot/git/tarball only) |
| `depth <n>` | Git clone depth (git only) |
| `revision <ref>` | Git branch/tag/commit (git only) |
| `username <str>` | Git auth username (git only) |
| `password <str>` | Git auth password (git only) |

## Step Directives

Steps execute in order, top to bottom. They appear after the source directive.

### `run` -- Execute a shell command

```
run "npm install"

run "systemctl start nginx" {
    sudo
}

run "npm run build" {
    env NODE_ENV=production
    cwd /opt/build
}
```

| Sub-directive | Description |
|---|---|
| `sudo` | Run with sudo |
| `cwd <path>` | Working directory override (this command only) |
| `env KEY=VALUE` | Per-command env var (repeatable) |

### `script` -- Execute a multi-line script

Use `script` when you need to run multiple commands as a single unit:

```
# From a local file
script ./scripts/setup.sh

# Inline (escape sequences in double quotes)
script "echo hello\necho world"

# Heredoc
script <<EOF
set -e
curl -fsSL https://example.com/install.sh | bash
ln -sf /usr/local/lib/tool /usr/local/bin/tool
EOF

# With options
script ./scripts/deploy.sh {
    sudo
    shell python3
    cwd /opt/build
    env CI=true
}
```

| Sub-directive | Description |
|---|---|
| `sudo` | Run with sudo |
| `shell <name>` | Shell interpreter (default: `bash`) |
| `cwd <path>` | Working directory override |
| `env KEY=VALUE` | Per-script env var (repeatable) |

### `install` / `remove` / `update` -- System packages

```
install git curl jq make
remove nano
update curl
```

Uses `dnf` on Amazon Linux 2023 (the sandbox OS). Runs with sudo automatically.

### `copy` -- Upload local files into the sandbox

```
copy ./assets/config.json /vercel/share/config.json
copy ./scripts/start.sh /usr/local/bin/start.sh {
    mode 0755
}
copy ./assets/config/ /vercel/share/.config/
```

Paths are relative to the `.snap` file's directory.

### `file` -- Write inline content to a file

```
file /etc/config.json '{"port": 3000}'

file /vercel/sandbox/config/app.json <<EOF
{
    "port": 3000,
    "debug": false
}
EOF

file /opt/script.sh "#!/bin/bash\nexec node server.js" {
    mode 0755
}
```

Default mode is `0644`.

### `download` -- Download a remote file

```
download https://example.com/tool.tar.gz {
    dest /usr/local/bin
    extract
    checksum sha256:abc123...
}

download https://example.com/config.json {
    dest /etc/app/config.json
}

# Authenticated download with headers
download https://private.example.com/asset.tar.gz {
    dest /usr/local/bin
    extract
    headers {
        Authorization "Bearer ${API_TOKEN}"
        X-Custom-Header "some-value"
    }
}
```

| Sub-directive | Description |
|---|---|
| `dest <path>` | Destination path in sandbox (required) |
| `extract` | Extract archive (tar/zip) after download |
| `checksum <algo>:<hash>` | Verify checksum |
| `headers { Name "value" }` | HTTP headers block (for authenticated downloads) |

### `workdir` -- Set the working directory

```
workdir /vercel/sandbox/my-app
run "npm install"               # runs in /vercel/sandbox/my-app
```

Creates the directory implicitly.

### `mkdir` -- Create a directory

```
mkdir /vercel/sandbox/my-app/src
```

### `env` -- Persist an environment variable

```
env CUSTOM_VAR=value
env NODE_ENV=production
```

Writes to `/etc/environment` so the variable survives snapshot restore. This is different from `env` inside a source block, which sets creation-time env vars.

## Environment Variable References

Any string value in a `.snap` file can reference host environment variables using `${VAR_NAME}` syntax. Variables are resolved at **build time** from the host environment (`os.environ`), which includes variables loaded from `.env.local`.

### Syntax

| Pattern | Result |
|---|---|
| `${VAR_NAME}` | Resolved from host environment; error if undefined |
| `$${VAR_NAME}` | Escape -- produces literal `${VAR_NAME}` |
| `$HOME`, `$1`, `$(cmd)` | Not matched -- passed through unchanged |

Only the `${...}` form (with braces) triggers resolution. Plain `$VAR` is never touched, so shell variables in `run` and `script` commands work naturally.

### Usage with Vercel project env vars

The recommended workflow is to use Vercel's project environment variables:

```bash
# Pull env vars for the target environment
vercel env pull .env.local                          # development (default)
vercel env pull --environment production .env.local # production

# Build the snapshot (secrets resolve from .env.local)
vsnap build my-app.snap
```

vsnap automatically loads `.env.local` at startup, making all variables available for `${...}` resolution.

### Examples

Authenticated downloads:

```
download https://private-registry.example.com/package.tar.gz {
    dest /usr/local/lib/package
    extract
    headers {
        Authorization "Bearer ${REGISTRY_TOKEN}"
    }
}
```

Git authentication:

```
git ${PRIVATE_REPO_URL} {
    runtime node22
    username ${GIT_USER}
    password ${GIT_TOKEN}
}
```

Dynamic configuration:

```
file /etc/app/config.json '{"api_key": "${API_KEY}", "env": "${DEPLOY_ENV}"}'
env DATABASE_URL=${DATABASE_URL}
```

### Plan output

`vsnap plan` shows raw `${...}` templates without resolving them. This is intentional -- it lets you inspect the build plan without exposing secrets:

```bash
vsnap plan my-app.snap
# Shows: Authorization: Bearer ${REGISTRY_TOKEN}
```

Resolution only happens during `vsnap build`, when the commands are actually executed.

## Syntax

`.snap` files use a Caddyfile-inspired syntax:

- **One directive per line.** Each line starts with a directive name followed by arguments.
- **Bare words.** No quotes needed for simple values. Use double or single quotes for values with spaces.
- **Blocks.** Use `{ }` for sub-directives (options).
- **Heredocs.** Use `<<MARKER ... MARKER` for multi-line file content and scripts.
- **Comments.** `#` to end of line.
- **Booleans by presence.** `sudo` means true. Absence means false.
- **Variable references.** `${VAR_NAME}` resolves from host environment at build time.

### Quoting

```
run "echo hello world"          # double quotes for spaces
run 'echo hello world'          # single quotes also work
run "echo \"quoted\""           # escape quotes in double-quoted strings
script "line1\nline2"           # \n = newline, \t = tab, \\ = backslash
install git jq                  # bare words when no spaces needed
```

### Escape sequences (double quotes only)

| Escape | Result |
|---|---|
| `\n` | Newline |
| `\t` | Tab |
| `\\` | Backslash |
| `\"` | Double quote |
