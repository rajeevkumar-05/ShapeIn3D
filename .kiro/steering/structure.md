---
inclusion: always
---

# Structure

- `packages/shapein3d-sdk/src/shapein3d/`: the existing modules (`geometry`, `compiler`, `executor`, `verification`, `exporters`, `instructions`, `workflows` and the rest) are **FROZEN**. All new part-design code goes into one new module, `shapein3d.parts`, built on top of them through specs.
- `packs/OB<n>_<name>/`: one object per folder, using the next free number (`OB1_pen_holder`, `OB2_phone_case`, ...). Each holds:
  - `design.json`;
  - `answers.json`: the interview's answers with their sources;
  - `notes.md`: references, with link and licence.

  After a check it also holds `report.txt`, `part.stl` (or `part_NOT_OK.stl`) and `preview.html`.
- `catalogue/<KIND><n>_<name>.json`: checked component sizes, each with its source (PH = phones, BD = boards, EV = everyday items, ...).
- `my_apps/<App>/`: one folder per app: `main.py` (a Python standard-library server), one web page with three.js, and `Assets/`. Apps call `shapein3d.parts` (load a design, check it, export it) and never build geometry themselves.
- `tests/`: offline checks.

## Naming rule

Code, comments, docs, specs and commit messages name no AI vendor, model or coding assistant. The only tools named are Kiro and the MCP servers listed in `tech.md`.
