# vsnap

Build Vercel Sandbox snapshots from declarative `.snap` files.

`.snap` files are declarative build recipes -- like a Dockerfile, but for Vercel Sandbox environments. Each directive is a single line that says what to do: install packages, run commands, copy files, write configs. No programming language, no boilerplate. Just a clean, sequential recipe.

## Installation

```bash
pip install vsnap
```

Requires Python 3.10+ and a Vercel project with sandbox access.

## Quick Start

Create a `.snap` file:

```
# my-app.snap
runtime node22 {
    env NODE_ENV=development
    expose 3000
}

workdir /vercel/sandbox/my-app

install git jq

run "npm install"
run "npm run build"
```

Build a snapshot:

```bash
vsnap build my-app.snap
```

The CLI auto-loads `.env.local` for Vercel OIDC credentials. Run `vercel env pull .env.local` once to set up.

## CLI

```bash
vsnap plan <file.snap>                     # Parse and validate, print the build plan
vsnap plan <file.snap> --output json       # Machine-readable build plan
vsnap plan <file.snap> --env KEY=VALUE     # Extra env vars in the plan (repeatable)
vsnap build <file.snap>                    # Build and snapshot (streams output by default)
vsnap build <file.snap> -q                 # Quiet mode (suppress streaming output)
vsnap build <file.snap> --output json      # JSON build result (agent-friendly)
vsnap build <file.snap> --env KEY=VALUE    # Extra env vars (repeatable)
vsnap build <file.snap> --token <token>    # Vercel API token (overrides .env.local)
```

## Documentation

For the full DSL reference and syntax guide, see [DOCS.md](DOCS.md).
