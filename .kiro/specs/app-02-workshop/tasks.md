# Implementation Plan: BenchKeeper (App 2)

## Overview

BenchKeeper is built in Python 3.12 (standard library only, plus the SDK with `geometry-mesh`) with one page using
three.js 0.160.0, inside `my_apps/BenchKeeper/`. The order is: the server and request gate, the settings, Packs with the
AutoChecker and the Print_Block, the tools and Kiro messages, the Parts_Shelf and the safety block, costs with the
Print_Log and Reprint, the Dashboard and the page, the chat, the two Example_Packs, and last the documents, the full
gates and the commit. Each part ends with a checkpoint that runs only the Workshop_Tests.

Modules that the design marks "copied" are copied from `my_apps/MoldAndMagic/` once Mold & Magic is finished, then renamed to
`workshop_*`, adapted as the design's table "Modules copied from Mold & Magic's design" says, and never imported from
`my_apps/MoldAndMagic/` at run time (Req 16.2). The SDK is frozen: BenchKeeper uses only the public names of
`shapein3d.parts`, `shapein3d.geometry.measure_mesh` and `python -m shapein3d.parts check` (Req 16.1, 16.5).

## Tasks

- [x] 1. Lay out `my_apps/BenchKeeper/` and the test harness
  - Create `main.py` (stub), `Assets/`, `tests/`, `examples/tools/`, `examples/parts/`, `tools/.gitkeep`, `parts/.gitkeep`
  - Write `tests/conftest.py`: `my_apps/BenchKeeper` first on `sys.path`, an audit hook that blocks every socket not to 127.0.0.1, removal of every `*_API_KEY` variable, a guard that fails any test that would start the real Kiro_CLI, and temporary-folder fixtures of a minimal BenchKeeper layout
  - Write `tests/requirements.txt` with pytest and Hypothesis 6.170.26 (test tools only)
  - Add the D2 block of the design's Data Models to `.gitignore`, keeping `my_apps/BenchKeeper/examples/` tracked
  - _Requirements: 16.3, 16.6, 16.7, 19.1, 19.2, 19.13_

- [x] 2. Server foundation and request gate
  - [x] 2.1 Implement `workshop_paths.py` and `workshop_files.py`
    - Copy `studio_paths` and `studio_files` from `my_apps/MoldAndMagic/` and adapt: Pack pattern `^(TL|PT)[1-9][0-9]*_[a-z0-9_]+$` (at most 80 characters), `TL` only directly inside the real `tools/`, `PT` only inside the real `parts/`, `example_dir` for the two Example_Packs only, `next_pack_name`
    - Bounded reads, atomic writes through a temporary file and `os.replace`, strict JSON, the shared two-file write with rollback
    - _Requirements: 2.3, 2.5, 3.8, 6.8, 8.4_

  - [x]* 2.2 Write property test for Pack name resolution
    - **Property 10: A Pack name resolves only inside its own folder**
    - File `tests/test_workshop_prop10_paths.py`
    - **Validates: Requirements 2.3**

  - [x] 2.3 Implement `workshop_server.py` and the `workshop_app.py` skeleton
    - Copy Mold & Magic's request gate, router, CSP and headers; adapt Host to `127.0.0.1:8750` / `localhost:8750`, BenchKeeper Pack segments, the `/api/examples/` refusal code `example_read_only`, a 64 KB JSON body limit with the 10 MB Photo exception, no `Access-Control-Allow-*` header
    - `WorkshopServer` with exclusive bind of 127.0.0.1:8750; `GET /api/identity` answering `shapein3d-workshop`; static `/` and the `Assets/` allow-list; JSON errors as Plain_Messages with details to `.venv/_logs/workshop.log`
    - `WorkshopApp` holds one method per route returning plain data, so tests call it without HTTP
    - _Requirements: 1.3, 1.5, 2.1, 2.2, 2.4, 2.5, 2.8, 15.3, 15.4_

  - [x] 2.4 Implement `main.py` and `workshop_launcher.py`
    - Copy Mold & Magic's launcher and adapt: one port 8750, no port search; a bind failure asks `/api/identity` and reuses this repository's BenchKeeper (exit 0) or prints the D1 port message and exits 4; modes foreground, `--stop`, `--no-browser`
    - `main.py` checks Python 3.12 and `shapein3d.parts`, restarts with the `.venv` Python, else prints the root README's install commands and exits 1
    - Write `state.json` (port, pid, instance, token, theme); console prints only the two Plain_Message lines; Ctrl+C and window close stop the Server cleanly
    - _Requirements: 1.1, 1.2, 1.4, 1.6, 1.7, 1.8_

  - [x]* 2.5 Write property test for the change-request gate
    - **Property 11: A change or chat request needs POST, BenchKeeper's Host and Origin and the token**
    - File `tests/test_workshop_prop11_gate.py`
    - **Validates: Requirements 2.1, 2.2, 18.11, 19.9**

  - [x] 2.6 Write `tests/test_workshop_server.py` and `tests/test_workshop_imports.py`
    - Server: identity, wrong Host, wrong or missing Origin or token, traversal and unknown files refused, listens on 127.0.0.1:8750 only; a port held by a stand-in "Mold & Magic" gives the D1 message, a non-zero exit and no bind on another port; an injected exception gives a plain 500 and the Server keeps answering
    - Imports: an `ast` scan of every BenchKeeper Python file, tests included: only `shapein3d.parts.__all__` names and `shapein3d.geometry.measure_mesh`, no module starting with `_`, nothing from `my_apps/MoldAndMagic`, no AI vendor or model names
    - _Requirements: 1.4, 2.1, 2.5, 15.4, 16.1, 16.2, 16.8, 19.9, 19.10_

- [x] 3. Checkpoint: server foundation
  - Run only `python -m pytest -q -p no:cacheprovider my_apps/BenchKeeper/tests`. Ensure all tests pass, ask the user if questions arise.

- [x] 4. Settings and the Setup_Checklist
  - [x] 4.1 Implement `workshop_settings.py` and the `POST /api/settings/<item>` routes
    - The Settings_File model and one validator per item (`name`, `currency` with default `₹`, `printers`, `materials`, `machine`) with the ranges of the design; finite JSON numbers only; grams per hour, price per kg and machine cost "not set" until entered (D11)
    - Save one item: read, replace, validate the whole, atomic write; a refused value leaves the file byte for byte and answers the range; `setup.saved` drives the checklist; a broken file shows the checklist and is renamed to `workshop.json.broken-<time>` only at the first new save
    - _Requirements: 3.1, 3.2, 3.3, 3.4, 3.5, 3.7, 3.8, 3.9, 3.10, 3.11, 3.12_

  - [x] 4.2 Create `Assets/printers.json` and `Assets/materials.json`
    - `printers.json`: copy Mold & Magic's Printer_List from `my_apps/MoldAndMagic/Assets/` once it is finished; if it does not exist, read the makers' official pages with Fetch (bed size and nozzle, each with its https source and read date) (D12)
    - `materials.json`: PLA, PETG, ABS and TPU densities from a material maker's datasheet read with Fetch, each with the page's https URL and read date; fill 0.5; no price (D11)
    - Load both at start; `GET /api/printers` and `GET /api/catalogue` (id, label, shape, sizes, source of each `catalogue/` entry)
    - _Requirements: 3.4, 3.5, 3.6, 6.3, 20.5_

  - [x]* 4.3 Write property test for the settings round trip
    - **Property 14: Settings round-trip**
    - File `tests/test_workshop_prop14_settings.py`
    - **Validates: Requirements 3.10, 19.7**

  - [x] 4.4 Write `tests/test_workshop_settings.py` and `tests/test_workshop_data.py`
    - Each item saved and read back; an out-of-range value refused with the others unchanged; a broken file shows the checklist and is kept until a save
    - Every Printer_List entry and default density has its fields, positive values, an https source and a real date
    - _Requirements: 3.6, 3.9, 3.10, 3.11, 19.7, 19.12_

- [x] 5. Checkpoint: settings
  - Run only the Workshop_Tests. Ensure all tests pass, ask the user if questions arise.

- [x] 6. Packs, watcher, AutoChecker and the Print_Block
  - [x] 6.1 Implement `workshop_report.py` and `workshop_status.py`
    - Copy Mold & Magic's report parsing, 9-check marks and pack status; adapt the `fits_bed` dash and the comparison with the Workshop_Printers
    - Pure `print_gate`, `print_block` (shelf condition for Part_Packs, unreadable shelf blocks every Part_Pack, never for an Example_Pack), `block_reason`, `print_offer` (D10: no Design it, Reprint or Open in slicer without a printer), card states of Req 6.1
    - _Requirements: 3.13, 6.1, 9.1, 9.4, 10.1, 10.2, 10.7, 11.1, 11.6, 11.7_

  - [x] 6.2 Write property test for the Print_Block
    - **Property 1: The Print_Block holds only for a passing, current, safe Pack (key)**
    - File `tests/test_workshop_prop01_print_block.py`; generators for Pack facts, kinds and shelf states in `conftest.py`
    - **Validates: Requirements 2.9, 9.4, 10.1, 10.2, 10.4, 10.5, 10.7, 11.1, 11.2, 11.4, 11.6, 11.7, 12.5, 12.6, 19.5, 19.6, 19.15**

  - [x] 6.3 Implement the watcher, History, builds and runner
    - Copy and adapt `workshop_watcher.py` (looks at `tools/`, `parts/` and the three ledger files, never `examples/`), `workshop_history.py`, `workshop_builds.py` with `workshop_build_worker.py` (adds `volume_cm3_total` from `measure_mesh`), `workshop_runner.py` (log `workshop-check-<pack>.log`)
    - Routes `GET /api/packs/<pack>`, `/versions/<n>`, `/meshes/<sha256>`
    - _Requirements: 4.7, 9.1, 9.5, 9.6, 9.7, 14.1, 21.8_

  - [x] 6.4 Implement `workshop_checker.py` (AutoChecker) and wire it into the watcher
    - Pure `should_check(facts, now)` with the six conditions of the design; `kiro_check_started` / `kiro_check_ended`; the 5-second wait restarts after an allowed Kiro check ends without a Current_Report
    - Start `[sys.executable, "-m", "shapein3d.parts", "check", <pack>]` with an argument list through `workshop_runner`, null stdin, log ending with `exit <code>`, 900 s timeout killing the process group; "Checking…" hides print actions; killed on stop
    - _Requirements: 9.2, 9.3, 9.4, 9.8, 9.9, 9.10_

  - [x]* 6.5 Write property test for the AutoChecker
    - **Property 23: The AutoChecker starts a check only when every condition holds**
    - File `tests/test_workshop_prop23_checker.py`
    - **Validates: Requirements 9.2, 9.8, 9.9, 9.10, 19.16, 21.8**

  - [x] 6.6 Implement `workshop_packs.py`
    - `next_pack_name` with `os.mkdir` and retry on a clash; first `answers.json` and `notes.md` of a Tool_Pack (fixed questions, source "the person, BenchKeeper, <date>" or the `catalogue/` file) and of a Part_Pack (name and machine only); `tool_answers` reads them back
    - `copy_tool_to_part` (D8): three files byte for byte through a temporary folder, the "Copied from" line, folder removed if the shelf write fails
    - The Test_Piece_Tip on every Tool_Pack view; no Safety_Critical field on a Tool_Pack
    - _Requirements: 6.8, 6.9, 6.10, 8.4, 8.6, 8.7_

  - [x] 6.7 Implement Approve, Slicer_Finder and their routes
    - Copy and adapt `workshop_approve.py` (gate is the Print_Block, "BenchKeeper" wording, both files or neither) and `workshop_slicers.py`
    - `POST /api/packs/<pack>/approve`, `POST /api/packs/<pack>/open-in-slicer` (Tool_Packs only; `use_reprint` for a Part_Pack), `GET /api/packs/<pack>/part.stl` (needs an offered Reprint id for a Part_Pack); each decides the Print_Block from disk; `part_NOT_OK.stl` never served
    - _Requirements: 10.4, 10.5, 12.1, 12.2, 12.3, 12.4, 12.5, 12.6_

  - [x] 6.8 Write `tests/test_workshop_checker.py`, `tests/test_workshop_print_routes.py` and `tests/test_workshop_packs.py`
    - AutoChecker with a stand-in check: once per design version, not while an allowed Kiro check runs, wait restarts after it, shortened timeout stops it
    - A failing, unchecked and out-of-date Pack refused by every print route with findings and Fix with Kiro; Approve once; Open in slicer with a stand-in start; no slicer offers Download STL
    - New Tool_Pack and copied tool carry the Test_Piece_Tip; no safety flag on a tool; Save as a spare part copies the three files with the notes line
    - _Requirements: 6.9, 6.10, 8.6, 9.2, 9.3, 9.8, 9.9, 9.10, 10.2, 10.4, 12.1, 12.4, 19.6, 19.16_

- [x] 7. Checkpoint: packs, checker and print block
  - Run only the Workshop_Tests. Ensure all tests pass, ask the user if questions arise.

- [x] 8. Tools and messages for Kiro
  - [x] 8.1 Implement `workshop_messages.py`
    - Pure Job_Message, part message, Fix with Kiro (N8 cut to whole finding lines with "and <n> more findings in report.txt") and typed message; `one_line`, `format_mm`, doubled Clearance with `Decimal`; `TooLong` over 2,000 characters naming the field
    - No Photo, stock, cost, price or Print_Log value in any message
    - _Requirements: 7.1, 7.4, 7.5, 7.6, 7.7, 7.8, 8.5, 8.7, 10.3, 10.6, 17.3_

  - [x] 8.2 Write property test for the Job_Message
    - **Property 7: The Job_Message holds each answer once and nothing else of the person's (key)**
    - File `tests/test_workshop_prop07_job_message.py`
    - **Validates: Requirements 7.1, 7.4, 7.5, 7.6, 7.7, 19.11**

  - [x]* 8.3 Write property test for message length
    - **Property 8: A message over 2,000 characters is never sent or copied**
    - File `tests/test_workshop_prop08_message_length.py`
    - **Validates: Requirements 7.8, 10.3, 10.6, 19.17**

  - [x] 8.4 Implement `POST /api/tools`, the Tools list and the message query
    - Validate the Make a tool answers (Workpiece box, cylinder or catalogue entry, count 1 to 500, reachable and description up to 500, Clearance 0.0 to 5.0 default 0.3, Job_Type list); refuse with the field and range and create nothing; `no_printer` without a Workshop_Printer
    - Tools list highest TL first with state and "Approved"; `GET /api/packs/<pack>?message=<kind>` returns the prepared text for the copy fallback
    - _Requirements: 3.13, 6.1, 6.2, 6.3, 6.4, 6.5, 6.6, 6.7, 6.8, 18.8_

  - [x] 8.5 Write `tests/test_workshop_messages.py`
    - Fixed examples of the Job_Message, part message and Fix with Kiro; too long refused; a Report too long cut to whole lines ending with the "more findings" line; invalid tool answers create no folder
    - _Requirements: 6.7, 7.1, 7.8, 8.5, 10.3, 10.6, 19.11, 19.17_

- [x] 9. Checkpoint: tools
  - Run only the Workshop_Tests. Ensure all tests pass, ask the user if questions arise.

- [x] 10. Parts shelf and the safety-critical block
  - [x] 10.1 Implement `workshop_shelf.py`
    - `shelf.json` model and checks; Add (safety answer required, creates the Part_Pack, removes it if the entry write fails), Edit (named fields only), Take one from stock, Delete (entry and Photo, Part_Pack and log kept), `set_safety` (yes in one step; clear only with the typed name, line in `notes.md` through the two-file write)
    - Every change under the LedgerLock with an atomic write; an unreadable `shelf.json` refuses every change and leaves the file untouched
    - _Requirements: 8.2, 8.3, 8.4, 8.8, 8.9, 8.10, 8.11, 11.3, 11.4, 11.5, 11.6_

  - [x] 10.2 Implement `workshop_photos.py` and the Photo routes
    - `photo_type` from the first bytes agreeing with `Content-Type`; read in 64 KB pieces up to 10,485,760 bytes; saved as `<pack>-<16 hex>.<ext>` in `photos/`; old Photo removed after the switch; `GET /api/photos/<name>` with the name pattern, fixed type and `nosniff`
    - _Requirements: 2.4, 2.6, 8.7_

  - [x] 10.3 Implement the shelf routes and wire the shelf into the Print_Block
    - `POST /api/shelf`, `/api/shelf/<pack>`, `/take`, `/safety`, `/delete`, `/photo`, and `fromTool` for Save as a spare part
    - Every print route reads `shelf.json` at decision time, so setting the flag takes effect at once; a Part_Pack with no entry offers "Add it to the parts shelf"
    - _Requirements: 8.1, 8.6, 10.7, 11.1, 11.2, 11.4_

  - [x]* 10.4 Write property test for clearing the safety flag
    - **Property 19: The safety flag is cleared only with the typed name, in both files**
    - File `tests/test_workshop_prop19_safety.py`
    - **Validates: Requirements 11.5**

  - [x] 10.5 Write `tests/test_workshop_shelf.py`
    - Add, edit, take one, delete keeps the Pack; safety flag set and cleared with the typed name; a Safety_Critical part refused by every print route whatever its check result; an unreadable `shelf.json` blocks every Part_Pack; a Part_Pack with no entry refused by every print route; a passing Part_Pack refused by open-in-slicer and download outside a Reprint; Photo type and size refusals
    - _Requirements: 2.6, 8.3, 8.8, 8.9, 8.10, 8.11, 10.7, 11.2, 11.5, 11.6, 12.6, 19.5_

- [x] 11. Checkpoint: parts shelf and safety
  - Run only the Workshop_Tests. Ensure all tests pass, ask the user if questions arise.

- [x] 12. Costs, Print_Log and Reprint
  - [x] 12.1 Implement `workshop_costs.py`
    - Pure `estimate(inputs) -> CostEstimate` with the six steps, `ok` / `not_set` / `cant_measure` states that pass to dependent steps, per-piece and total values unrounded, display rounding and the "how" texts, negative saving as "printing costs <amount> more"
    - Add the Cost_Estimate with printer, material and quantity choices to the Pack view
    - _Requirements: 14.1, 14.2, 14.3, 14.4, 14.5, 14.6, 14.7, 14.8_

  - [x] 12.2 Write property test for the cost formulas
    - **Property 2: Every cost step follows its formula, or says what is missing (key)**
    - File `tests/test_workshop_prop02_cost_formulas.py`
    - **Validates: Requirements 14.2, 14.3, 14.4, 14.5, 14.6, 14.8, 19.3**

  - [x] 12.3 Write property test for cost monotonicity
    - **Property 3: Costs move with their inputs (key)**
    - File `tests/test_workshop_prop03_cost_monotonic.py`
    - **Validates: Requirements 14.9, 19.3**

  - [x] 12.4 Implement `workshop_printlog.py`
    - The 11-field header; the N2 formula guard (`'` added and the field quoted for leading `=`, `+`, `-`, `@`, tab, carriage return or `'`); fixed number formats; append with one write, flush and fsync returning the size before; rollback with `os.truncate`; strict reader that removes the one added `'`, skips a torn last line and reports an unknown header as unreadable
    - _Requirements: 13.6, 13.7, 13.8, 13.9, 13.11_

  - [x] 12.5 Write property test for the Print_Log round trip
    - **Property 5: Print_Log lines round-trip, and no field reads as a formula (key)**
    - File `tests/test_workshop_prop05_printlog.py`
    - **Validates: Requirements 13.6, 13.7, 13.8, 19.4**

  - [x] 12.6 Implement `workshop_reprint.py` and the Reprint routes
    - In-memory pending Reprints with 128-bit ids (N5); open: quantity 1 to 500, Reason, saved printer and material, Print_Block from disk, readable log, stock + quantity at most 10,000 (N6), start the Slicer or answer a download link; `offered` set on start or served download
    - `record_reprint(paths, pending, writer)` under the LedgerLock with an injectable writer: Print_Block again, append the line, add the quantity for every Reason, roll back the line if the shelf write fails; Cancel changes nothing; default quantity `max(1, keep − in stock)`
    - `POST /api/reprints`, `/<id>/printed`, `/<id>/cancel`
    - _Requirements: 12.5, 12.6, 13.1, 13.2, 13.3, 13.4, 13.5, 13.9, 13.10, 13.12, 13.13_

  - [x] 12.7 Write property test for the Reprint record
    - **Property 4: A Reprint records both the log line and the stock, or neither (key)**
    - File `tests/test_workshop_prop04_reprint.py`
    - **Validates: Requirements 13.4, 13.5, 13.9, 13.11, 19.4**

  - [x] 12.8 Write `tests/test_workshop_costs.py` and `tests/test_workshop_reprint.py`
    - Volume from a real `build_design` of a small design through the worker; fixed "how" texts; "not set" and "can't be measured"; rounding; a negative saving
    - Printed appends one line and adds the quantity, "broke" included; Cancel and a failed start change nothing; a failing shelf write leaves both files unchanged; above 10,000 refused; a pending Reprint lost on Server stop records nothing; formula-like and `'`-leading values round-trip
    - _Requirements: 13.4, 13.5, 13.9, 13.13, 14.1, 14.6, 14.7, 14.8, 19.3, 19.4_

- [x] 13. Checkpoint: costs, log and reprint
  - Run only the Workshop_Tests. Ensure all tests pass, ask the user if questions arise.

- [x] 14. Dashboard, Next_Step_Line and the page
  - [x] 14.1 Implement `workshop_dashboard.py`, `next_step` and `GET /api/overview`
    - Pure Below_Stock order, the 10 recent prints, tools made with the 5 newest, Monthly_Saving for the local month in the current Currency with covered and left-out counts (D9, N7), the empty message; inputs never include the Example_Packs or the Example_Shelf
    - `next_step` with the 13 rows of Req 15.1 in order; the overview carries the line, events and revision
    - _Requirements: 4.1, 4.2, 4.3, 4.4, 4.5, 4.7, 4.8, 4.9, 14.10, 15.1, 15.2_

  - [x]* 14.2 Write property test for the Monthly_Saving
    - **Property 21: The Monthly_Saving sums exactly this month's complete lines**
    - File `tests/test_workshop_prop21_monthly_saving.py`
    - **Validates: Requirements 4.4, 4.5, 14.10, 19.18**

  - [x] 14.3 Build `workshop.html`, `Assets/workshop.js`, `Assets/workshop-view3d.js`, `Assets/workshop.css` and `Assets/favicon.svg`
    - Look up three.js 0.160.0 with Context7 first; copy Mold & Magic's 3D view and adapt the component colour
    - Header with name, workshop name and title, Next_Step_Line, light and dark switch; side navigation collapsing under 720 px; hash routes; Dashboard, Tools with Make a tool, Parts shelf with the unselected safety radios, Print log, Settings with the Setup_Checklist, Object_View with Cost_Estimate, Test_Piece_Tip and the print actions the offers allow, "Use the official replacement part" for a Safety_Critical part
    - Accent `#c2410c` / `#fb923c`, 44 px buttons with words, visible focus, 360 to 3840 px without horizontal scroll; every text inserted with `textContent`; the stopped-server banner and reconnect
    - _Requirements: 2.7, 3.1, 3.12, 3.13, 4.6, 5.1, 5.2, 5.3, 5.4, 5.5, 6.9, 8.1, 8.3, 9.1, 9.5, 10.2, 10.7, 11.1, 14.7, 15.5, 17.4_

  - [x] 14.4 Write `tests/test_workshop_dashboard.py`, `tests/test_workshop_nextstep.py`, `tests/test_workshop_look.py` and `tests/test_workshop_static.py`
    - Below_Stock order, recent prints, tools made, Monthly_Saving with a line in another currency left out and counted, the empty message
    - One example per row of Req 15.1; no printer hides Design it, Reprint and Open in slicer
    - Accents differ from `#2563eb` and `#60a5fa`, every colour pair in `workshop.css` at least 4.5:1
    - No `innerHTML`, `outerHTML`, `insertAdjacentHTML`, `document.write`, `eval` or `exec`; the only external script is three.js 0.160.0 from `cdn.jsdelivr.net`
    - _Requirements: 2.7, 3.13, 4.1, 4.4, 4.5, 4.8, 5.2, 15.1, 17.4, 19.18_

- [x] 15. Checkpoint: dashboard and page
  - Run only the Workshop_Tests. Ensure all tests pass, ask the user if questions arise.

- [x] 16. Kiro chat
  - [x] 16.1 Implement the Chat_Bridge
    - Copy and adapt `workshop_kiro_cli.py`, `workshop_jsonrpc.py` (`clientInfo.name` `shapein3d-workshop`), `workshop_saved_rules.py` (BenchKeeper's line) and `workshop_chat.py`
    - One `kiro-cli acp --agent-engine v3` process with an argument list, no shell, repository root as working folder, no `--trust-all-tools` or `--trust-tools`; Autopilot set and confirmed `off` before Chat_Available, and again after an `on` update; send kinds `message`, `design_tool`, `design_part`, `fix` built with `workshop_messages`; tells the AutoChecker when it allows a check; no chat text on disk or in the log; closing per Req 18.10 and on BenchKeeper stop
    - Routes `POST /api/chat/poll`, `/send`, `/stop`, `/new`
    - _Requirements: 1.6, 7.2, 8.5, 9.9, 9.10, 10.3, 18.1, 18.2, 18.7, 18.9, 18.10, 18.11, 18.12, 18.13_

  - [x] 16.2 Implement `workshop_permissions.py` (Workshop_Allow_List)
    - Copy Mold & Magic's `decide` and adapt the write rule (inside an existing Tool_Pack or Part_Pack except its check files and `history/`, or inside `catalogue/`; refuse `examples/`, a not-yet-existing pack folder, the ledger files, `photos/`, `state.json`, the code, `packs/`) and the check-folder rule; decide only from structured fields; `allow_once`, else `reject_once`, else `cancelled`; plain-words lines
    - Leave catalogue entry checking to the existing guard hooks, unchanged
    - _Requirements: 18.3, 18.4, 18.5, 18.6, 18.7, 18.14, 18.15_

  - [x] 16.3 Write property test for the Workshop_Allow_List
    - **Property 6: Kiro may write only inside a Pack and run only the exact commands (key)**
    - File `tests/test_workshop_prop06_permissions.py`; write-path and command generators over a temporary repository in `conftest.py`
    - **Validates: Requirements 18.3, 18.5, 18.14, 19.8**

  - [x] 16.4 Build `Assets/workshop-chat.js` and wire the buttons
    - Copy Mold & Magic's chat panel script and adapt: Design it, Fix with Kiro and Send, each showing whether it sends or copies; the copy fallback with the install command or `kiro-cli login`; "Copied: now paste it into Kiro's chat (Ctrl+V)" with Cmd+V on a Mac; the Credits_Line and the saved-rules line; text inserted with `textContent`
    - _Requirements: 7.2, 7.3, 18.1, 18.8, 18.9_

  - [x] 16.5 Write `tests/chat_stand_in.py`, `tests/chat_scenarios/*.json` and `tests/test_workshop_chat.py`
    - Scenarios `stream`, `signed_out`, `autopilot_on`, `permissions` (BenchKeeper paths), `ignore_eof`, `presets`
    - A streamed reply; Autopilot off before Chat_Available; allowed writes in an existing Tool_Pack and in `catalogue/` with `allow_once`; `reject_once` for a write outside the Packs and `catalogue/`, to `report.txt`, into `history/`, to `shelf.json`, to `print_log.csv`, in `examples/`, creating a new pack folder, a chained check and another MCP server; copy fallback with no Kiro_CLI and when Signed_Out; the saved-rules line; the stand-in stopped when BenchKeeper stops; never the real Kiro_CLI
    - _Requirements: 18.1, 18.2, 18.5, 18.8, 18.9, 18.10, 18.14, 19.8, 19.13_

- [x] 17. Checkpoint: chat
  - Run only the Workshop_Tests. Ensure all tests pass, ask the user if questions arise.

- [x] 18. Example_Packs
  - [x] 18.1 Make the tool Example_Pack, a drilling guide, in `examples/tools/TL1_<name>/`
    - Run the Blocks_Command and use only its blocks; take every size in the order of `.kiro/steering/geometry-rules.md` (catalogue, official spec page read with Fetch and saved to `catalogue/` with its source, then the person); invent no size
    - Look up similar printable designs with thingfinder for typical sizes and known problems only, copy no model, record each link and licence in `notes.md`
    - Keep the workpiece as a component; openings larger by twice the 0.3 mm Clearance (Req 7.6); each size's source in `answers.json`
    - Run the Check_Command until it exits 0, fixing the design and never a rule (stop and report after 8 failed checks in a row); keep the `report.txt`, `part.stl` and `preview.html` it wrote
    - _Requirements: 21.1, 21.2, 21.3, 7.6_

  - [x] 18.2 Make the spare-part Example_Pack, a knob or a clip, in `examples/parts/PT1_<name>/` and `examples/example_shelf.json`
    - Same sourcing, references, check and stop rules as 18.1; anything the blocks cannot make (for example a screw thread) is replaced by a block-made alternative such as a nut pocket, with the nut's size sourced
    - `example_shelf.json`: one entry for the part, `safetyCritical` false, `photo` null, `costToBuy` null
    - _Requirements: 21.1, 21.2, 21.3, 21.4_

  - [x] 18.3 Implement `workshop_examples.py`, the example routes and the example view
    - Find the two folders once at start; read the Example_Shelf; state from the committed Report and an in-memory `build_design` result, never file times; "This example no longer builds: <reason>"
    - `GET /api/examples`, `/api/examples/<example>`, `/meshes/<sha256>`, `POST /api/examples/<example>/copy` (next free Tool_Pack or Part_Pack, three files byte for byte, the "Copied from" line, a new Shelf_Entry for the part with the safety question unanswered, folder removed on failure); every other change or print request answers `example_read_only`; nothing written in `examples/`
    - Page: Open the example chooser, `#/example/<example>` marked "Example (read-only)" with only Make my own copy and no History; works with no printer saved
    - _Requirements: 2.3, 2.9, 4.6, 15.1, 21.5, 21.6, 21.7, 21.8, 21.9, 21.10, 21.11, 21.12, 21.13_

  - [x] 18.4 Write `tests/test_workshop_examples.py`
    - Copy each Example_Pack to a temporary folder and run the real Check_Command on the copy offline: exit 0 and first line `PASSES EVERY CHECK` (no other pack is re-checked)
    - The Example_Shelf entry is not Safety_Critical, with no Photo and no cost; every change and print route refuses both examples; state unchanged by file times; a broken example shows "no longer builds"; Make my own copy creates the next free Pack with the three files and the notes line and is then auto-checked; examples absent from the Dashboard, Parts_Shelf and Print_Log; nothing under `examples/` changes
    - _Requirements: 2.9, 4.9, 19.14, 19.15, 21.4, 21.8, 21.9, 21.10, 21.11, 21.12, 21.13_

- [x] 19. Checkpoint: examples
  - Run only the Workshop_Tests. Ensure all tests pass, ask the user if questions arise.

- [x] 20. Documents, full gates and commit
  - [x] 20.1 Write `my_apps/BenchKeeper/README.md` and `tests/test_workshop_docs.py`
    - Quick start: install as the root README says, `python my_apps/BenchKeeper/main.py`, `http://127.0.0.1:8750/`, the Setup_Checklist, Open the example, Make a tool with the Test_Piece_Tip, Add a spare part, Reprint, `kiro-cli login` for chat
    - A "Privacy" section in plain words: BenchKeeper itself sends nothing off the computer; stock, costs, prices, Photos and the Print_Log are never sent to Kiro; only the messages the person sends to Kiro in the chat leave the computer, through the Kiro_CLI with the person's own sign-in
    - The test checks these items are present
    - _Requirements: 17.5, 20.7_

  - [x] 20.2 Add the "BenchKeeper (App 2)" section to the root `README.md`
    - A short section saying what BenchKeeper is for, listed in the Contents list, linking to `my_apps/BenchKeeper/README.md`; every relative link and anchor resolves as `packages/shapein3d-sdk/tests/test_docs.py` checks
    - _Requirements: 20.8_

  - [x] 20.3 Run the full gates once
    - The SDK suite (`python -m pytest -q` from `packages/shapein3d-sdk`, with `tests/test_docs.py`), `tests/test_packs.py`, `tests/test_catalogue.py`, the Workshop_Tests, ruff and compileall over `my_apps/BenchKeeper`, and `git diff --check`
    - Fix any failure at its cause; never remove, skip or weaken a test; confirm nothing under `packages/shapein3d-sdk/`, `my_apps/MoldAndMagic/`, `.kiro/steering/` or `.kiro/hooks/` changed
    - _Requirements: 16.5, 20.2, 20.3, 20.4_

  - [x] 20.4 Commit
    - Before committing: the browser check of Req 20.6 (Setup_Checklist, Dashboard, a passing and a failing Pack, both Example_Packs and Make my own copy, a Safety_Critical part, a Reprint, light and dark mode, 360 px) is done by hand by the person; it is not a coding task, and the commit waits until it is done
    - Stage files by name; check that no `.env` other than `.env.example`, nothing under `.venv/` and no D2 file is staged, and that both Example_Packs and `example_shelf.json` are staged
    - One commit `Add BenchKeeper (App 2)`; ask the person before any push
    - _Requirements: 16.8, 20.9_

## Notes

- Every command in these tasks (pytest, the Check_Command, the Blocks_Command, ruff, compileall, git) runs as a
  background process with its output in a log file under `.venv\_logs\` that ends with the exit code
  (`"exit $LASTEXITCODE"`), and the log is read with the file reader, as `.kiro/steering/tech.md` describes.
- Checkpoints run only `python -m pytest -q -p no:cacheprovider my_apps/BenchKeeper/tests`: offline, no sign-in, no
  credits. The SDK suite and the repository tests run once, in task 20.3.
- Tasks marked with `*` are optional property tests (Properties 8, 10, 11, 14, 19, 21 and 23). Properties 1 to 7 are
  required. The other design properties (9, 12, 13, 15 to 18, 20, 22, 24 to 40) have no task; the example tests of
  each part cover their requirements.
- "Copied" modules are copied from `my_apps/MoldAndMagic/` once Mold & Magic is finished, then adapted; BenchKeeper never
  imports from or reads `my_apps/MoldAndMagic/` at run time. The SDK is frozen and used only through its public names and
  `python -m shapein3d.parts check`.
- Before writing code that uses three.js or the Python standard library (`csv`, `http.server`, `subprocess`,
  `os.replace`, `os.truncate`), look up the docs with Context7 (Req 20.5).
- The browser check of Req 20.6 (Setup_Checklist, Dashboard, a passing and a failing Pack, both Example_Packs and Make
  my own copy, a Safety_Critical part, a Reprint, light and dark mode, 360 px) is done by hand just before the commit in
  task 20.4, as that task's first bullet says; it is not a coding task.
- The unseen-request test (10 requests for objects not in `packs/`) is run once for the whole project, both apps, in a
  later final polish step outside this spec; `tests/unseen_results.md` is not written here.
- Code, comments, documents and the commit message name no AI vendor, model or coding assistant.

## Task Dependency Graph

```json
{
  "waves": [
    { "id": 0, "tasks": ["1"] },
    { "id": 1, "tasks": ["2.1"] },
    { "id": 2, "tasks": ["2.2", "2.3"] },
    { "id": 3, "tasks": ["2.4", "2.5"] },
    { "id": 4, "tasks": ["2.6"] },
    { "id": 5, "tasks": ["3"] },
    { "id": 6, "tasks": ["4.1"] },
    { "id": 7, "tasks": ["4.2", "4.3"] },
    { "id": 8, "tasks": ["4.4"] },
    { "id": 9, "tasks": ["5"] },
    { "id": 10, "tasks": ["6.1"] },
    { "id": 11, "tasks": ["6.2", "6.3"] },
    { "id": 12, "tasks": ["6.4", "6.6"] },
    { "id": 13, "tasks": ["6.5", "6.7"] },
    { "id": 14, "tasks": ["6.8"] },
    { "id": 15, "tasks": ["7"] },
    { "id": 16, "tasks": ["8.1"] },
    { "id": 17, "tasks": ["8.2", "8.3", "8.4"] },
    { "id": 18, "tasks": ["8.5"] },
    { "id": 19, "tasks": ["9"] },
    { "id": 20, "tasks": ["10.1", "10.2"] },
    { "id": 21, "tasks": ["10.3"] },
    { "id": 22, "tasks": ["10.4", "10.5"] },
    { "id": 23, "tasks": ["11"] },
    { "id": 24, "tasks": ["12.1", "12.4"] },
    { "id": 25, "tasks": ["12.2", "12.3", "12.5", "12.6"] },
    { "id": 26, "tasks": ["12.7", "12.8"] },
    { "id": 27, "tasks": ["13"] },
    { "id": 28, "tasks": ["14.1"] },
    { "id": 29, "tasks": ["14.2", "14.3"] },
    { "id": 30, "tasks": ["14.4"] },
    { "id": 31, "tasks": ["15"] },
    { "id": 32, "tasks": ["16.1", "16.2"] },
    { "id": 33, "tasks": ["16.3", "16.4"] },
    { "id": 34, "tasks": ["16.5"] },
    { "id": 35, "tasks": ["17"] },
    { "id": 36, "tasks": ["18.1", "18.2"] },
    { "id": 37, "tasks": ["18.3"] },
    { "id": 38, "tasks": ["18.4"] },
    { "id": 39, "tasks": ["19"] },
    { "id": 40, "tasks": ["20.1", "20.2"] },
    { "id": 41, "tasks": ["20.3"] },
    { "id": 42, "tasks": ["20.4"] }
  ]
}
```
