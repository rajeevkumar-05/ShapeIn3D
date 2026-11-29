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

## MCP servers

- **Context7:** before writing code that uses three.js, the Python standard library, Pydantic or Trimesh, look up their docs.
- **Fetch:** read official spec pages for the real sizes of items not in `catalogue/`.
- **thingfinder:** look up existing printable designs of the same kind of object for typical sizes, common features and known problems.
