# Design: BenchKeeper (App 2)

## Overview

BenchKeeper is a local web app in `my_apps/BenchKeeper/` for a small business. A Python standard-library server
on `127.0.0.1:8750` keeps the business's settings, its Parts_Shelf (`shelf.json`), its Print_Log (`print_log.csv`)
and its Packs: Tool_Packs in `tools/TL<n>_<name>/` and Part_Packs in `parts/PT<n>_<name>/`. One web page with
three.js 0.160.0 shows a Dashboard, the Tools, the Parts shelf, the Print log and the Settings, and an Object_View for
each Pack with its 3D view, the 9 checks, its History, a Cost_Estimate and the print actions. A Chat_Bridge in the
same server runs one `kiro-cli acp --agent-engine v3` process, as Mold & Magic does, with the Workshop_Allow_List.
Two committed, read-only Example_Packs in `my_apps/BenchKeeper/examples/` (a drilling guide and a knob or clip) show
what BenchKeeper makes; "Make my own copy" turns one into an ordinary Pack (D14, Req 21).

The roles stay as `requirements.md` sets them. Kiro writes each Pack's `design.json` and answers. BenchKeeper
creates Pack folders, prepares messages for Kiro, runs the Check_Command when a design changes (D3), keeps the
shelf, stock, log, History and approvals, works out costs and starts a Slicer. The SDK builds and checks; the
BenchKeeper imports only `shapein3d.parts` public names and `shapein3d.geometry.measure_mesh`.

BenchKeeper is a separate product. It has no code in common with `my_apps/MoldAndMagic/` at run time: the modules it
needs from Mold & Magic's design (`.kiro/specs/app-01-studio/design.md`) are written again in `my_apps/BenchKeeper/` under
`workshop_*` names, each with the adaptations listed in [Modules copied from Mold & Magic's design](#modules-copied-from-the-studios-design).
Nothing is imported or read from `my_apps/MoldAndMagic/` (Req 16.2).

### What changes

| Kind | Files |
|---|---|
| Added | `my_apps/BenchKeeper/`: `main.py`, the `workshop_*.py` helper modules, `workshop.html`, `Assets/` (`workshop.js`, `workshop-chat.js`, `workshop-view3d.js`, `workshop.css`, `favicon.svg`, `printers.json`, `materials.json`), `tests/` (`conftest.py`, `test_workshop_*.py`, `chat_stand_in.py`, `chat_scenarios/*.json`, `requirements.txt`), `examples/` (`tools/TL1_<name>/`, `parts/PT1_<name>/`, each a full checked Pack, and `example_shelf.json`), `README.md`, `tools/.gitkeep`, `parts/.gitkeep`; possibly `catalogue/<KIND><n>_<name>.json` entries for sizes of the Example_Packs read from an official spec page (Req 21.2) |
| Changed | Root `README.md` (a "BenchKeeper (App 2)" section and its Contents entry), `.gitignore` (the D2 lines) |
| Written at run time | `my_apps/BenchKeeper/workshop.json`, `shelf.json`, `print_log.csv`, `photos/`, `state.json`, new Pack folders with their `answers.json` and `notes.md`, each Pack's `history/`; `.venv/_logs/workshop.log`, `.venv/_logs/workshop-check-<pack>.log`; by Kiro through the chat, `design.json` and answers inside existing Packs and entries in `catalogue/` (D13) |
| Unchanged | Everything under `packages/shapein3d-sdk/` and `my_apps/MoldAndMagic/`, `packs/`, `.kiro/` (hooks, steering, settings), `.github/`; existing `catalogue/` entries |

### Research findings

From the repository (2026-12-01):

- **SDK public names.** `shapein3d.parts.__all__` is `BLOCKS`, `BlockField`, `BlockInfo`, `BuildResult`,
  `CheckReport`, `Design`, `DesignError`, `Finding`, `Problem`, `ProblemCode`, `RULES`, `RuleField`, `RuleInfo`,
  `build_design`, `check_design` and `load_design`. BenchKeeper uses `load_design`, `build_design`, `DesignError`,
  `RULES` and, for annotations, `Design`, `BuildResult` and `Problem`, plus `shapein3d.geometry.measure_mesh`. It does
  not call `check_design`: the Check_Command writes the files the Print_Gate needs, so one path decides "passes".
- **Check_Command.** `python -m shapein3d.parts check <folder>` writes `report.txt`, `part.stl` or `part_NOT_OK.stl`
  and `preview.html` into the folder and exits 0, 1 or 2 (module docstring of `shapein3d.parts`). The command works
  on any folder, so a Pack under `my_apps/BenchKeeper/` checks the same way as one under `packs/`.
- **Pack answers format.** `packs/OB2_galaxy_a36_test_frame/answers.json` is `{"object": <title>, "answers": [{"stage",
  "question", "answer", "source"}]}`, where `answer` is a string or an object (for example `{"shape": "box", "size":
  [...]}`). BenchKeeper writes the same shape, so Kiro's interview and the copied Approve logic read it unchanged.
- **Catalogue entries** hold `id`, `kind`, `label`, `shape` (`box` with `size` or `cylinder` with `diameter` and
  `height`), `source` and `checked` (for example `EV1_aa_battery.json`: cylinder 14.5 x 50.5 mm). The Make a tool
  form reads these fields to fill a Workpiece.
- **`.gitignore`** ignores `.venv/`, `*.log` and `*.tmp` already, and nothing under `my_apps/`.
- **The hook and the pack test.** As `requirements.md` records, `auto-check-design.json` and `tests/test_packs.py`
  reach only `packs/`, so BenchKeeper Packs are checked by BenchKeeper itself (D3), and the two Example_Packs are
  re-checked only by the Workshop_Tests (Req 19.14).
- **Catalogue hooks.** `.kiro/hooks/catalogue-entry-guard.json` and `catalogue-entry-guard-created.json` run
  `tests/test_catalogue.py` when a `catalogue/*.json` entry is saved or created. A write the Chat_Bridge allows into
  `catalogue/` is therefore checked by those hooks; BenchKeeper adds no check of its own and changes no hook (D13,
  Req 18.15).
- **File times after a checkout.** Git keeps no file times, so a committed `report.txt` may look older than its
  `design.json`. BenchKeeper decides an Example_Pack's state from its committed Report and its own `build_design`
  result, never from file times, and never prints it (Req 21.9, D14).

From Mold & Magic's design (`.kiro/specs/app-01-studio/design.md`, its Research findings), reused here without new
probes: the Kiro_CLI's observed JSON-RPC shapes (signed-out error, `prompt`, `agent_message_chunk`, `turn_completion`
credits, `presetStores`, Autopilot `on` after `session/new`), the documented permission request fields, the start
times (8 s to more than 120 s), port binding on Windows (`SO_EXCLUSIVEADDRUSE`, `127.0.0.1` rather than `localhost`),
the three.js r160 notes (`camera.up` before `OrbitControls`, flat shading without normals), the slicer locations
with their sources, and Hypothesis 6.170.26 as a test-only tool.

From documentation:

- **CSV formula injection.** OWASP's [CSV Injection](https://owasp.org/www-community/attacks/CSV_Injection) page
  lists `=`, `+`, `-`, `@`, tab and carriage return as the leading characters a spreadsheet may treat as a formula,
  and recommends wrapping such a field in double quotes and putting a single quote in front of it, because quotes
  alone do not stop a spreadsheet from evaluating it. The Print_Log follows this, and its reader removes the added
  quote, so the round trip of Req 13.8 holds (see [Print_Log](#print_log)).
- **Image signatures.** A PNG starts with the 8 bytes `89 50 4E 47 0D 0A 1A 0A`
  ([PNG specification](https://www.w3.org/TR/png/#5PNG-file-signature)); a JPEG with `FF D8 FF`; a WebP is a RIFF file
  with `RIFF` at byte 0 and `WEBP` at byte 8 ([RFC 9649](https://www.rfc-editor.org/rfc/rfc9649)).
- **Python standard library** (`csv`, `http.server`, `os.replace`, `os.truncate`, `subprocess`): the Implementer
  looks them up with Context7 before writing the code (Req 20.5); no API beyond what Mold & Magic's design uses is
  needed, plus `csv.reader`/`csv.writer` and `os.truncate`.

Content from these sources was rephrased for compliance with licensing restrictions.

### Settled decisions

The person settled D1 to D15 and N1 to N10 of `requirements.md`. Each is kept in one place, so a later change touches
one module and its tests:

| Decision | Where it lives |
|---|---|
| D1 Port 8750 on 127.0.0.1 only; if taken, a Plain_Message and exit code 4, no other port | `workshop_launcher.PORT = 8750` |
| D2 Business and run-time files git-ignored; `examples/` committed | `.gitignore` block |
| D3 BenchKeeper runs the Check_Command 5 s after `design.json` changes with no Current_Report, once per design version; no new hook | `workshop_checker.AutoChecker` |
| D4 Every message names BenchKeeper Pack folder; `design-interview.md` unchanged | `workshop_messages` |
| D5 Safety flag on Shelf_Entries only, answered yes or no, typed name to clear, line in `notes.md` | `workshop_shelf.set_safety` |
| D6 Log and stock change only after "Printed" | `workshop_reprint` |
| D7 Every Reason, "broke" included, adds the quantity; Take one from stock lowers by 1; cap 10,000 | `workshop_reprint.record_reprint`, `workshop_shelf.take_one` |
| D8 Tool copied into an independent Part_Pack | `workshop_packs.copy_tool_to_part` |
| D9 Local calendar month | `workshop_dashboard.month_of(date, tz)` |
| D10 No printer: no Design it, Reprint or Open in slicer | `workshop_status.next_step` and `print_offer` |
| D11 Densities have sourced defaults; price per kg, machine cost per hour and grams per hour are "not set" until entered | `Assets/materials.json` (densities only) |
| D12 Own copy of the Printer_List | `Assets/printers.json` |
| D13 Kiro writes only inside existing Packs (not their check files or `history/`) and inside `catalogue/`; never `examples/`, BenchKeeper's own files or a new pack folder | `workshop_permissions.write_rule` |
| D14 Two committed, read-only Example_Packs and the Example_Shelf; Make my own copy | `workshop_examples` |
| D15 Test_Piece_Tip on every Tool_Pack | `workshop_status.pack_view` and the Object_View |

The settled safer choices N1 to N10:

| | Decision | Settled choice | Why |
|---|---|---|---|
| N1 | A Part_Pack with no Shelf_Entry (the entry was deleted, or the folder was made by hand) | Counted as blocked like a Safety_Critical part: "This part is not on the Parts shelf; add it to the shelf to print it." | Otherwise deleting a Safety_Critical entry would make its part printable without the typed confirmation of D5 |
| N2 | Formula-like Print_Log fields | A field starting with `=`, `+`, `-`, `@`, tab or carriage return, and every field already starting with `'`, is quoted and prefixed with one `'` (OWASP); the reader removes that one `'` | Quotes alone are still evaluated by spreadsheets; escaping values that already start with `'` keeps 13.7 and 13.8 both true |
| N3 | The auto-check (D3) | Runs once per design SHA-256, only when `design.json` loads, and waits while Kiro has an allowed check of that Pack in progress | No loop on a design that cannot be checked; no two checks of one folder at once from BenchKeeper's side |
| N4 | Printing a Part_Pack | Only through Reprint (with Download STL inside it); a Part_Pack has no bare Open in slicer | Every spare-part print reaches the Print_Log and the stock |
| N5 | A pending Reprint (dialog confirmed, Printed not yet clicked) | Kept in memory; a Server restart drops it and the person reprints or records nothing | No half-recorded state on disk |
| N6 | Stock above 10,000 after a Reprint | Refused before the Slicer starts | Keeps `shelf.json` within the ranges of Req 8.2, so it stays readable |
| N7 | Print_Log lines in another currency than the current one | Left out of the Monthly_Saving and counted as "in another currency" | Sums never mix currencies |
| N8 | Fix with Kiro on a Report longer than the 2,000-character message limit | Finding lines are added while they fit, then "and <n> more findings in report.txt" | The message stays sendable; Kiro can read the rest |
| N9 | Kiro creating a Pack folder from the chat | Refused: Kiro writes only into existing Pack folders (and `catalogue/`); BenchKeeper makes the folders (next free number), including the copies of Make my own copy | Keeps the numbering and the Shelf_Entry link in BenchKeeper's hands |
| N10 | No SessionStart hook, setup scripts or Live_Check for BenchKeeper | Left out; Mold & Magic's observations of the Kiro_CLI are reused, and the Chat_Stand_In tests the bridge | `requirements.md` asks for none of them |

## Architecture

### Processes and data flow

```mermaid
flowchart LR
    person([Person]) --> browser["Browser: workshop.html and three.js 0.160.0"]
    browser -- "GET every second; POST with Origin and token" --> app
    subgraph server["BenchKeeper server process, 127.0.0.1:8750"]
        app["WorkshopServer and WorkshopApp"] --> watcher["Watcher, every 0.5 s"]
        watcher --> history["HistoryKeeper"]
        watcher --> builds["BuildManager"]
        watcher --> checker["AutoChecker (D3)"]
        app --> ledger["Settings, Shelf, Print_Log, Reprint"]
        app --> costs["Cost_Estimate (pure)"]
        app --> approve["Approve"]
        app --> slicers["Slicer_Finder"]
        app --> bridge["Chat_Bridge and Workshop_Allow_List"]
    end
    builds -- "one at a time" --> worker["Worker: load_design, build_design, measure_mesh"]
    checker -- "argument list" --> check["python -m shapein3d.parts check <pack>"]
    bridge -- "JSON-RPC on stdin and stdout" --> cli["kiro-cli acp --agent-engine v3"]
    cli -- "after an allowed permission: writes design.json, runs the check" --> packs[("my_apps/BenchKeeper/tools/TL*, parts/PT*")]
    cli -- "after an allowed permission: writes an entry" --> catalogue[("catalogue/ (checked by the existing guard hooks)")]
    app --> examples["Examples (read-only)"]
    examples -- "reads; Make my own copy writes into tools/ or parts/" --> exdata[("my_apps/BenchKeeper/examples/")]
    check -- "report.txt, part.stl, preview.html" --> packs
    watcher -- "reads" --> packs
    ledger -- "workshop.json, shelf.json, print_log.csv, photos/" --> data[("my_apps/BenchKeeper/")]
    approve -- "answers.json, notes.md" --> packs
    slicers -- "part.stl" --> slicer([Slicer])
```

Threads in the server process are those of Mold & Magic's design (main, request threads, watcher, build manager, check
monitors, chat reader, chat stderr drain, chat writer, chat supervisor). The AutoChecker adds no thread: it runs
inside the watcher's loop and hands each check to a check monitor. The ledger (Settings_File, `shelf.json`, Print_Log) has one
lock, `LedgerLock`, held by every write to any of the three and by the Reprint record, so a stock change and a log
line are never interleaved with another write.

### Module layout

Flat files beside `main.py`, named `workshop_*.py`, so that with `my_apps/BenchKeeper` first on `sys.path` none can
shadow a standard-library module, the SDK or a Mold & Magic module of the same role.

| File | Holds | New or copied |
|---|---|---|
| `main.py` | Entry: Python version and `shapein3d.parts` check, restart with the `.venv` Python, then `workshop_launcher.main` | copied |
| `workshop_launcher.py` | Foreground run, reuse of a running BenchKeeper, `--stop`, `--no-browser`, console lines, Ctrl+C and window close | copied |
| `workshop_server.py` | `WorkshopServer` (exclusive bind of 8750), the request gate, the router, page, assets, photos, JSON errors | copied |
| `workshop_app.py` | `WorkshopApp`: one method per route, returning plain data; tests call it without HTTP | new |
| `workshop_paths.py` | `WorkshopPaths`, `is_pack_name`, `pack_kind`, `pack_dir`, `next_pack_name` | copied |
| `workshop_files.py` | Bounded reads, atomic writes, strict JSON, newline detection, two-file write with rollback | copied |
| `workshop_report.py` | `parse_report`, the Wording table and the 9-check marks | copied |
| `workshop_status.py` | `PackFacts` to `PackStatus`, Print_Gate, Print_Block, approval counting, `next_step` | copied |
| `workshop_watcher.py` | The look loop over both Pack folders and the three ledger files, snapshots, revision, events | copied |
| `workshop_history.py` | `HistoryKeeper` | copied |
| `workshop_builds.py`, `workshop_build_worker.py` | `BuildManager` and the worker; volume per Pack for costs | copied |
| `workshop_runner.py` | Child processes, flags per system, timeouts, logs | copied |
| `workshop_checker.py` | `AutoChecker`: when to run the Check_Command on a Pack (D3, N3) | new |
| `workshop_approve.py` | Approve: one `answers.json` entry and one `notes.md` line, both or neither | copied |
| `workshop_slicers.py` | Slicer_Finder and the start | copied |
| `workshop_settings.py` | Settings_File model, ranges, per-item save, Workshop_State, the Setup_Checklist | new |
| `workshop_shelf.py` | `shelf.json` model, add, edit, delete, take one, the safety flag | new |
| `workshop_printlog.py` | Print_Log read, append and rollback, the formula guard | new |
| `workshop_costs.py` | `estimate(...) -> CostEstimate` with every step and how it was worked out (pure) | new |
| `workshop_reprint.py` | Pending Reprints, Printed and Cancel, the both-or-neither record | new |
| `workshop_packs.py` | Creating Tool_Packs and Part_Packs, their first `answers.json` and `notes.md`, copying a tool into a Part_Pack | new |
| `workshop_messages.py` | Job_Message, the part message, Fix with Kiro, the typed message; length limit (pure) | new |
| `workshop_photos.py` | Photo type from its first bytes, saved name, removal | new |
| `workshop_dashboard.py` | Below_Stock order, recent log lines, tools made, Monthly_Saving (pure) | new |
| `workshop_examples.py` | The two Example_Packs and the Example_Shelf: finding, read-only view facts, Make my own copy (D14) | new |
| `workshop_kiro_cli.py`, `workshop_jsonrpc.py` | Kiro_CLI finder and JSON-RPC framing | copied |
| `workshop_permissions.py` | The Workshop_Allow_List: `decide(params, paths)` | copied |
| `workshop_saved_rules.py` | Saved_Permission_Rule finder | copied |
| `workshop_chat.py` | `ChatBridge`, Conversation, Turns, long-poll, send kinds and button modes | copied |
| `workshop.html`, `Assets/*` | The page and its scripts, styles, icon, Printer_List and material defaults | new (the 3D view and chat panel scripts are copied) |

### Modules copied from Mold & Magic's design

Each row names Mold & Magic's design section it follows and what changes. Anything not listed stays as that section
says, with "Mold & Magic" read as "BenchKeeper" in names, messages and log file names.

| BenchKeeper module | Mold & Magic design section | Adapted |
|---|---|---|
| `main.py` | "Restart with the `.venv` Python" | The setup message names the root README's install commands (`python -m venv .venv`, then `pip install -e "packages/shapein3d-sdk[geometry-mesh]"`) instead of `setup.bat`/`setup.sh` (Req 1.7); there is no `--hook` mode |
| `workshop_launcher.py` | "Start, single instance and stop", "Launcher" | One port, 8750 (D1): no port search. A bind failure asks `GET /api/identity`: `shapein3d-workshop` of this repository means reuse (open the page, exit 0, Req 1.2); `shapein3d-studio`, any other answer or none gives the port message of [Error Handling](#error-handling) and exit code 4 (Req 1.4). Modes: foreground (default), `--stop`, `--no-browser`; no `--background`, `--hook` or `--check-engine` |
| `workshop_server.py` | "Request gate", the CSP and headers | Host `127.0.0.1:8750` or `localhost:8750`; Pack segments match the BenchKeeper names; the `/api/examples/` routes (Req 2.3, 2.9); one extra route accepts a binary body up to 10 MB (the Photo upload, Req 2.6), every other body stays at most 64 KB JSON; `GET /api/photos/<name>` serves a Photo (Req 2.4) with `img-src 'self'` |
| `workshop_paths.py` | `studio_paths`, Property 1 | Pack names `^(TL|PT)[1-9][0-9]*_[a-z0-9_]+$`, at most 80 characters; `TL` resolves only directly inside the real `tools/`, `PT` only inside the real `parts/` (Req 2.3); `example_dir(name)` resolves only the two Example_Packs, directly inside the real `examples/tools/` or `examples/parts/`; `next_pack_name(kind, name)` |
| `workshop_files.py` | `studio_files`, Approve step 7 | The two-file write with rollback becomes a shared helper, used by Approve and by clearing the safety flag |
| `workshop_report.py` | "Report and the 9 checks" | Unchanged logic; the `fits_bed` dash says "Not checked: the design names no printer. Choose a printer and click Design it again." There is no Printer_File comparison: a design's printer is compared with the Workshop_Printers by bed and nozzle, and the row notes a mismatch with every saved printer |
| `workshop_status.py` | "Watcher and pack status" | Card states as Req 6.1 words them ("Being designed…" for Kiro_Working). The Print_Gate is Mold & Magic's; the Print_Block adds the shelf condition and never holds for an Example_Pack. `next_step` has BenchKeeper's 13 rows (Req 15.1). "Maybe earlier" (A2) is kept and also blocks printing |
| `workshop_watcher.py` | "Watcher and pack status" | Looks at `tools/` and `parts/` and at `workshop.json`, `shelf.json` and `print_log.csv` (their `stat` only, read again when changed); the revision rises on any of them (Req 4.7, 13.10). It feeds the AutoChecker. It never looks in `examples/`, so an Example_Pack gets no History and no check (Req 21.8) |
| `workshop_history.py` | "HistoryKeeper" | Unchanged |
| `workshop_builds.py`, `workshop_build_worker.py` | "BuildManager and worker" | The worker output adds `volume_cm3_total` (the sum when every part has a meaningful volume, otherwise null with the first part that has none); no engine check mode |
| `workshop_runner.py` | `studio_runner` | Log names `workshop-check-<pack>.log` |
| `workshop_approve.py` | "Approve" | The gate is the Print_Block; texts say "BenchKeeper" (Req 12.1). Entry: `"answer": "Approved in BenchKeeper: version 4, design 3f2a9c01b7de."`, `"source": "the person, BenchKeeper, <date>"` |
| `workshop_slicers.py` | "Slicer_Finder" | Unchanged locations and start. Used by Open in slicer (Tool_Packs) and by Reprint (Part_Packs, N4) |
| `workshop_kiro_cli.py` | "Kiro_CLI finder" | Unchanged |
| `workshop_jsonrpc.py` | "JSON-RPC framing" | Unchanged; `clientInfo.name` is `shapein3d-workshop` |
| `workshop_permissions.py` | "Permission_Allow_List" | The write rule (D13: existing Packs and `catalogue/`) and the check folder rule change, see [Workshop_Allow_List](#workshop_allow_list); the command forms, MCP rule, web rule, option choice and structured-fields-only reading are unchanged |
| `workshop_saved_rules.py` | "Saved_Permission_Rule finder" | The line reads "Kiro has saved permission rules BenchKeeper can't see" (Req 18.9) |
| `workshop_chat.py` | "Chat_Bridge", "Messages the Chat_Bridge sends and handles", "Closing chat" | Send kinds are `message`, `design_tool`, `design_part` and `fix` (texts from `workshop_messages`); the bridge tells the AutoChecker when it allowed a Check_Command (N3); the welcome-checklist coupling is gone |
| `Assets/workshop-view3d.js` | "The page", 3D view | Unchanged scene; the Workpiece and other components are see-through in BenchKeeper's component colour |
| `Assets/workshop-chat.js` | "The three buttons and the Chat_Panel" | The buttons are Design it, Fix with Kiro and Send; each shows "Sends it to Kiro in the chat panel", "Kiro is answering: press Stop first" or "Copies it for Kiro's chat" |

Not copied (Req 5.5, N10): the My objects gallery, photo-to-fit, Try an example (replaced by Open the example,
[Example_Packs](#example_packs)), Fix something broken, the repair
steering, the welcome checklist, the Copy_Helper picture, the Start_Hook, `setup.bat`/`setup.sh`, the Printer_File
(`my_printer.json`), Check it now (D3 replaces it) and the Live_Check harness.

### Start and stop

```mermaid
sequenceDiagram
    participant P as Person
    participant L as main.py
    participant S as Server
    participant B as Browser
    P->>L: start
    L->>L: bind 127.0.0.1:8750 (exclusive)
    alt bound
        L->>S: serve in this process; write state.json (port, pid, instance, token)
        S->>S: import shapein3d.parts, start the watcher and the Chat_Bridge
        L->>B: open http://127.0.0.1:8750/
    else port taken
        L->>S: GET /api/identity on 8750 (1.5 s)
        alt shapein3d-workshop of this repository
            L->>B: open its page, exit 0
        else Mold & Magic, another program or no answer
            L-->>P: "Port 8750 is in use by another program…", exit 4, no other port tried
        end
    end
```

Stopping (Ctrl+C, closing the console window, `main.py --stop`) follows Mold & Magic's "Stopping" and
[Closing chat](#chat_bridge): chat first (Req 18.10: `session/cancel`, close input, wait up to 10 s, end the process
tree), then the watcher, build worker, the AutoChecker's running checks (killed, so no half-written report is taken
for current: the next look sees a missing or older report), then exit with "BenchKeeper has stopped." The
console shows only "BenchKeeper is running at http://127.0.0.1:8750/" and "Keep this window open while you use
it. To stop BenchKeeper, press Ctrl+C or close this window." (Req 1.8).

### From a tool request to a print

```mermaid
sequenceDiagram
    participant P as Page
    participant W as BenchKeeper
    participant K as Kiro (chat or own window)
    participant F as tools/TL3_drill_guide
    P->>W: POST /api/tools (name, Job_Type, Workpiece, Clearance, printer, material)
    W->>F: create TL3_drill_guide with answers.json and notes.md
    P->>W: POST /api/chat/send {"kind": "design_tool", "pack": "TL3_drill_guide"} (or copy the Job_Message)
    W->>K: /design-interview In my_apps/BenchKeeper/tools/TL3_drill_guide/ …
    K->>F: writes design.json (allowed: inside the Tool_Pack)
    K->>F: runs the check (allowed) or the AutoChecker runs it after 5 s
    W->>W: watcher: new version, History, build, report
    P->>W: Approve, then Open in slicer or Download STL (Print_Block decided from disk)
```

A spare part goes the same way through a Part_Pack, and is printed only through Reprint (N4):

```mermaid
sequenceDiagram
    participant P as Page
    participant W as BenchKeeper
    participant S as Slicer
    P->>W: GET estimate (quantity, printer, material)
    P->>W: POST /api/reprints (pack, quantity, reason, printer, material, slicer)
    W->>W: Print_Block from disk; stock + quantity <= 10,000 (N6)
    alt a Slicer is chosen and found
        W->>S: start with part.stl
    else
        W-->>P: Download STL link for this Reprint
    end
    W-->>P: reprint id, offered = started or downloaded
    P->>W: POST /api/reprints/<id>/printed
    W->>W: LedgerLock: Print_Block again, append one log line, add quantity to stock (rollback on failure)
```

## Components and Interfaces

### Request gate and routes

The request gate is Mold & Magic's (Host, path characters, method, Sec-Fetch-Site, Origin, token, body, Pack name),
with the port 8750 and the Photo exception. Every response carries Mold & Magic's CSP and headers and no
`Access-Control-Allow-*` header (Req 2.2). Static files are `/` (`workshop.html`) and the start-time allow-list of
`Assets/` (Req 2.4). JSON errors are `{"error": {"code", "message"}}`, and the page shows only `message`.

| Method and path | Request | Success | Refusals |
|---|---|---|---|
| `GET /`, `GET /assets/<name>` | | the page, a file | 403 Host, 404 |
| `GET /api/identity` | | `{app: "shapein3d-workshop", repository, instance, pid, port}` | |
| `GET /api/overview` | `view`, `pack`, `since` | Overview: settings summary, setup state, packs, shelf, Dashboard, Next_Step_Line, events, revision | 400 `bad_query` |
| `GET /api/packs/<pack>` | `printer`, `material`, `quantity` (optional) | Pack view with status, checks, History, Cost_Estimate, offers | 404 |
| `GET /api/packs/<pack>/versions/<n>` | | Old version view | 404 |
| `GET /api/packs/<pack>/meshes/<sha256>` | | Meshes, or 202 while building | 404, 409 `cannot_show` |
| `GET /api/packs/<pack>/part.stl` | `reprint` (id; required for a Part_Pack, N4) | `model/stl` as `<pack>.stl`; with a Reprint id it marks that Reprint as offered | 409 `not_ready`, `safety_critical`, `not_on_shelf`, `use_reprint` |
| `GET /api/photos/<name>` | | the Photo with its fixed type | 404 |
| `GET /api/printers`, `GET /api/catalogue` | | the Printer_List; the `catalogue/` entries (id, label, shape, sizes, source) | 500 broken list |
| `GET /api/examples` | | the two Example_Packs: name, kind, title | |
| `GET /api/examples/<example>` | `printer`, `material` (optional) | Example view: state from the committed Report and `build_design`, checks, findings, size, volume, Cost_Estimate, the Example_Shelf's name and machine for the part, `readOnly: true`, offers `["copy"]` only | 404 |
| `GET /api/examples/<example>/meshes/<sha256>` | | Meshes, or 202 while building | 404, 409 `cannot_show` |
| `POST /api/examples/<example>/copy` | `{}` for the tool; the Shelf_Entry fields of Req 8.2 for the part | `{"pack": "TL4_drill_guide"}` | 400 `bad_entry`, 409 `no_longer_builds`, 409 `shelf_unreadable` |
| any other method or path under `/api/examples/`, or a print or change body naming an Example_Pack | | | 409 `example_read_only` "This is an example. Click Make my own copy to change or print it." (Req 2.9) |
| `POST /api/settings/<item>` | item is `name`, `currency`, `printers`, `materials` or `machine`; its value | the settings | 400 `bad_setting` with the range |
| `POST /api/tools` | the Make a tool answers | `{"pack": "TL3_drill_guide"}` | 400 `bad_tool` naming the field and range, 409 `no_printer` |
| `POST /api/shelf` | the Shelf_Entry fields, optional `fromTool` | `{"pack": "PT2_pump_seal"}` | 400 `bad_entry`, 409 `shelf_unreadable` |
| `POST /api/shelf/<pack>` | changed fields (edit) | the entry | 400, 404, 409 `shelf_unreadable` |
| `POST /api/shelf/<pack>/take` | `{}` | the entry | 409 `none_in_stock` |
| `POST /api/shelf/<pack>/safety` | `{"safetyCritical": true}` or `{"safetyCritical": false, "confirm": "<typed name>"}` | the entry | 400 `confirm_mismatch` |
| `POST /api/shelf/<pack>/delete` | `{"confirm": true}` | `{"deleted": true}` | 404 |
| `POST /api/shelf/<pack>/photo` | body `image/jpeg`, `image/png` or `image/webp`, at most 10,485,760 bytes | the entry | 413, 415 `not_a_photo` |
| `POST /api/packs/<pack>/approve` | `{"sha256"}` | as Mold & Magic | 409 `not_ready`, `safety_critical`, `not_on_shelf`, `design_changed`, … |
| `POST /api/packs/<pack>/open-in-slicer` | `{"slicer"}` (Tool_Packs only) | `{"opening": "<Slicer>"}` | 409 `not_ready`, 409 `use_reprint` for a Part_Pack |
| `POST /api/reprints` | `{"pack", "quantity", "reason", "printer", "material", "slicer"}` | `{"id", "offered", "opening" or "download"}` | 409 gate codes, 409 `too_much_stock`, 409 `log_unreadable`, 400 |
| `POST /api/reprints/<id>/printed` | `{}` | `{"recorded": true, "inStock": n}` | 409 `not_offered`, gate codes, `log_unreadable`, 500 `write_failed` (nothing kept) |
| `POST /api/reprints/<id>/cancel` | `{}` | `{"cancelled": true}` | 404 |
| `POST /api/chat/poll`, `/send`, `/stop`, `/new` | as Mold & Magic; `send` kinds below | as Mold & Magic | as Mold & Magic |
| `POST /api/stop` | `{}` | `{"stopping": true}` | |

`chat/send` kinds: `{"kind": "message", "text"}`, `{"kind": "design_tool", "pack"}`, `{"kind": "design_part",
"pack", "printer", "material"}`, `{"kind": "fix", "pack"}`. The server builds the text with `workshop_messages`, so
the copy fallback asks the same function through `GET /api/packs/<pack>?message=<kind>` and copies what it returns
(Req 18.8). Every print-route refusal decides the Print_Block from disk at that moment (Req 10.4).

`<pack>` segments resolve only through `pack_dir` (inside `tools/` or `parts/`), and `<example>` segments only through
`example_dir` (one of the two Example_Packs), so a Pack named like an Example_Pack never reaches `examples/` and the
other way round (Req 2.3). The `/api/examples/` routes only read, apart from `copy`, which writes into `tools/` or
`parts/` and never into `examples/` (Req 21.8).

### Settings and the Setup_Checklist

`workshop_settings.py` holds the Settings_File model and one validator per item (Req 3.2 to 3.7):

| Item | Value | Range |
|---|---|---|
| `name` | string | 1 to 80 characters after trimming, no control character |
| `currency` | string | 1 to 5 characters, no control character; default `₹` |
| `printers` | list of Workshop_Printers: `id`, `name` (1 to 80), `bed` [x, y, z], `nozzle`, `gramsPerHour` or null, `from` (a Printer_List id or `"the person"`) | each bed side 50 to 1000 mm, nozzle 0.1 to 2.0 mm, grams per hour 0.1 to 1000 or null (D11) |
| `materials` | list of Materials: `id`, `name` (1 to 40, unique ignoring case), `density`, `densitySource` and `densityRead` (or `"the person"`), `pricePerKg` or null, `fill` | density 0.5 to 3.0, price 0 or more or null, fill 0.05 to 1.0 |
| `machine` | `machineCostPerHour` or null | 0 or more |

Numbers must be finite JSON numbers (no strings, NaN or booleans). A save reads the current file, replaces only the
item, validates the whole result and writes it through a temporary file and `os.replace` (Req 3.8); a refused value
leaves the file as it is and answers the range in plain words (Req 3.9). `setup.saved` lists the items saved at least
once; the Setup_Checklist shows until all five are there (Req 3.1) and the printers item also needs one printer. The
defaults for the materials item are PLA, PETG, ABS and TPU from `Assets/materials.json`, whose densities, source
pages and read dates the Implementer fills in from a maker's datasheet with Fetch (Req 3.6); price per kg is null and
fill 0.5. When the file is missing, unreadable or not in its usual form, the Overview says so, the checklist shows,
and the first save writes a new file from the defaults plus that item; the broken file is renamed to
`workshop.json.broken-<time>` at that moment, never earlier (Req 3.11).

### Packs

`workshop_packs.py`:

- **Next folder.** `next_pack_name(kind, name)` takes the highest number in use in that folder (any entry, even one
  that is not a valid Pack, whose name starts with `TL<n>_` or `PT<n>_`), adds 1, and makes `<name>` from the person's
  name: lower case, every run of characters other than `a-z0-9` becomes `_`, trimmed of `_`, cut to 40 characters,
  `tool` or `part` when empty. The folder is made with `os.mkdir` (fails if it exists), and a clash tries the next
  number, so two clicks never share a folder.
- **A Tool_Pack's `answers.json`** is `{"object": <name>, "answers": [...]}` with one entry per answer, `stage`
  `"workshop"`, fixed questions ("What is the tool called?", "What kind of job is the tool for?", "What does the tool
  hold or guide, and how big is it?", "How many does it hold at once?", "What must stay reachable?", "How much
  clearance around it?", "Which printer?", "Which material?", and "What is the job?" for "something else"), and
  `source` `"the person, BenchKeeper, <date>"`, or the `catalogue/` file for a Workpiece taken from there
  (Req 6.8). The Workpiece answer is an object `{"shape": "box", "size": [l, w, h]}` or `{"shape": "cylinder",
  "diameter": d, "height": h}`, plus `"catalogue": "<id>"` when picked. `tool_answers(answers_json)` reads these
  entries back into a `ToolAnswers` value, so Design it can be clicked again later; Kiro's own entries are ignored.
- **`notes.md`** starts with `# <name>`, a line "Made with BenchKeeper on <date>." and, when a `catalogue/`
  entry is used, `- Workpiece size: catalogue/<id>.json (<label>), source <url>`.
- **A Part_Pack** gets `answers.json` with the part's name and machine only (Req 8.7, 17.3), and `notes.md` the same
  way. "Save as a spare part" (D8) copies the tool's `design.json`, `answers.json` and `notes.md` byte for byte into
  the new Part_Pack, then appends to its `notes.md` the line `- Copied from my_apps/BenchKeeper/tools/<TL pack> on
  <date> with BenchKeeper.` (Req 8.6). The copy goes through a temporary folder in `parts/` that is renamed into
  place, and only then is the Shelf_Entry written; if the shelf write fails, the folder is removed again.
- **The Tools list** (Req 6.1) reads each Tool_Pack's name from `answers.json` `object` (else the folder name) and its
  Job_Type from the "What kind of job is the tool for?" entry (else "—"). A Tool_Pack has no Safety_Critical field
  anywhere (Req 6.10, D5).
- **Test_Piece_Tip** (Req 6.9, D15): every Tool_Pack view carries `tip: "Print one test piece first: the clearance is
  built in as sizes, so check the fit before printing the full tool."`, whatever its state, so a tool made by Make my
  own copy shows it too.

### Example_Packs

`workshop_examples.py` (D14, Req 21). At start it looks once in the real `examples/tools/` and `examples/parts/` and
takes the one folder in each whose name matches `^TL1_[a-z0-9_]+$` or `^PT1_[a-z0-9_]+$`; anything else there is
ignored and logged. It also reads `examples/example_shelf.json` (the format of `shelf.json`, one entry for the part,
`safetyCritical` false, `photo` null, `costToBuy` null; Req 21.4). It writes nothing in `examples/`.

- **View** (Req 21.5, 21.6, 21.9, 21.10): `design.json` goes through `load_design` and the BuildManager like a Pack
  (the result is cached in memory by SHA-256 only, so no file is written); the 9 checks and findings come from the
  committed `report.txt` with `parse_report`. The state is "PASSES (example)" when the Report's first line is
  `PASSES EVERY CHECK` and the build succeeds, "This example no longer builds: <reason>" when the build fails, and
  otherwise the Report's state. File times are never compared. The view shows the 3D view, size, volume, checks,
  findings and the Cost_Estimate (with the saved printer and material, or "not set"), the Example_Shelf's name and
  machine for the part, the label "Example (read-only)", and only the offer Make my own copy. The Next_Step_Line is
  row (6) of Req 15.1. Open the example works with no Workshop_Printer saved.
- **Left out** (Req 4.9, 21.8): the Watcher, HistoryKeeper, AutoChecker, Dashboard, Tools list, Parts_Shelf and
  Print_Log never see an Example_Pack or the Example_Shelf; `print_block` is false for it and no route serves its
  `part.stl`.
- **Make my own copy** (Req 21.11 to 21.13): `copy_example(example, shelf_fields)` takes the next free Tool_Pack or
  Part_Pack name with the example's name part, copies `design.json`, `answers.json` and `notes.md` byte for byte into
  a temporary folder in `tools/` or `parts/`, appends to its `notes.md` the line `- Copied from
  my_apps/BenchKeeper/examples/<tools|parts>/<example> on <date> with BenchKeeper.`, and renames the folder into
  place. For the part, the page first asks the Shelf_Entry fields of Req 8.2 with the Example_Shelf's name, machine
  and quantities filled in and the safety question unanswered; the Shelf_Entry is then written as in
  [Parts_Shelf](#parts_shelf) Add, and the folder is removed again if that write fails. The report, STL and preview are
  not copied, so the copy has no Current_Report and the AutoChecker checks it before any print action is offered
  (Req 21.13, 9.2).
- **Making the Example_Packs** (Req 21.1 to 21.3, done once by the Implementer): run the Blocks_Command; take every
  size in the order of `.kiro/steering/geometry-rules.md` (catalogue, official spec page read with Fetch and saved to
  `catalogue/` with its source, then the person); look up similar printable designs with thingfinder for typical sizes
  only and record each link and licence in `notes.md`, copying no model; write `design.json` and `answers.json` with
  each size's source; run the Check_Command until it exits 0, fixing the design and never a rule; and commit the
  `report.txt`, `part.stl` and `preview.html` it wrote. The drilling guide keeps its workpiece as a component, and
  its holes follow Req 7.6 (twice the Clearance).

### Messages for Kiro

`workshop_messages.py` is pure. Every function returns a `Message(text)` or a `TooLong(length, field)` and never
includes a Photo, a quantity in stock, a cost, a price or a Print_Log value (Req 8.7, 17.3). Person text is cleaned
with `one_line(s)`: each run of line breaks (`\r`, `\n`, U+2028, U+2029, U+0085) becomes one space, other control
characters are removed, and surrounding spaces are trimmed (Req 7.7).

**Job_Message** (Req 7.1, 7.4 to 7.6), one paragraph after `/design-interview `:

```
/design-interview Design a workshop tool in the folder my_apps/BenchKeeper/tools/TL3_drill_guide/ and use that folder in
place of packs/OB<n>_<name>/. Tool: Drill guide. Job: drilling or marking guide. Workpiece: box 120 x 40 x 18 mm,
measured by the person. It holds 2 at once. Must stay reachable: the centre of the top face for a 6 mm drill.
Clearance: 0.3 mm on every side, so make every opening that takes the workpiece 0.6 mm larger than the workpiece in
each direction across the opening. Keep the workpiece in the design as a component. Printer: bed 250 x 210 x 220 mm,
nozzle 0.4 mm. Material: PETG. When the design is written, run python -m shapein3d.parts check
my_apps/BenchKeeper/tools/TL3_drill_guide.
```

(shown wrapped here; the real message is one line). The Workpiece's source is "measured by the person" or "from
catalogue/EV1_aa_battery.json". Numbers are written with `format_mm(x)`: at most 3 decimals, trailing zeros removed,
so the text holds the value the person typed. The doubled clearance is computed with `Decimal` from the typed text,
so 0.3 gives 0.6, not 0.6000000000000001. Values appear once each, labelled, in a fixed order; the property test of
Req 7.7 checks that each answer value occurs exactly once in its labelled slot and that every other character is
template text. Over 2,000 characters gives `TooLong` naming the longest person field ("what must stay reachable" or
the description), and nothing is sent or copied (Req 7.8).

**Part message** (Req 8.5): `/design-interview Design a replacement spare part in the folder
my_apps/BenchKeeper/parts/PT2_pump_seal/ and use that folder in place of packs/OB<n>_<name>/. Part: <name>, used on
<machine>. Ask me for the measurements of the old part; do not guess any size. Printer: …. Material: …. When the
design is written, run python -m shapein3d.parts check my_apps/BenchKeeper/parts/PT2_pump_seal.`

**Fix with Kiro** (Req 10.3, N8): `In my_apps/BenchKeeper/<tools|parts>/<pack>/: fix every finding of the last check.`
then each finding line of the Report on its own line, while the text stays within 2,000 characters, then `and <n>
more findings in report.txt` when some did not fit.

**Typed message**: the text after trimming, 1 to 2,000 characters.

### Parts_Shelf

`workshop_shelf.py` holds `shelf.json` (see [Data Models](#data-models)). Every change runs under the LedgerLock:
read, validate, change, write through a temporary file and `os.replace` (Req 8.4).

- **Add** (Req 8.2 to 8.4): name 1 to 80, machine 0 to 120, keep 0 to 10,000, in stock 0 to 10,000 (integers), cost
  to buy 0 or more or null, `safetyCritical` must be `true` or `false` (a missing value is refused with "Answer the
  safety question first", D5). It creates the Part_Pack, then writes the entry; if the entry cannot be written, the new
  folder is removed.
- **Edit** (Req 8.8): only the fields the request names change; `pack`, `photo` and `safetyCritical` cannot be changed
  through edit (the flag has its own route).
- **Take one from stock** (Req 8.9, D7): in stock minus 1 when above 0.
- **Safety flag** (Req 11.4, 11.5, D5): setting `true` is one request and takes effect at the next decision, since
  every print route reads `shelf.json` at that moment. Clearing needs `confirm` equal to the entry's name after
  trimming both and ignoring letter case; then the line `- <date>: the person cleared the safety-critical flag in
  BenchKeeper.` goes into the Part_Pack's `notes.md` and the flag into `shelf.json`, through the two-file write
  with rollback, so neither changes alone.
- **Delete** (Req 8.10): needs `confirm: true` (the page asks first); removes the entry, then its Photo file; keeps
  the Part_Pack and the Print_Log. The Part_Pack is then not on the shelf and stays blocked (N1).
- **Unreadable `shelf.json`** (Req 8.11, 11.6): every shelf change is refused with a Plain_Message and the file is not
  touched; the Packs still show; every Part_Pack counts as blocked ("The Parts shelf can't be read, so no spare part
  can be printed until it is fixed").

### Photos

`workshop_photos.py`: `photo_type(first_bytes)` returns `jpg` for `FF D8 FF`, `png` for the PNG signature, `webp` for
`RIFF????WEBP`, and None otherwise; the request's `Content-Type` must agree with it (Req 2.6). The body is read in
64 KB pieces up to 10,485,760 bytes (a `Content-Length` above that is refused before reading) into a temporary file in
`photos/`, then renamed to `<pack>-<16 random hex>.<ext>`. The old Photo of the entry is removed after the entry points
to the new one. Served names must match `^(TL|PT)[1-9][0-9]*_[a-z0-9_]+-[0-9a-f]{16}\.(jpg|png|webp)$` and resolve
directly inside the real `photos/`; the content type comes from the extension, with `nosniff`.

### AutoChecker

`workshop_checker.AutoChecker` (D3, N3) decides, at each look, whether to start the Check_Command for a Pack:

| Condition | Rule |
|---|---|
| The design loads | `load_design` succeeded on the current content (a design that does not load shows "Can't be read" and is not checked; the check would exit 2) |
| No Current_Report | for 5 s since the look that first saw this content without one (Req 9.2) |
| Not yet tried | no auto-check has run for this SHA-256 in this Pack since the Server started |
| Kiro is not checking it | no Check_Command that the Chat_Bridge allowed for this Pack is still running (Req 9.9) |
| Not running | no Check_Command of this Pack runs (at most one per Pack, Req 9.2) |
| A Pack | the folder is a Tool_Pack or Part_Pack, never an Example_Pack (Req 21.8) |

The Chat_Bridge calls `kiro_check_started(pack, tool_call_id)` when it allows a Check_Command and
`kiro_check_ended(pack, tool_call_id)` when that tool call's update reports it completed or failed, when its Turn
ends, or after 15 minutes, whichever comes first. If the Pack still has no Current_Report then, the 5-second wait
starts again from that moment (Req 9.10); the "not yet tried" rule still applies (Req 9.8).

When all hold, it starts `[sys.executable, "-m", "shapein3d.parts", "check", <absolute pack folder>]` through
`workshop_runner` with the repository root as working folder, null stdin, output into
`.venv/_logs/workshop-check-<pack>.log` ending with `exit <code>`, and a 900 s timeout (Req 9.3). A timeout kills the
process group and records "The check took too long and was stopped. Ask Kiro to look at this design." for that
SHA-256. While it runs, the Pack's status is "Checking…" and every print action is hidden (Req 9.4). The decision is a
pure function `should_check(facts, now)`, tested without processes.

Known limit: when Kiro, in its own window, runs the check at the same moment as the AutoChecker, both write the same
files. Both produce the same bytes for the same design; a sharing failure makes one of them exit with an error, and
the next look reads the report the other wrote.

### Print_Gate and Print_Block

Pure functions in `workshop_status.py` over facts read from disk at that moment:

- `print_gate(facts)`: `design.json` loads; a Current_Report whose first line is exactly `PASSES EVERY CHECK` and that
  is not "maybe earlier"; `part.stl` exists with a file time at least that of `design.json`; and no Check_Command of
  this Pack runs. This is Mold & Magic's gate plus the running-check condition of Req 9.4.
- `print_block(facts, shelf)`: for a Tool_Pack, `print_gate`. For a Part_Pack, `print_gate` and `shelf` is readable
  and holds an entry for the Pack and that entry's `safetyCritical` is `false` (Req 10.1, 11.6, N1). For an
  Example_Pack, always false (D14).
- `block_reason(facts, shelf)` returns the first failing condition in that order, as a code and a Plain_Message; for a
  Safety_Critical part it is "Use the official replacement part" (Req 11.1, 11.2).
- `print_offer(...)` adds D10: with no Workshop_Printer, Design it, Reprint and Open in slicer are not offered
  (Req 3.13); Download STL and Approve follow the Print_Block only.

The approve, open-in-slicer, download, reprint and printed handlers each call `print_block` on facts read again from
disk (Req 10.4, 11.2). `part_NOT_OK.stl` is never named by any route (Req 10.5).

### Cost_Estimate

`workshop_costs.estimate(inputs) -> CostEstimate` is pure. Inputs: `volume_cm3` (or "can't be measured"),
the Material (`density`, `fill`, `pricePerKg` or None), the Workshop_Printer (`gramsPerHour` or None),
`machineCostPerHour` or None, `costToBuy` or None (Part_Packs), `quantity` (1 to 500) and the Currency. Each step is a
`Step(name, value | None, state, how)`, where `state` is `ok`, `not_set` (with what to enter) or `cant_measure`:

| Step | Formula (per piece) | Needs |
|---|---|---|
| grams | volume × density × fill | volume, Material |
| hours | grams ÷ grams per hour | grams, grams per hour |
| filament cost | grams ÷ 1000 × price per kg | grams, price per kg |
| machine cost | hours × machine cost per hour | hours, machine cost per hour |
| cost to print | filament cost + machine cost | both |
| saving | cost to buy − cost to print | cost to buy, cost to print |

A step whose input is missing takes the first missing input's state, and so does every step that needs it (Req 14.8).
Values stay unrounded; totals are per piece × quantity (Req 14.6). Display: grams `round(g)` g, time as `H h MM min`
rounded to the minute, money with 2 decimals and the Currency. The `how` text uses the display values of its inputs,
for example "38 g = 30.6 cm³ × 1.24 g/cm³ × 0.5 fill" (Req 14.7); every value is labelled "estimate". A negative saving
shows as "printing costs ₹12.40 more" (Req 14.5). Volume comes from the build worker's `volume_cm3_total` (Req 14.1).
The Object_View offers a printer and material choice, defaulting to the Pack's recorded answers when a saved printer or
material of that name exists, else the first saved one.

### Print_Log

`workshop_printlog.py`, UTF-8 without BOM, `\r\n` line ends as the `csv` module writes them, header:

```
date,part,name,quantity,reason,printer,material,grams,cost_to_print,cost_to_buy_each,currency
```

- **Writing a field** (N2): a value starting with `=`, `+`, `-`, `@`, tab, carriage return or `'` gets a `'` in front
  and is quoted; every other field is quoted only when the `csv` module needs it (`QUOTE_MINIMAL`). Numbers are
  written by BenchKeeper with fixed formats: `quantity` as an integer, `grams` with 2 decimals, `cost_to_print` and
  `cost_to_buy_each` with 4 decimals, empty when not known (Req 13.6). Free-text fields (name, printer, material) pass
  through `one_line`, so a field never holds a line break.
- **Reading a field**: one leading `'` is removed when the field starts with `'`. Since the writer adds `'` to every
  field starting with `'`, reading gives back exactly the written value (Req 13.8).
- **Reading the file**: the first line must equal the header; each later line must have 11 fields with a valid date,
  a positive integer quantity and a Reason. A torn last line (no line end) is skipped. Any other problem makes the log
  unreadable: Reprint refuses, nothing is appended and the stock stays (Req 13.11).
- **Appending** (Req 13.7): the file is opened in binary append mode, its size is taken, the encoded line (and the
  header first when the file is new) is written with one `write`, then `flush` and `os.fsync`. The function returns the
  size before the write, for the rollback.
- **Rollback** (Req 13.9): `os.truncate(path, size_before)` (a new file is removed), then the file is read again to
  confirm it ends where it did.

### Reprint

`workshop_reprint.py` keeps pending Reprints in memory (N5), keyed by a random 128-bit id, each with the Pack, the
design SHA-256 at the time, quantity, Reason, printer, material, the Cost_Estimate and `offered`.

1. **Open** (`POST /api/reprints`, Req 13.1, 13.2): validate quantity 1 to 500, Reason, a saved printer and material;
   Print_Block from disk; the Print_Log readable; in stock + quantity at most 10,000 (N6). Then start the chosen
   Slicer as in Req 12.3 (`offered` true when it started), or answer a Download STL link with the Reprint id
   (`offered` becomes true when that download is served). A failed start answers the slicer message and the download
   link; nothing is recorded (Req 13.5, D6).
2. **Printed** (Req 13.3, 13.4): needs `offered`; under the LedgerLock, decide the Print_Block again from disk, read
   `shelf.json` and the Print_Log, append the line, then write `shelf.json` with in stock + quantity (D7). If the shelf
   write fails, roll the log back and answer "The reprint was not recorded because the Parts shelf could not be saved.
   Try Printed again." (Req 13.9). The pending Reprint is removed only after both writes, so Printed can be retried.
3. **Cancel**: removes the pending Reprint; nothing changes (Req 13.5).

The Default quantity is `max(1, keep − in stock)` (Req 13.1). The record step is one function
`record_reprint(paths, pending, writer)`, whose file writer is injectable so the tests make the second write fail.

### Dashboard

`workshop_dashboard.py`, pure over the shelf, the Pack statuses, the Print_Log and the local date:

- **Below_Stock** (Req 4.1): entries with in stock < keep, ordered by in stock ÷ keep, then name, then pack; each with
  a Reprint offer when `print_block` holds, else its `block_reason`.
- **Recent prints** (Req 4.2): the last 10 lines in file order, newest first.
- **Tools made** (Req 4.3): Tool_Packs whose current version passes, with a Current_Report, and is approved (the
  Mold & Magic's approval counting); the 5 with the newest approval or report time.
- **Monthly_Saving** (Req 4.4, 4.5, 14.10, D9, N7): lines whose date is in the current local month; those with both
  `cost_to_buy_each` and `cost_to_print` and the current Currency add `cost_to_buy_each × quantity − cost_to_print`;
  the result says how many lines it covers and how many were left out for a missing cost or another currency.
- **Empty** (Req 4.8): no entry, no Tool_Pack and no log line gives "Nothing here yet: make a tool, add a spare part
  or open the example".
- **Examples left out** (Req 4.9): the inputs are the Parts_Shelf, the Packs in `tools/` and `parts/` and the
  Print_Log only, so the Example_Packs and the Example_Shelf never enter a count, list or the Monthly_Saving.

### Next_Step_Line

`next_step(situation)` returns the first matching row of Req 15.1, in order: (1) setup not finished; (2) no
Workshop_Printer; (3) Dashboard with a Below_Stock part whose Print_Block holds (the first in Below_Stock order:
"Reprint <name>: <keep − in stock> below keep-on-hand"); (4) Dashboard otherwise; (5) Object_View of a Part_Pack whose
entry is Safety_Critical; (6) Object_View of an Example_Pack; (7) a Part_Pack with no Shelf_Entry; (8) no
`design.json`; (9) Checking or Kiro_Working; (10) fails (also "can't be read" and "not checked yet", which need Kiro
too); (11) passes, not approved; (12) passes, approved, Tool_Pack ("Print one test piece first, then open it in your
slicer"); (13) passes, approved, Part_Pack. On the Tools, Parts shelf, Print log and Settings views rows 1, 2 and 4
apply. The page sends
`view` and `pack` with each poll, and the overview carries the line (Req 15.2).

### Workshop_Allow_List

`workshop_permissions.decide(params, paths)` keeps Mold & Magic's structure (read the structured fields, decide by
capability, choose `allow_once`, else `reject_once`, else `cancelled`, never an always option or `_meta`), with these
changes (Req 18.3 to 18.7):

- **Write rule** (D13, N9, Req 18.3 a, 18.14): the resource, after Mold & Magic's refusals (control characters, shares
  and device paths, URIs, alternate data streams, trailing dots and spaces, device names, short names, another drive)
  and `os.path.realpath`, is allowed in exactly two places, matched with `os.path.commonpath` on `normcase`d paths:
  1. strictly inside an existing folder `R/<pack>`, where R is the real `my_apps/BenchKeeper/tools` with a `TL` name or
     the real `my_apps/BenchKeeper/parts` with a `PT` name, other than the pack folder itself, its direct `report.txt`,
     `part.stl`, `part_NOT_OK.stl` and `preview.html` (any letter case) and anything under its `history/`;
  2. strictly inside the real `catalogue/` of this repository, as in Mold & Magic. BenchKeeper does not check the
     entry's content; the existing hooks `catalogue-entry-guard.json` and `catalogue-entry-guard-created.json` do
     (Req 18.15).

  Refused: everything in `my_apps/BenchKeeper/examples/`; a path inside `tools/` or `parts/` whose pack folder does not
  exist yet (so Kiro never creates a pack folder); every other file in `my_apps/BenchKeeper/` (`workshop.json`,
  `shelf.json`, `print_log.csv`, `photos/`, `state.json`, the code); `packs/` and the rest of the repository.
- **Command rule**: Mold & Magic's two forms. For the check, `<folder>` (relative to the repository root or absolute,
  one trailing separator allowed) must resolve to an existing Tool_Pack or Part_Pack directly inside its real folder.
- **MCP, web, reads, other capabilities**: unchanged (fetch and Context7; `web_fetch` for `http`/`https`,
  `web_search`; reads and the rest refused).
- **Plain words**: "Kiro saves my_apps/BenchKeeper/tools/TL3_drill_guide/design.json", "Kiro runs the check on
  TL3_drill_guide", "Kiro saves catalogue/EV5_m6_bolt.json"; a refused write says "from here Kiro may save only
  inside an existing tool's or spare part's folder or in catalogue/, and never the check's own files, the history or
  the examples." Every refusal ends with "You can do it in Kiro's own window."
- When a check is allowed, the bridge calls `AutoChecker.kiro_check_started`, and later `kiro_check_ended`, as
  [AutoChecker](#autochecker) describes (N3).

### The page

`workshop.html` with the import map and nonce of Mold & Magic's page, `Assets/workshop.js` as its module, and every
text from files, settings and the Chat_Process inserted with `textContent` (Req 2.7).

- **Header**: "BenchKeeper" and the workshop name, also in `document.title` (Req 5.1); the Next_Step_Line
  (`aria-live="polite"`); a Notice slot; the light and dark switch; Chat with Kiro.
- **Side navigation** (Req 5.3): Dashboard, Tools, Parts shelf, Print log, Settings; under 720 px a "Menu" button
  opens it as a panel. Routing by hash: `#/`, `#/tools`, `#/shelf`, `#/log`, `#/settings`, `#/pack/<pack>`,
  `#/pack/<pack>/version/<n>`, `#/example/<example>`.
- **Dashboard**: Below_Stock list, recent prints, tools made, the Monthly_Saving card ("estimated", how it was worked
  out, lines covered and left out), Make a tool, Add a spare part and Open the example (Req 4.6). Open the example
  asks which of the two Example_Packs to open (Req 21.5) and routes to `#/example/<example>`.
- **Tools**: the list and the Make a tool form (name, Job_Type, Workpiece as box, cylinder or catalogue entry, count,
  reachable, Clearance, printer, material, description for "something else"), with field-level Plain_Messages.
- **Parts shelf**: the entries with Photo, state, "Safety-critical", Take one from stock, Edit, Delete, Design it,
  Reprint; the Add form with the safety question shown as two unselected radio buttons with the categories (Req 8.3).
- **Print log**: the lines, newest first.
- **Settings**: the five items, each saved by its own button.
- **Object_View**: as Mold & Magic's (3D view, status, findings, size, volume, checks, History) plus the Cost_Estimate
  with its choices, Design it or Fix with Kiro, Approve, and for a Tool_Pack Open in slicer and Download STL, for a
  Part_Pack Reprint; a Safety_Critical part shows "Use the official replacement part" in their place (Req 11.1). A
  Tool_Pack always shows the Test_Piece_Tip (Req 6.9). A Part_Pack with no Shelf_Entry hides every print action and
  offers "Add it to the parts shelf" (Req 10.7).
- **Example view** (`#/example/<example>`, Req 21.5 to 21.7): the Object_View marked "Example (read-only)", with Make
  my own copy in place of Approve, Reprint, Open in slicer, Download STL, Design it and Fix with Kiro, and no History.
- **Look** (Req 5.2, 5.4): accent `#c2410c` in light mode and `#fb923c` in dark mode (not Mold & Magic's blue), with
  white and `#111827` text on them; ticks and crosses keep Mold & Magic's green and red values; every pair is checked to
  be at least 4.5:1 by a test that computes the WCAG ratio from `workshop.css`. Buttons 44 px high with words, native
  controls, `:focus-visible` outline, no horizontal scrolling from 360 px to 3840 px.
- **Server stopped** (Req 15.5): the banner "BenchKeeper has stopped: start it again with <command>" and polling
  every 2 s; a new instance reloads the page.

### Documents and commit

- **`my_apps/BenchKeeper/README.md`** (Req 20.7): a Quick start (install as the root README says, `python
  my_apps/BenchKeeper/main.py`, `http://127.0.0.1:8750/`, the Setup_Checklist, Open the example, Make a tool with the
  Test_Piece_Tip, Add a spare part, Reprint, `kiro-cli login` for chat) and a "Privacy" section that says in plain
  words that BenchKeeper itself sends nothing off the computer, that the stock, costs, prices, Photos and the
  Print_Log are never sent to Kiro, and that only the messages the person sends to Kiro in the chat leave the
  computer, through the Kiro_CLI with the person's own sign-in (Req 17.5).
- **Root `README.md`** (Req 20.8): a short "BenchKeeper (App 2)" section listed in Contents, linking to
  `my_apps/BenchKeeper/README.md`; its links and anchors pass `packages/shapein3d-sdk/tests/test_docs.py`.
- **Commit** (Req 20.9): files staged by name; no `.env` other than `.env.example`, nothing under `.venv/` and no D2
  file staged; both Example_Packs and `example_shelf.json` staged; one commit `Add BenchKeeper (App 2)`; the
  person is asked before any push.

## Data Models

### Files

| File | Written by | Read by | Notes |
|---|---|---|---|
| `my_apps/BenchKeeper/workshop.json` | Server (settings routes) | Server | Git-ignored (D2) |
| `my_apps/BenchKeeper/shelf.json` | Server (shelf routes, Reprint) | Server | Git-ignored |
| `my_apps/BenchKeeper/print_log.csv` | Server (Reprint) | Server, the person's spreadsheet | Git-ignored; append-only except the rollback of the line just written |
| `my_apps/BenchKeeper/photos/*` | Server (upload) | Server | Git-ignored |
| `my_apps/BenchKeeper/state.json` | Server | Server, Launcher | Git-ignored; port, pid, instance, token, theme |
| `tools/TL*/`, `parts/PT*/` | BenchKeeper (folder, first `answers.json` and `notes.md`, approvals, `history/`); Kiro (`design.json`, answers); Check_Command (check files) | Watcher, worker, routes | Git-ignored |
| `Assets/printers.json`, `Assets/materials.json` | Implementer | Server | Committed, each value with an https source and read date |
| `examples/tools/TL1_*/`, `examples/parts/PT1_*/` | Implementer (design, answers, notes) and the Check_Command (report, STL, preview), once | Server, read only; Workshop_Tests copy them | Committed (D14); never written at run time |
| `examples/example_shelf.json` | Implementer | Server, read only | Committed; one entry, not Safety_Critical, no Photo, no cost |
| `catalogue/*.json` | Implementer (Example_Pack sizes); Kiro through the chat (D13) | Make a tool form, Kiro | Committed; checked by the existing guard hooks and `tests/test_catalogue.py` |
| `.venv/_logs/workshop.log`, `workshop-check-<pack>.log` | Server | People | No token, request body, chat text, Photo or permission resource |

`.gitignore` gets, under the comment `# BenchKeeper: business and run-time files (D2)`:

```
my_apps/BenchKeeper/workshop.json
my_apps/BenchKeeper/workshop.json.broken-*
my_apps/BenchKeeper/shelf.json
my_apps/BenchKeeper/print_log.csv
my_apps/BenchKeeper/photos/
my_apps/BenchKeeper/state.json
my_apps/BenchKeeper/tools/*
!my_apps/BenchKeeper/tools/.gitkeep
my_apps/BenchKeeper/parts/*
!my_apps/BenchKeeper/parts/.gitkeep
```

Each Pack's `history/` lies inside `tools/` or `parts/`, so it is covered. The patterns are anchored at
`my_apps/BenchKeeper/`, so `my_apps/BenchKeeper/examples/` (with its own `tools/` and `parts/`) stays tracked (Req 16.7).

### `example_shelf.json`

```json
{
  "format": 1,
  "entries": [
    {"pack": "PT1_<name>", "name": "<part name>", "machine": "<machine or place>", "keep": 2, "inStock": 0,
     "costToBuy": null, "safetyCritical": false, "photo": null, "added": "<date>"}
  ]
}
```

The same format and checks as `shelf.json`, with exactly one entry whose `pack` is the spare-part Example_Pack
(Req 21.4). The quantities are illustrative and are only offered when the person makes a copy.

### `workshop.json`

```json
{
  "format": 1,
  "name": "Sharma Engineering Works",
  "currency": "₹",
  "printers": [
    {"id": "p1", "name": "Prusa MK4S", "bed": [250, 210, 220], "nozzle": 0.4, "gramsPerHour": 12.0, "from": "prusa-mk4s"}
  ],
  "materials": [
    {"id": "m1", "name": "PLA", "density": 1.24, "densitySource": "https://<maker datasheet>", "densityRead": "2026-12-01", "pricePerKg": 1600, "fill": 0.5}
  ],
  "machineCostPerHour": 20,
  "setup": {"saved": ["name", "currency", "printers", "materials", "machine"]}
}
```

The numbers above illustrate the shape only; the real density defaults come from `Assets/materials.json`. Ids match
`^[pm][1-9][0-9]*$` and are never reused within the file.

### `shelf.json`

```json
{
  "format": 1,
  "entries": [
    {"pack": "PT2_pump_seal", "name": "Pump seal", "machine": "Coolant pump, lathe 2", "keep": 4, "inStock": 1,
     "costToBuy": 350, "safetyCritical": false, "photo": "PT2_pump_seal-3f2a9c01b7de4a10.jpg", "added": "2026-12-01"}
  ]
}
```

One entry per Part_Pack at most; `pack` is a Part_Pack name; integers for `keep` and `inStock` (0 to 10,000). A file
that breaks any of these is unreadable as a whole (Req 8.11).

### Print_Log line

```
2026-12-01,PT2_pump_seal,Pump seal,3,broke,Prusa MK4S,PETG,24.51,37.4182,350.0000,₹
```

### `answers.json` of a new Tool_Pack (first entries)

```json
{
  "object": "Drill guide",
  "answers": [
    {"stage": "workshop", "question": "What kind of job is the tool for?", "answer": "drilling or marking guide", "source": "the person, BenchKeeper, 2026-12-01"},
    {"stage": "workshop", "question": "What does the tool hold or guide, and how big is it?", "answer": {"shape": "box", "size": [120, 40, 18]}, "source": "the person, BenchKeeper, 2026-12-01"},
    {"stage": "workshop", "question": "How much clearance around it?", "answer": "0.3 mm", "source": "the person, BenchKeeper, 2026-12-01"}
  ]
}
```

### In-memory types

| Type | Fields |
|---|---|
| `Settings` | `name`, `currency`, `printers` (`Printer`), `materials` (`Material`), `machine_cost_per_hour`, `saved_items` |
| `Printer` | `id`, `name`, `bed`, `nozzle`, `grams_per_hour`, `source` |
| `Material` | `id`, `name`, `density`, `density_source`, `density_read`, `price_per_kg`, `fill` |
| `ShelfEntry` | `pack`, `name`, `machine`, `keep`, `in_stock`, `cost_to_buy`, `safety_critical`, `photo`, `added` |
| `Shelf` | `entries` or `Unreadable(reason)` |
| `ToolAnswers` | `pack`, `name`, `job_type`, `description`, `workpiece` (`BoxPiece(l, w, h)`, `CylinderPiece(d, h)`, each with `catalogue_id` or None), `count`, `reachable`, `clearance`, `printer`, `material` |
| `LogLine` | the 11 fields of the header, as strings and their parsed values |
| `CostEstimate` | `steps` (`Step(name, per_piece, total, state, how)`), `quantity`, `currency` |
| `PendingReprint` | `id`, `pack`, `sha256`, `quantity`, `reason`, `printer_id`, `material_id`, `estimate`, `offered`, `created` |
| `PackFacts`, `PackStatus`, `ParsedReport`, `CheckMark`, `BuildEntry`, `Event` | as Mold & Magic's design, plus `kind` (`tool` or `part`) and `checking` |
| `CheckFacts` | `sha256`, `is_pack` (false for an Example_Pack), `loads`, `has_current_report`, `no_report_since`, `tried`, `kiro_checking` (allowed tool call ids still running), `running` |
| `ExamplePack` | `name`, `kind` (`tool` or `part`), `folder`, `shelf_entry` (`ShelfEntry` for the part, else None) |
| `PermissionDecision`, `ChatMessage`, `Turn`, `Conversation`, `SavedRules`, `ChatState` | as Mold & Magic's design |

## Correctness Properties

*A property is a characteristic or behavior that should hold true across all valid executions of a system — essentially, a formal statement about what the system should do. Properties serve as the bridge between human-readable specifications and machine-verifiable correctness guarantees.*

The properties cover BenchKeeper's pure logic. Process plumbing (starting the server, the real Check_Command, a
real Slicer, the Kiro_CLI), the browser rendering and the SDK are covered by examples and integration tests instead.
Each property is written for one property-based test.

**Key properties.** Properties 1 to 7 are the required property tests: they guard printing (the safety and failing
part blocks), money (costs), the ledger (stock and log) and what Kiro may do. The others are optional; a lean task
list may cover them by example tests or leave them out. Property 27 covers the Example_Packs. Properties 28 to 40
restate properties of Mold & Magic's design for the copied modules.

### Property 1: The Print_Block holds only for a passing, current, safe Pack (key)

*For any* Pack facts (design loads or not, a report current or not with any first line, "maybe earlier", `part.stl`
present and current or not, `part_NOT_OK.stl` present, a check running or not), *for any* kind (Tool_Pack, Part_Pack
or Example_Pack) and *for any* shelf state (unreadable, no entry for the Pack, an entry with `safetyCritical` true or
false), `print_block` holds exactly when the folder is a Tool_Pack or Part_Pack, the design loads, the
Current_Report's first line is exactly `PASSES EVERY CHECK` and is not maybe-earlier, `part.stl` is current, no check
runs and, for a Part_Pack, the shelf is readable and holds the Pack's entry with `safetyCritical` false. In particular
it never holds for an Example_Pack, a Safety_Critical entry, an unreadable shelf or a Part_Pack missing from the
shelf; when it does not hold, every print route (approve, open in slicer, download, reprint, printed), deciding again
from the files on disk, refuses, serves no file and changes no file; a Part_Pack's open-in-slicer or download without
an offered Reprint is refused even when it holds; and no route ever serves `part_NOT_OK.stl`.

**Validates: Requirements 2.9, 9.4, 10.1, 10.2, 10.4, 10.5, 10.7, 11.1, 11.2, 11.4, 11.6, 11.7, 12.5, 12.6, 19.5, 19.6, 19.15**

### Property 2: Every cost step follows its formula, or says what is missing (key)

*For any* volume (a positive number or "can't be measured"), Material (density, fill, price per kg set or not),
grams per hour (set or not), machine cost per hour (set or not), cost to buy (set or not) and quantity from 1 to 500,
each step of `estimate` equals its formula on the unrounded values (grams = volume × density × fill; hours = grams ÷
grams per hour; filament = grams ÷ 1000 × price; machine = hours × machine cost; print = filament + machine; saving =
buy − print), each total equals the per-piece value × quantity, a step whose input is missing has the state of the
first missing input and so does every step that depends on it, every other step is computed, and a negative saving is
shown as "printing costs <amount> more".

**Validates: Requirements 14.2, 14.3, 14.4, 14.5, 14.6, 14.8, 19.3**

### Property 3: Costs move with their inputs (key)

*For any* valid cost inputs and *for any* one input increased (volume, density, fill, price per kg or machine cost
per hour), every computed step of the cost to print grows or stays the same; and *for any* increase of the grams per
hour, the hours, the machine cost and the cost to print shrink or stay the same.

**Validates: Requirements 14.9, 19.3**

### Property 4: A Reprint records both the log line and the stock, or neither (key)

*For any* shelf, Print_Log (readable, missing, or with an unknown header), pending Reprint and injected failure (none,
the log append, the shelf write), clicking Printed leaves either exactly one new Print_Log line holding the Reprint's
values and the entry's in-stock quantity raised by the Reprint's quantity, or the Print_Log and `shelf.json`
byte-for-byte as they were; it is the first only when there is no failure, the log is readable and the Print_Block
holds; and a Cancel, a failed Slicer start without a download, or a stock total that would pass 10,000 changes
neither file.

**Validates: Requirements 13.4, 13.5, 13.9, 13.11, 19.4**

### Property 5: Print_Log lines round-trip, and no field reads as a formula (key)

*For any* Print_Log line values (free text with any characters, including leading `=`, `+`, `-`, `@`, tab, carriage
return, `'`, quotes, commas and non-ASCII letters), appending the line and reading the file back gives the same field
values in the header's order, and in the bytes written no field starts with `=`, `+`, `-`, `@`, tab or carriage
return.

**Validates: Requirements 13.6, 13.7, 13.8, 19.4**

### Property 6: Kiro may write only inside a Pack and run only the exact commands (key)

*For any* write resource over a temporary repository (relative or absolute, with `.` and `..`, links pointing in and
out, letter-case variants, share and device prefixes, alternate data streams, trailing dots or spaces, short names
and URIs), `decide` allows it only when its real path lies either strictly inside the real `catalogue/`, or strictly
inside an existing Tool_Pack directly in the real `tools/` or an existing Part_Pack directly in the real `parts/` and
is not that Pack's `report.txt`, `part.stl`, `part_NOT_OK.stl` or `preview.html` in any letter case nor inside its
`history/`; every other path (anything in `examples/`, a path under `tools/` or `parts/` whose pack folder does not
exist, the ledger files, `photos/`, `state.json`, the code, `packs/`) is refused. And *for any* command string, it is allowed
only when it is exactly `<python> -m shapein3d.parts check <folder>` with `<folder>` an existing Tool_Pack or
Part_Pack, or `<python> -m shapein3d.parts blocks`; every refusal uses `reject_once` when offered and otherwise
`cancelled`.

**Validates: Requirements 18.3, 18.5, 18.14, 19.8**

### Property 7: The Job_Message holds each answer once and nothing else of the person's (key)

*For any* valid tool answers (names, Job_Types, box, cylinder or catalogue Workpieces, counts, Clearances, reachable
text and descriptions with line breaks, quotes and non-ASCII characters, any saved printer and Material), the
Job_Message starts with `/design-interview `, is one line, names the Tool_Pack folder, says to use it in place of
`packs/OB<n>_<name>/`, to keep the Workpiece as a component and to run the Check_Command on that folder, states the
Workpiece's source and twice the Clearance computed exactly from the typed value, holds each answer's value exactly
once in its labelled slot, and holds no other character that is neither template text nor the person's text with
line breaks replaced by spaces.

**Validates: Requirements 7.1, 7.4, 7.5, 7.6, 7.7, 19.11**

### Property 8: A message over 2,000 characters is never sent or copied

*For any* tool answers, part, Report and typed text, a prepared message is returned exactly when it has at most
2,000 characters; otherwise the result names the field to shorten and nothing reaches the Chat_Stand_In or the copy
answer; and a Fix with Kiro message starts with `In my_apps/BenchKeeper/<tools|parts>/<pack>/: fix every finding of the
last check.`, holds the Report's finding lines in order while they fit, and ends with "and <n> more findings in
report.txt" when some did not.

**Validates: Requirements 7.8, 10.3, 10.6, 19.17**

### Property 9: No message to Kiro carries private shelf data

*For any* Shelf_Entry whose in-stock, keep-on-hand, cost to buy and Photo name carry unique markers, and any
Print_Log and settings prices carrying markers, no message BenchKeeper prepares (Job_Message, part message, Fix with
Kiro) contains a marker; the part message contains the entry's name and machine.

**Validates: Requirements 8.5, 8.7, 17.3**

### Property 10: A Pack name resolves only inside its own folder

*For any* string, `pack_dir` returns a folder only when the string matches `^(TL|PT)[1-9][0-9]*_[a-z0-9_]+$`, is at
most 80 characters and resolves, with links followed, to a folder directly inside the real `tools/` for `TL` or the
real `parts/` for `PT` whose name equals the string; every other string is refused.

**Validates: Requirements 2.3**

### Property 11: A change or chat request needs POST, BenchKeeper's Host and Origin and the token

*For any* method, Host, Origin, token, body size and change or chat route, the route acts only when the Host is
`127.0.0.1:8750` or `localhost:8750`, the method is POST, the Origin is BenchKeeper's own address, the token matches
and the body is within its limit (64 KB, or 10 MB for the Photo upload); otherwise it answers 403, 405, 411, 413 or
415 with a plain line and changes nothing; and every response holds the CSP and frame headers and no
`Access-Control-Allow-*` header.

**Validates: Requirements 2.1, 2.2, 18.11, 19.9**

### Property 12: Only allow-listed paths are served

*For any* request target, the Server serves a file only for `/`, an allow-listed `Assets/` name, an existing Photo
name of the Photo pattern, and a Pack's `part.stl` while the Print_Block holds; any target with `..`, `%`, `\`, `//`,
an absolute form or a control character is refused before a file is opened.

**Validates: Requirements 2.4, 2.5, 19.9**

### Property 13: A Photo is accepted only by its first bytes and size

*For any* byte string and declared content type, an upload is saved exactly when its first bytes are a JPEG, PNG or
WebP signature agreeing with the declared type and its length is at most 10,485,760 bytes; the saved name matches the
Photo pattern and lies directly inside the real `photos/`, whatever the request said.

**Validates: Requirements 2.6**

### Property 14: Settings round-trip

*For any* valid Settings, writing the Settings_File and reading it back gives equal Settings.

**Validates: Requirements 3.10, 19.7**

### Property 15: Saving one item changes only that item, and only with valid values

*For any* valid Settings and any item value, saving the item changes the file only when every value is within its
range (name 1 to 80 characters, currency 1 to 5, bed sides 50 to 1000 mm, nozzle 0.1 to 2.0 mm, grams per hour 0.1 to
1000 or not set, density 0.5 to 3.0, price 0 or more or not set, fill 0.05 to 1.0, machine cost 0 or more or not
set); then every other item is unchanged; otherwise the file is byte-for-byte unchanged and the answer names the range.

**Validates: Requirements 3.2, 3.3, 3.4, 3.5, 3.7, 3.8, 3.9, 19.7**

### Property 16: Invalid tool answers create nothing

*For any* tool answers with a missing or out-of-range field (Workpiece sizes 0.1 to 1000 mm, count 1 to 500,
reachable and description up to 500 characters, Clearance 0.0 to 5.0 mm, a Job_Type of the list, a description for
"something else"), Make a tool creates no folder and answers a Plain_Message naming that field and its range.

**Validates: Requirements 6.3, 6.4, 6.5, 6.6, 6.7**

### Property 17: New Packs take the next number, and their answers round-trip

*For any* set of existing folder names in `tools/` or `parts/` and any person's name, the new Pack's number is one
more than the highest number of any existing `TL<n>_` or `PT<n>_` name there, its name matches the Pack pattern, and
`tool_answers` read from the new `answers.json` gives back the answers that made it.

**Validates: Requirements 6.8, 8.4, 21.11**

### Property 18: Shelf changes touch only what they name

*For any* readable shelf and any edit, take-one or add, the result changes only the named fields of the named entry
(take-one lowers in stock by 1 only when it is above 0), refuses an entry without a yes or no safety answer, and
keeps every other entry and field; *for any* unreadable `shelf.json`, every change is refused and the file is
byte-for-byte unchanged.

**Validates: Requirements 8.3, 8.8, 8.9, 8.11**

### Property 19: The safety flag is cleared only with the typed name, in both files

*For any* entry and typed text, clearing the flag succeeds exactly when the text equals the entry's name after
trimming and ignoring letter case; then `shelf.json` shows the flag false and `notes.md` has exactly one added line;
otherwise, and under an injected failure of either write, both files are unchanged.

**Validates: Requirements 11.5**

### Property 20: Below_Stock lists exactly the short entries, lowest ratio first

*For any* shelf, the Below_Stock list holds exactly the entries whose in stock is below keep-on-hand, ordered by in
stock ÷ keep-on-hand, then name, then Pack, each with a Reprint offer exactly when its Print_Block holds.

**Validates: Requirements 4.1**

### Property 21: The Monthly_Saving sums exactly this month's complete lines

*For any* Print_Log lines (dates in and out of the current local month, costs present or empty, any currency), the
Monthly_Saving equals the sum of `cost_to_buy_each × quantity − cost_to_print` over the lines of the current month in
the current Currency with both costs, and the counts of covered and left-out lines add up to the month's lines.

**Validates: Requirements 4.4, 4.5, 14.10, 19.18**

### Property 22: The Tools list has one row per Tool_Pack, newest first

*For any* set of Tool_Pack folders and their files, the Tools list holds exactly one row per Tool_Pack, ordered by TL
number from highest to lowest, each with the state the card-state function gives and "Approved" exactly when the
current version counts as approved.

**Validates: Requirements 6.1**

### Property 23: The AutoChecker starts a check only when every condition holds

*For any* sequence of check facts and times, `should_check` is true exactly when the folder is a Tool_Pack or
Part_Pack, the design loads, there has been no Current_Report for at least 5 s (counted again from the end of an
allowed Kiro check), no auto-check ran for this SHA-256, no Check_Command that the Chat_Bridge allowed for this Pack
is running, and no check of this Pack runs; so at most one check per Pack runs at a time and each design version is
auto-checked at most once.

**Validates: Requirements 9.2, 9.8, 9.9, 9.10, 19.16, 21.8**

### Property 24: The Next_Step_Line is the first matching row

*For any* situation (setup state, printers, view, shelf, Pack state, safety flag), `next_step` returns the line of the
first row of Req 15.1 whose condition holds and always returns a line; with no Workshop_Printer, the Pack's offers hold
no Design it, Reprint or Open in slicer.

**Validates: Requirements 3.13, 15.1** (all 13 rows, including the Example_Pack and no-Shelf_Entry rows)

### Property 25: No answer leaks internals

*For any* handled error at any route, including an injected unexpected exception, the response holds no "Traceback",
exception class name or stack, the Server answers the next request, and the details are in the Workshop_Log.

**Validates: Requirements 15.3, 15.4**

### Property 26: BenchKeeper writes only its own files

*For any* path BenchKeeper writes during the tests, the path lies inside the temporary `my_apps/BenchKeeper/` (the
ledger files, Photos, `state.json`, a Pack's `answers.json`, `notes.md` and `history/`, a new Pack folder) or is a
log under `.venv/_logs/`, and is never inside `examples/`, a Pack's `design.json` or a check file.

**Validates: Requirements 16.4, 21.8**

### Property 27: Example_Packs stay read-only, and a copy is an ordinary Pack

*For any* sequence of requests on the two Example_Packs (every route and method) and *for any* existing folder names
in `tools/` and `parts/`, nothing under `examples/` changes byte for byte or in its file list, every change and print
route answers `example_read_only`, the Example_Pack's state is the same whatever the file times of its committed
files, and Make my own copy creates exactly one new folder, numbered one above the highest `TL<n>_` or `PT<n>_` there,
holding the example's `design.json` and `answers.json` byte for byte and its `notes.md` with exactly one added line
naming the Example_Pack, and no check file; for the part it also adds exactly one Shelf_Entry with the person's
answered safety flag, and the Dashboard, Parts_Shelf and Print_Log are otherwise the same as without the examples.

**Validates: Requirements 2.9, 4.9, 21.7, 21.8, 21.9, 21.11, 21.12, 21.13, 19.15**

### Properties 28 to 40: the copied modules

These restate, for BenchKeeper's names, properties of Mold & Magic's design; each is one optional property test.

- **Property 28** (Mold & Magic 9): *for any* `CheckReport` the SDK can produce, its report lines parse back to the same
  findings. **Validates: Requirements 9.1**
- **Property 29** (Mold & Magic 11, 12): *for any* report and design facts, each rule of `RULES` gets exactly one mark by the
  precedence. **Validates: Requirements 9.1**
- **Property 30** (Mold & Magic 17, 18, 20): *for any* sequence of design contents and reports, the History holds the
  distinct contents numbered in order with their results, append-only, with no file named `design.json`.
  **Validates: Requirements 9.6**
- **Property 31** (Mold & Magic 16): *for any* sequence of build requests, each SHA-256 is built at most once while cached.
  **Validates: Requirements 9.7**
- **Property 32** (Mold & Magic 22, 23, 24): *for any* valid `answers.json` and `notes.md`, Approve adds exactly one entry and
  one line with "BenchKeeper", keeps the old bytes, writes both or neither, and adds nothing for an approved
  version. **Validates: Requirements 12.1**
- **Property 33** (Mold & Magic 27): *for any* slicer layout, the finder reports exactly the present slicers and a start
  passes only the program and the absolute `part.stl`. **Validates: Requirements 12.3**
- **Property 34** (Mold & Magic 37): *for any* JSON-RPC message, encoding gives one line that decodes to an equal message.
  **Validates: Requirements 18.1**
- **Property 35** (Mold & Magic 38): *for any* lines from the Chat_Process, every request with an id gets exactly one answer.
  **Validates: Requirements 18.1, 18.5**
- **Property 36** (Mold & Magic 43): *for any* Permission_Request, changing its title, descriptions, raw input or
  annotations leaves the decision unchanged. **Validates: Requirements 18.6**
- **Property 37** (Mold & Magic 44): *for any* Permission_Request, the answer is `allow_once` only when allowed, otherwise
  `reject_once` or `cancelled`, never an always option or `_meta`. **Validates: Requirements 18.4, 18.5, 18.7**
- **Property 38** (Mold & Magic 48): *for any* start facts and Autopilot values, BenchKeeper is Chat_Available exactly when
  every start fact holds and the latest Autopilot value is `off`. **Validates: Requirements 18.2, 18.9, 18.13**
- **Property 39** (Mold & Magic 50, 53): *for any* Turn and updates, the Turn ends exactly once on its prompt response, and
  Design it, Fix with Kiro and Send copy exactly when BenchKeeper is not Chat_Available. **Validates: Requirements
  7.2, 7.3, 18.1, 18.8**
- **Property 40** (Mold & Magic 57): *for any* chat text with a marker, no file BenchKeeper writes and no Workshop_Log line
  holds the marker. **Validates: Requirements 18.12**

## Error Handling

The person sees only Plain_Messages with a next step (Req 15.3); details go to the Workshop_Log. Unexpected
exceptions become a logged plain 500 ("Something went wrong in BenchKeeper. It is still running; the details are in
.venv/_logs/workshop.log. Try again."), as in Mold & Magic's design (Req 15.4). Mold & Magic's messages for the Object_View,
History, Approve, Open in slicer, the request gate and the chat apply with "BenchKeeper" in place of "Mold & Magic". The
BenchKeeper's own cases:

| Where | Problem | What the person sees | Detail |
|---|---|---|---|
| Launcher | Port 8750 taken by another program or Mold & Magic | "Port 8750 is in use by another program, so BenchKeeper can't start. Close that program (on Windows, `netstat -ano \| findstr :8750` shows its process id; on macOS and Linux, `lsof -i :8750`), then start BenchKeeper again." (exit 4; no other port is tried, D1) | — |
| Launcher | No usable Python and no `.venv` | "BenchKeeper needs its setup first: follow the install steps in the README (python -m venv .venv, then install the SDK), then start BenchKeeper again." (exit 1) | — |
| Settings | Value out of range or not a number | "<Field> must be from <low> to <high> <unit>. The old value is kept." | — |
| Settings | `workshop.json` missing, unreadable or odd | "BenchKeeper's settings could not be read. Fill in the setup checklist; the old file is kept until you save." | the log |
| Make a tool | A field missing or out of range | "<Field> must be from <low> to <high> mm." / "Choose what kind of job the tool is for." | — |
| Make a tool, Design it | No printer saved | "Add a printer in the settings first." | — |
| Messages | Over 2,000 characters | "This message is too long for Kiro (<n> characters, at most 2,000). Shorten <field>." | — |
| Shelf | No safety answer | "Answer the safety question first: is this part used with gas, heat, brakes, mains electrics or food, or does it hold a person's weight?" | — |
| Shelf | Typed name does not match | "Type the part's name exactly to clear the safety-critical flag." | — |
| Shelf | `shelf.json` unreadable | "The Parts shelf can't be read, so nothing on it can be changed or printed. Your packs are safe; ask Kiro to look at my_apps/BenchKeeper/shelf.json." | the log |
| Shelf | None in stock | "There are none of these in stock." | — |
| Photo | Not JPEG, PNG or WebP, or over 10 MB | "Use a JPEG, PNG or WebP photo of at most 10 MB." | — |
| Print routes | Print_Block does not hold | the `block_reason`: "This part does not pass every check yet: click Fix with Kiro.", "Kiro is working… wait for the check.", "Use the official replacement part", "This part is not on the Parts shelf; add it to the shelf to print it." | — |
| Reprint | Stock would pass 10,000 | "The shelf can hold at most 10,000 of a part; print fewer." | — |
| Reprint | Print_Log unreadable or unknown header | "The print log can't be read, so the reprint can't be recorded. Nothing was changed; ask Kiro to look at my_apps/BenchKeeper/print_log.csv." | the log |
| Reprint | Slicer start failed | "<Slicer> could not be started. Use Download STL and open the file in your slicer." | the log |
| Reprint | Printed before the STL was opened or downloaded | "Open the part in your slicer or download it first." | — |
| Reprint | The shelf write failed after the log line | "The reprint was not recorded because the Parts shelf could not be saved. Try Printed again." (the log line is removed) | the log |
| Reprint | The rollback itself failed | "The print log may hold a line for a reprint that was not added to the stock. Check the last line of my_apps/BenchKeeper/print_log.csv." | the log |
| Examples | A change or print request names an Example_Pack | "This is an example. Click Make my own copy to change or print it." | — |
| Examples | `build_design` fails on an Example_Pack | "This example no longer builds: <reason>." Make my own copy is not offered | the log |
| Examples | An Example_Pack folder or `example_shelf.json` missing or broken | "The example can't be opened. Your own tools and parts are not affected." | the log |
| Examples | The copy or its Shelf_Entry could not be written | "The copy could not be made. Nothing was changed; try again." (the new folder is removed) | the log |
| Chat | Kiro asks to write in `examples/` or to create a pack folder | "Kiro asked to save <path>; from here Kiro may save only inside an existing tool's or spare part's folder or in catalogue/, … You can do it in Kiro's own window." | the log (no path text beyond the event) |
| AutoChecker | Check over 15 minutes | "The check took too long and was stopped. Ask Kiro to look at this design." | the log, the check log |
| AutoChecker | Check exits 2 | "The check could not read this design. Ask Kiro to look at it." | the check log |
| Page | Server stopped | "BenchKeeper has stopped: start it again with <command>." | — |

## Testing Strategy

The Workshop_Tests live in `my_apps/BenchKeeper/tests/`, run from the repository root with
`python -m pytest -q -p no:cacheprovider my_apps/BenchKeeper/tests`, and work on temporary copies of a minimal
`my_apps/BenchKeeper/` layout (Req 19.1, 19.2). `conftest.py` puts `my_apps/BenchKeeper` first on `sys.path`, blocks every
socket that is not to 127.0.0.1 with an audit hook, removes every `*_API_KEY` variable, and fails a test whose
Chat_Bridge would start anything other than the Chat_Stand_In. Files are named `test_workshop_*.py`. No test imports a
module whose name starts with `_` or anything from `my_apps/MoldAndMagic/`.

### Property-based tests

- **Library**: Hypothesis 6.170.26, in `my_apps/BenchKeeper/tests/requirements.txt` with pytest; a test tool only, not a
  dependency of BenchKeeper or the SDK (Req 16.3).
- **Configuration**: each property test runs at least 100 examples (`@settings(max_examples=100, deadline=None)`);
  the suite stays within 120 s (Req 19.1).
- **Tag**: each test carries `# Feature: app-02-workshop, Property <n>: <title>`, one test per property.
- **Required**: Properties 1 to 7. Properties 8 to 40 are optional; where a lean task list skips one, the example tests
  below still cover its requirement (Property 27 by `test_workshop_examples.py`).
- **Generators** (in `conftest.py`): Pack facts and shelf states, cost inputs, Print_Log values with formula-like and
  non-ASCII text, ledger failure injections, write paths over a temporary repository with links in and out, command
  strings and their mutations, tool answers.

### Example and integration tests

| Requirement | Test file | What it shows |
|---|---|---|
| 1, 2.1, 2.2, 19.9 | `test_workshop_server.py` | The in-process server on 127.0.0.1:8750 answers identity; wrong Host, Origin, token and traversal refused; a port taken by a stand-in "Mold & Magic" gives the D1 message, a non-zero exit and no bind on any other port |
| 2.9, 4.9, 21, 19.14, 19.15 | `test_workshop_examples.py` | Each Example_Pack copied to a temporary folder and checked offline with the real Check_Command: exit 0 and first line `PASSES EVERY CHECK`; the Example_Shelf's entry has `safetyCritical` false, no Photo and no cost; every change and print route refuses both examples; the state ignores file times; a broken example shows "no longer builds"; Make my own copy creates the next free Tool_Pack or Part_Pack with the three files and the notes line, and the copy is then auto-checked; examples are absent from the Dashboard, Parts_Shelf and Print_Log |
| 3, 19.7 | `test_workshop_settings.py` | Each item saved and read back; an out-of-range value refused with the others unchanged; a broken file shows the checklist and is kept |
| 3.6, 19.12, D12 | `test_workshop_data.py` | Every `printers.json` and `materials.json` entry has its fields, positive values, an https source and a real date |
| 4 | `test_workshop_dashboard.py` | Below_Stock, recent prints, tools made, Monthly_Saving with left-out lines, the empty message |
| 5.2 | `test_workshop_look.py` | The accents differ from `#2563eb` and `#60a5fa` and every colour pair in `workshop.css` is at least 4.5:1 |
| 6, 7, 8.5, 10.3, 19.11 | `test_workshop_messages.py` | The Job_Message, the part message and Fix with Kiro for fixed examples; too long refused |
| 8, 11, 19.5 | `test_workshop_shelf.py` | Add, edit, take one, delete keeps the Pack, safety flag set and cleared, unreadable shelf blocks every Part_Pack |
| 9.2 to 9.4, 9.8 to 9.10, 19.16 | `test_workshop_checker.py` | The AutoChecker runs a stand-in check once per design version on a temporary Tool_Pack and the Print_Block then holds once the stand-in has written passing files; no auto-check starts while an allowed Kiro check of that Pack runs, and the 5-second wait restarts when it ends without a Current_Report; a shortened timeout stops a stand-in check. (The only real Check_Command runs are those on the Example_Pack copies, Req 19.14) |
| 10, 12, 19.6 | `test_workshop_print_routes.py` | A failing, unchecked and out-of-date Pack refused by every print route with findings and Fix with Kiro; Approve once; Open in slicer with a stand-in start; no slicer offers Download |
| 13, 19.4 | `test_workshop_reprint.py` | Printed appends one line and adds the quantity; Cancel and a failed start change nothing; a failing shelf write leaves both files unchanged |
| 14.1, 14.7 | `test_workshop_costs.py` | Volume from a real `build_design` of a small design through the worker; the "how" texts for a fixed example; "not set" and "can't be measured" |
| 15 | `test_workshop_nextstep.py` | One example per row of Req 15.1 |
| 16.1, 16.2, 16.3, 16.8, 19.10 | `test_workshop_imports.py` | An `ast` scan of every BenchKeeper Python file, tests included: only the allowed SDK names, standard library otherwise, nothing from `my_apps/MoldAndMagic`, no vendor names |
| 2.7, 2.8, 17.4 | `test_workshop_static.py` | No `innerHTML`, `outerHTML`, `insertAdjacentHTML`, `document.write`, `eval` or `exec`; the only external script source is three.js 0.160.0 |
| 17.5, 20.7 | `test_workshop_docs.py` | `my_apps/BenchKeeper/README.md` has the Quick start items and the privacy statement (sends nothing itself; stock, costs, prices, Photos and the Print_Log never sent to Kiro; only chat messages leave, through the Kiro_CLI) |
| 6.9, 6.10 | `test_workshop_packs.py` | A new Tool_Pack and a copied tool carry the Test_Piece_Tip in every state; no Tool_Pack view or route has a safety flag; Save as a spare part copies the three files with the notes line |
| 18, 19.8 | `test_workshop_chat.py` | Against the Chat_Stand_In: a streamed reply, Autopilot set off before Chat_Available, an allowed write in an existing Tool_Pack and an allowed write in `catalogue/` with `allow_once`; refusals with `reject_once` for a write outside the Packs and `catalogue/`, to a `report.txt`, into `history/`, to `shelf.json` and to `print_log.csv`, in `examples/`, one that would create a new pack folder, a chained check and another MCP server; copy fallback with no Kiro_CLI and when Signed_Out; the saved-rules line; the stand-in stopped when BenchKeeper stops |

The Chat_Stand_In and its scenario format are those of Mold & Magic's design ("The Chat_Stand_In"), written again in
`my_apps/BenchKeeper/tests/chat_stand_in.py`. BenchKeeper needs these scenarios: `stream`, `signed_out`,
`autopilot_on`, `permissions` (with BenchKeeper's paths), `ignore_eof` and `presets`.

### Checks by hand and gates

- **Browser** (Req 20.6): the Setup_Checklist, the Dashboard, a passing and a failing temporary Pack, both
  Example_Packs and Make my own copy, a Safety_Critical part, a Reprint, light and dark mode and a 360 px window.
- **Gates** (Req 20.2, 20.3): only the Workshop_Tests at each checkpoint; at the end, once, the SDK suite with
  `tests/test_docs.py`, `tests/test_packs.py`, `tests/test_catalogue.py`, the Workshop_Tests, ruff and compileall over
  `my_apps/BenchKeeper`, and `git diff --check`, each as a background command whose log under `.venv\_logs\` ends with
  its exit code. A failure is fixed at its cause (Req 20.4). No test re-checks any pack other than the two
  Example_Pack copies (Req 19.14).

## Known limits

- Costs and times are estimates; the fill factor stands in for walls, infill and supports.
- A pending Reprint lives in memory (N5): a Server restart between the Slicer start and Printed drops it.
- Versions saved while BenchKeeper is not running are not kept, and "current" is decided from file times (for
  Packs only; an Example_Pack's state never depends on file times).
- An Example_Pack is checked only by the Workshop_Tests on a copy; an SDK change that breaks it shows as "This
  example no longer builds" in BenchKeeper and as a failing test.
- A check that Kiro runs in its own window at the same moment as the AutoChecker can make one of the two fail; the
  next look takes the report the other wrote.
- The 3D view needs cdn.jsdelivr.net for three.js; the rest of the page works without it.
- The Workshop_Allow_List governs only the chat in BenchKeeper's Chat_Panel; what Kiro does in its own window, and
  what a Saved_Permission_Rule allows, is outside it.
