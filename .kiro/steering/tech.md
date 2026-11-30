---
inclusion: always
---

# Tech

Python 3.12 or later. Install from the repository root:

```powershell
python -m venv .venv
.venv\Scripts\python.exe -m pip install -e "packages/shapein3d-sdk[geometry-mesh]"
```

On macOS and Linux, use `.venv/bin/python`.

## Commands

These exist once the `shapein3d.parts` specs are built.

| Command | What it does |
|---|---|
| `python -m shapein3d.parts blocks` | Lists the building blocks and rules. |
| `python -m shapein3d.parts check <folder>` | Builds and checks a design. Exit code 0 means it passes every check. |

## Running commands

On this machine the foreground shell hangs. Always run commands as background processes with their output in a log file under `.venv\_logs\`, then read the log. End the log with the exit code so you can tell when the command has finished:

```powershell
New-Item -ItemType Directory -Force .venv\_logs | Out-Null
git status 2>&1 | ForEach-Object { "$_" } | Out-File -Encoding utf8 .venv\_logs\git_status.log
"exit $LASTEXITCODE" | Out-File -Encoding utf8 -Append .venv\_logs\git_status.log
```

## MCP servers

- **Context7:** before writing code that uses three.js, the Python standard library, Pydantic or Trimesh, look up their docs.
- **Fetch:** read official spec pages for the real sizes of items not in `catalogue/`.
- **thingfinder:** look up existing printable designs of the same kind of object for typical sizes, common features and known problems.
