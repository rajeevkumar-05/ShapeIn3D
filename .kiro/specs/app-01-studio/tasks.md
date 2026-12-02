# Implementation Plan: Mold & Magic (App 1)

## Overview

Mold & Magic and its chat are built together in `my_apps/MoldAndMagic/`. The server code is Python 3.12 or later, using the
standard library and the SDK names that Requirement 21.1 allows. The page is JavaScript ES modules with three.js
0.160.0, and the tests use pytest and Hypothesis. The order is: a baseline of every gate; the pure logic, each module
with its property tests; the build worker, watcher, server and routes; the Chat_Bridge and its routes; the launcher;
the page; the steering edit, the hook, the setup scripts, the README and `.gitignore`; every gate again; and last, the
Live_Check against the real Kiro CLI, whose closing sub-tasks are the report, the commit and the push
(Requirement 24.8). Each step uses only code from earlier steps, and the server, the launcher and the page wire
everything together. The design's sections are referred to by their headings, for example [Request gate].

## Tasks

- [x] 1. Baseline and test tools
  - [x] 1.1 Run every gate before any change and record the results
    - Before creating any file, run each command in the background with the `.venv` Python, with its output in its own
      log under `.venv\_logs\` that ends with `exit <code>` (see Notes). From `packages/shapein3d-sdk`, run
      `python -W error::DeprecationWarning -m pytest -q -p no:cacheprovider`, `python scripts/check_types.py`,
      `python -W error scripts/determinism_report.py`, `python -m ruff check --config pyproject.toml . ../../examples`
      and `python -W error -m compileall -q src tests scripts benchmarks ../../examples`. From the repository root, run
      `python -m pytest -q -p no:cacheprovider tests/test_packs.py tests/test_catalogue.py` (allow up to 900 s per
      pack) and `git diff --check`.
    - Write each command's counts (passed, skipped, subtests), the baseline entry count of `check_types.py` and each
      exit code to `.venv\_logs\studio_baseline_summary.log`, together with `git status --porcelain`, the branch and
      the URL of `origin`.
    - If a gate fails before the change, stop and tell the person before changing anything.
    - _Requirements: 23.1, 23.2, 21.8_

  - [x] 1.2 Add Mold & Magic's test tools and the offline test fixtures
    - Create `my_apps/MoldAndMagic/tests/requirements.txt` with `pytest` and `hypothesis==6.170.26`. Install it into `.venv`
      only (`.venv\Scripts\python.exe -m pip install -r my_apps/MoldAndMagic/tests/requirements.txt`, in the background with
      a log), and add nothing to the SDK's `pyproject.toml`, extras or constraints. Confirm that `ruff` and `mypy` are
      available in `.venv`.
    - Create `my_apps/MoldAndMagic/tests/mypy.ini` as [Importable, linted and type-checked] gives it: `strict = True`,
      `python_version = 3.12`, the `pydantic.mypy` plugin, `mypy_path` and `files` through `$MYPY_CONFIG_FILE_DIR`,
      `exclude` for `tests/`, `follow_imports = silent` and `ignore_missing_imports` for `manifold3d.*`.
    - Create `my_apps/MoldAndMagic/tests/conftest.py` with:
      - `my_apps/MoldAndMagic` first on `sys.path`;
      - every environment variable whose name ends in `_API_KEY` removed;
      - every socket connection to an address other than 127.0.0.1 blocked by an audit hook, as
        `tests/test_local_first.py` does;
      - a Hypothesis profile with `max_examples=100`, `deadline=None` and `database=None`, so that no `.hypothesis/`
        folder appears in the repository;
      - a fixture that makes a temporary repository: copies of `packs/` and `.kiro/hooks/`, an empty `catalogue/`, a
        `.venv/_logs/` of its own, and no `.kiro/settings/` unless a test adds one;
      - a recorder of every path that a test opens for writing, creates, renames or replaces (audit hooks on `open`,
        `os.mkdir`, `os.rename` and `os.replace`);
      - a check at the end of the session that the repository, outside `.venv/` and `__pycache__/`, is unchanged.
    - `tests/` gets no `__init__.py`, and every test file is named `test_studio_*.py`.
    - Check the setup with a run from the repository root that collects no tests.
    - _Requirements: 21.3, 21.4, 22.1, 22.2, 22.14_

- [x] 2. Paths, files and pack names
  - [x] 2.1 Implement `my_apps/MoldAndMagic/studio_paths.py`
    - `StudioPaths`: the repository root, found from the module's own location, and `packs/`, `catalogue/`, `.kiro/`,
      `.venv/`, `.venv/_logs/`, `my_apps/MoldAndMagic/state.json`, `my_printer.json` and `Assets/`, each one overridable for
      the tests.
    - `is_pack_name`: `^OB[1-9][0-9]*_[a-z0-9_]+$`, at most 255 characters.
    - `pack_dir`: resolves with links followed, and accepts only a folder whose parent is the real `packs/` and whose
      name is exactly the segment.
    - The path rules of [Request gate]: the allowed characters per segment, and refusal of `.` and `..` segments,
      `%`, `\`, `//`, control characters and absolute-form targets before any parsing.
    - _Requirements: 2.4, 2.6, 2.8, 21.10_

  - [x] 2.2 Write the property test for pack names in `tests/test_studio_security.py`
    - **Property 1: A pack name resolves only inside packs/**
    - **Validates: Requirements 2.4, 2.6**
    - Generate valid and invalid names, names with `..`, separators, drives, backslashes or `%`, and links inside a
      temporary `packs/` that point in and out of it.

  - [x] 2.3 Implement `my_apps/MoldAndMagic/studio_files.py`
    - Bounded reads: 1 MB for `report.txt`, `answers.json` and `notes.md`, and 1,000,001 bytes for `design.json`.
    - Strict JSON: no repeated keys, no NaN or Infinity.
    - An atomic write: a temporary file in the same folder, flushed and synced, then `os.replace`, with the temporary
      file removed on every way out.
    - Appending one line with one `write`, then a flush and a sync.
    - The newline style (CRLF when the file has more CRLF than lone LF, otherwise LF), with a BOM kept.
    - The Studio_Log, `.venv/_logs/studio.log`, rotated at 1 MB with one old copy, through one named logger that
      every module uses. It never records the token, a request body, chat text or a permission's resource.
    - _Requirements: 2.7, 7.8, 10.3, 16.1, 30.7_

  - [x]* 2.4 Write unit tests for `studio_files.py` in `tests/test_studio_files.py`
    - Cover the read limits, the strict JSON refusals, an atomic write interrupted by an injected error, the newline
      detection, the BOM and the log rotation.
    - _Requirements: 2.7, 10.3_

- [x] 3. Report parsing and the 9 checks
  - [x] 3.1 Implement `my_apps/MoldAndMagic/studio_report.py`
    - `parse_report(text)`: returns a `ParsedReport` or `Unreadable` and never raises, following the three steps of
      [Report and the 9 checks].
    - The Wording table: titles, short reasons, tick reasons, when each rule applies, the reasons for a dash, and
      `build`, `design` and `export`.
    - The design facts that applicability needs (`DesignFacts`).
    - Marks by the design's order of precedence, with "and <n> more" and the Details. A rule of `RULES` that has no
      wording shows its `description`.
    - Values in plain words, for example `0.5 mm; needs at least 0.8 mm`.
    - The findings under the status line, without the `<rule>: ` prefix.
    - The `fits_bed` note when the Printer_File differs from the design's printer, and greyed marks while the Pack is
      Pending.
    - `RULES` is read from `shapein3d.parts` once, when the module loads.
    - _Requirements: 5.1, 5.9, 6.1, 6.2, 6.3, 6.4, 6.5, 6.6, 6.7, 6.8, 6.9, 6.10_

  - [x] 3.2 Write the property test for the report round trip in `tests/test_studio_report.py`
    - **Property 9: A report Mold & Magic can write round-trips through the parser**
    - **Validates: Requirements 5.1**
    - Use the `report.txt` that the public check command writes as the oracle: run
      `python -m shapein3d.parts check <copy>` on temporary copies of a tiny passing design and a tiny failing one,
      and parse each result. Add a generated round trip of rendered findings through `parse_report`. No private SDK
      name is imported, in Mold & Magic's code or in its tests (see Notes).

  - [x] 3.3 Write the property test for non-conforming reports in `tests/test_studio_errors.py`
    - **Property 10: A non-conforming report is Unreadable, never a wrong pass**
    - **Validates: Requirements 5.9**

  - [x] 3.4 Write the property test for the mark precedence in `tests/test_studio_object.py`
    - **Property 11: Every rule gets exactly one mark by the precedence**
    - **Validates: Requirements 6.1, 6.3, 6.4, 6.8**

  - [x] 3.5 Write the property test for applicability in `tests/test_studio_object.py`
    - **Property 12: Applicability matches the Wording table**
    - **Validates: Requirements 6.5**

  - [x]* 3.6 Write the property test for findings outside the panel in `tests/test_studio_object.py`
    - **Property 13: Non-panel findings go under the status line only**
    - **Validates: Requirements 6.10**

- [x] 4. Pack status, Print_Gate, approvals and the next step line
  - [x] 4.1 Implement `my_apps/MoldAndMagic/studio_status.py`
    - `PackFacts` to `PackStatus`, with an injectable clock: Current_Report, Pending, Kiro_Working, Not_Checked
      (900 s), the 10 s wait while a Report is missing, and "maybe for an earlier version".
    - The card state, in the order of [Watcher and pack status]; the status line with its spinner; and the previous
      findings greyed.
    - Approval counting, the pure Print_Gate, and when to offer Check it now.
    - `next_step(situation)`: every row of the requirements' next step table, the two situations confirmed below it,
      and row 2's wording by Chat_Available.
    - The Notice texts `ifOpen` and `ifOther`, using the failed-in-a-row count.
    - _Requirements: 3.3, 5.2, 5.3, 5.7, 5.8, 5.9, 7.3, 7.4, 7.5, 9.1, 9.2, 9.3, 10.6, 14.1, 15.1, 15.2, 15.3, 15.4_

  - [x] 4.2 Write the property test for card states in `tests/test_studio_overview.py`
    - **Property 5: Every file situation gives exactly one card state**
    - **Validates: Requirements 3.3**

  - [x] 4.3 Write the property test for approval counting in `tests/test_studio_approve.py`
    - **Property 25: Approval counting follows the version digits**
    - **Validates: Requirements 10.6**

  - [x] 4.4 Write the property test for the next step line in `tests/test_studio_nextstep.py`
    - **Property 32: The next-step line is the first matching row**
    - **Validates: Requirements 14.1**

  - [x]* 4.5 Write the property test for Notice texts in `tests/test_studio_notices.py`
    - **Property 33: The notice text follows the report transition**
    - **Validates: Requirements 15.1, 15.2, 15.3, 15.4**

  - [x] 4.6 Write examples for every next step row and every Print_Gate condition in `tests/test_studio_nextstep.py`
    - One example per row of the next step table (rows 1 to 16, row 2 with and without chat), the two confirmed
      situations, and each Print_Gate condition on its own.
    - _Requirements: 22.10, 14.1, 9.1, 9.3_

- [x] 5. History
  - [x] 5.1 Implement `my_apps/MoldAndMagic/studio_history.py`
    - `HistoryKeeper` with the four steps of [HistoryKeeper].
    - `vNNNN.json` copies created with mode `"xb"`, then flushed and synced.
    - `history.jsonl`, append-only. A torn last line is skipped, and the next number is above both the log's numbers
      and the copies' names.
    - The results `passes`, `fails` (with `maybe_earlier`), `cant_be_read` and `not_checked`, each written once.
    - The log is read the first time the keeper looks at a pack. When the History cannot be written, the keeper
      works in memory and says so.
    - The fixed and still-failing checks for the History list.
    - _Requirements: 8.1, 8.2, 8.3, 8.4, 8.5, 8.6, 8.7, 8.9, 8.10_

  - [x] 5.2 Write the property test for Version numbering in `tests/test_studio_history.py`
    - **Property 17: Versions are the distinct contents, numbered in order**
    - **Validates: Requirements 8.1, 8.2, 8.3**

  - [x] 5.3 Write the property test for Version results in `tests/test_studio_history.py`
    - **Property 18: Each Version gets the right result**
    - **Validates: Requirements 8.4, 8.5, 8.6**
    - Together with Property 17, this covers Requirement 22.6.

  - [x]* 5.4 Write the property test for fixed and still-failing checks in `tests/test_studio_history.py`
    - **Property 19: The fixed and still-failing sets are the rule-set differences**
    - **Validates: Requirements 8.7**

  - [x] 5.5 Write the property test for the append-only History in `tests/test_studio_history.py`
    - **Property 20: The History is append-only with safe names**
    - **Validates: Requirements 8.9, 8.10**
    - Read the `matcher` of every `.kiro/hooks/*.json` from the temporary repository.

- [x] 6. Approve
  - [x] 6.1 Implement `my_apps/MoldAndMagic/studio_approve.py`
    - Steps 2 to 7 of [Approve]:
      - the `answers.json` entry and the `notes.md` line, built from the Version number, the first 12 hex digits of
        its SHA-256 and the person's local date;
      - a scanner that skips JSON strings, finds the end of the last element of the top-level `answers` array and
        copies that element's layout;
      - the file's own newline, and the `## Approvals` section created at the end when it is missing;
      - the check before writing, then the two temporary files, the re-read of both originals, `os.replace` in order,
        and the rollback;
      - nothing written when the Version is already approved;
      - the refusal codes `files_not_usual`, `files_changed` and `write_failed`.
    - The file writes are injectable, for Property 23.
    - _Requirements: 10.1, 10.2, 10.3, 10.4, 10.5, 10.7_

  - [x] 6.2 Write the property test for the inserted text in `tests/test_studio_approve.py`
    - **Property 22: Approve preserves the old bytes and adds exactly one entry and one line**
    - **Validates: Requirements 10.1, 10.2, 10.3**

  - [x] 6.3 Write the property test for writing both files or neither in `tests/test_studio_approve.py`
    - **Property 23: Approve writes both files or neither**
    - **Validates: Requirements 10.4**

  - [x] 6.4 Write the property test for a second Approve in `tests/test_studio_approve.py`
    - **Property 24: Approve is idempotent for an approved version**
    - **Validates: Requirements 10.5**

- [x] 7. Slicers, printers and settings
  - [x] 7.1 Confirm the slicer locations with Fetch and implement `my_apps/MoldAndMagic/studio_slicers.py`
    - Read the makers' pages with Fetch for the Windows install folders of Bambu Studio and PrusaSlicer, which the
      design marks for confirmation, and for PrusaSlicer's free download page. Where a page says otherwise, the code
      follows the page, and the difference goes into the report of task 23.3.
    - `find_slicers(roots)`: checks only the fixed locations of [Slicer_Finder], each with its source, using
      `isfile` or `isdir`. It covers the Flatpak exports in both folders and Cura's folder pattern (the one folder it
      lists), highest version first.
    - `start_slicer`: an argument list per system (Windows `[exe, stl]` with the detached flags, macOS
      `["/usr/bin/open", "-a", bundle, stl]`, Linux `[export, stl]`), null stdio, `close_fds=True`, no shell, and an
      injectable start.
    - _Requirements: 12.1, 12.4, 12.5, 12.7, 2.8, 23.4_

  - [x] 7.2 Write the property test for the slicer finder in `tests/test_studio_slicers.py`
    - **Property 27: The slicer finder reports exactly the present slicers and starts safely**
    - **Validates: Requirements 12.1, 12.4**

  - [x] 7.3 Read the printers' official spec pages with Fetch and write `my_apps/MoldAndMagic/Assets/printers.json`
    - Read the candidates of [Settings, printer and welcome checklist] with Fetch. Write at least 6 printers from at
      least 2 makers (changed on 2026-12-01 at the person's decision) in the design's format: `id`, `maker`, `model`, `bed` [x, y, z], `nozzle`, `source` (the page's
      https address) and `read` (the date it was read).
    - Leave out any printer whose page does not state both the bed and the nozzle. No value is invented.
    - _Requirements: 13.10, 23.4_

  - [x] 7.4 Write the property test for the Printer_List in `tests/test_studio_printers.py`
    - **Property 31: Every Printer_List entry is complete and sourced**
    - **Validates: Requirements 13.10, 22.11**

  - [x] 7.5 Implement `my_apps/MoldAndMagic/studio_settings.py`
    - The Studio_State (format 1): the server block, the `welcome` flags, `lastPack`, `theme` and `slicer`. A missing
      or broken file counts as empty and is logged. The file is written atomically under a lock.
    - Loading and checking the Printer_List.
    - The Printer_File for the three choices (a list printer; a custom one with each bed side from 50 to 1000 mm and
      the nozzle from 0.1 to 2.0 mm; "I don't know", which gives 220 x 220 x 250 mm and 0.4 mm), with the field names
      `bed` and `nozzle`, the source and the date.
    - The welcome checklist: 4 items, "log in to Kiro" by the Chat_Bridge's phase as the design's table gives it, and
      finished once all four are ticked at the same time.
    - `reopen_pack(last_pack, packs)` for Requirement 1.11.
    - _Requirements: 1.11, 12.3, 13.1, 13.2, 13.3, 13.4, 13.5, 13.6, 13.7, 13.8, 13.9, 13.11, 13.12, 17.4_

  - [x]* 7.6 Write the property test for custom printers in `tests/test_studio_printers.py`
    - **Property 29: A custom printer is saved only within the ranges**
    - **Validates: Requirements 13.7, 13.9**

  - [x]* 7.7 Write the property test for list printers in `tests/test_studio_printers.py`
    - **Property 30: A chosen list printer is saved with its fields**
    - **Validates: Requirements 13.6**

  - [x]* 7.8 Write the property test for reopening the last Pack in `tests/test_studio_overview.py`
    - **Property 7: The reopen route follows the saved pack**
    - **Validates: Requirements 1.11**

- [x] 8. Chat wire format and the Kiro CLI finder
  - [x] 8.1 Implement `my_apps/MoldAndMagic/studio_jsonrpc.py`
    - Encoding, as [JSON-RPC framing] gives it: `ensure_ascii=True`, `allow_nan=False`, compact separators, a
      trailing `\n`, and `"jsonrpc": "2.0"`.
    - Decoding: a trailing `\r` removed, empty lines skipped, strict UTF-8, and strict JSON (no NaN or Infinity, no
      repeated key). The top level must be an object whose `jsonrpc` is `"2.0"`.
    - Classification into response, request, notification and unreadable, with reason codes, and the lenient
      fallback that still finds a `method` and an `id` in an unreadable line.
    - Request ids, and the pending table (method, deadline, callback), which is registered under a lock.
    - _Requirements: 25.3, 25.13, 25.14, 27.6_

  - [x] 8.2 Write the property test for the wire format in `tests/test_studio_chat_wire.py`
    - **Property 37: The wire format round-trips every message on one line**
    - **Validates: Requirements 25.3**

  - [x] 8.3 Implement `my_apps/MoldAndMagic/studio_kiro_cli.py`
    - `find_kiro_cli(environ, which, system)`: `<LOCALAPPDATA>\Kiro-Cli\kiro-cli.exe` first, then
      `which("kiro-cli", path=PATH)`, which on Windows must be an `.exe` (a `.cmd` or `.bat` is skipped and logged),
      otherwise NotFound. It checks only that the files exist.
    - The install command for each system, as Requirement 26.2 gives it.
    - _Requirements: 26.1, 26.2, 21.11_

  - [x] 8.4 Write the property test for the Kiro CLI finder in `tests/test_studio_chat_start.py`
    - **Property 46: The Kiro_CLI finder takes the first location that exists**
    - **Validates: Requirements 26.1, 26.2**

- [x] 9. Permission_Allow_List and the saved-rules finder
  - [x] 9.1 Re-read the ACP pages with Fetch and implement `my_apps/MoldAndMagic/studio_permissions.py`
    - Read Kiro's ACP, ACP client migration and Permissions pages, and the ACP specification's prompt turn and tool
      calls pages, with Fetch. Note any difference from the design's research for the report of task 23.3, and raise
      with the person any difference that changes a rule.
    - `decide(params, paths) -> PermissionDecision`, with an injectable path resolver, following [Permission_Allow_List]:
      - step 1: read `options`, `_meta.kiro.mcpTool`, `_meta.kiro.consent` and `workspaceRoot`;
      - step 2: decide by capability, with the write rule, the command rule (the Check_Command and the
        Blocks_Command), the MCP rule and the web rule;
      - step 3: choose the answer: the `allow_once` option, otherwise the `reject_once` option, otherwise
        `cancelled`, never an "always" option and never `_meta`.
    - The plain words for each decision, with paths shown relative to the repository and resources cut at 500
      characters; every refusal ends with "You can do it in Kiro's own window." The reason codes are recorded.
    - `decide` never reads the title, a description, `rawInput`, content or `annotations`.
    - _Requirements: 23.4, 27.3, 27.4, 27.5, 27.6, 27.7, 27.8, 27.10, 27.11_

  - [x] 9.2 Write the property test for the write rule in `tests/test_studio_chat_permissions.py`
    - **Property 40: A write is allowed only inside packs/ or catalogue/, never on the check's files or the History**
    - **Validates: Requirements 27.3, 31.6**

  - [x] 9.3 Write the property test for the command rule in `tests/test_studio_chat_permissions.py`
    - **Property 41: Only the exact check and blocks commands are allowed**
    - **Validates: Requirements 27.3, 31.6, 31.13**

  - [x] 9.4 Write the property test for the MCP rule in `tests/test_studio_chat_permissions.py`
    - **Property 42: MCP tools are allowed only for fetch and Context7**
    - **Validates: Requirements 27.3, 31.6**

  - [x] 9.5 Write the property test for deciding by structured fields in `tests/test_studio_chat_permissions.py`
    - **Property 43: The decision depends only on the structured fields**
    - **Validates: Requirements 27.5, 31.6**

  - [x] 9.6 Write the property test for one-time answers in `tests/test_studio_chat_permissions.py`
    - **Property 44: Every permission answer is one-time and well-formed**
    - **Validates: Requirements 27.4, 27.6, 27.8, 27.10, 31.7**

  - [x] 9.7 Write the property test for the web rule in `tests/test_studio_chat_permissions.py`
    - **Property 58: The built-in web tools are allowed only as reads, and nothing else widens a write**
    - **Validates: Requirements 27.3, 31.13**

  - [x] 9.8 Implement `my_apps/MoldAndMagic/studio_saved_rules.py`
    - `find_saved_rules(answer, repo, read_text) -> SavedRules(found, sources, unknown)`, over the three sources of
      [Saved_Permission_Rule finder]: `presetStores`, `.kiro/settings/mcp.json`, and at most 50 files directly in
      `.kiro/agents/`.
    - The allow-or-other rule decides what counts. Reads are limited to 1 MB, and only inside the repository. The
      result holds codes only, never a rule's content.
    - _Requirements: 27.9, 27.13, 27.14, 27.15, 2.8_

  - [x]* 9.9 Write unit tests for the saved-rules finder in `tests/test_studio_chat_saved_rules.py`
    - One example per source and per "cannot tell" case, including a copy of the repository's own
      `.kiro/settings/mcp.json`, and a `deny`-only profile, which counts as no rule.
    - _Requirements: 27.9, 27.14_

- [x] 10. Checkpoint: the pure logic
  - Run Mold & Magic's tests from the repository root in the background, read the log and fix any failure at its cause.
    Shared Hypothesis generators may move into `tests/conftest.py` here.
  - Ensure all tests pass, ask the user if questions arise.

- [x] 11. Child processes, the build worker and the watcher
  - [x] 11.1 Implement `my_apps/MoldAndMagic/studio_runner.py`
    - Look up the standard library's `subprocess`, `os` and `signal` with Context7 first.
    - Child processes start from argument lists, never through a shell. On Windows they get `CREATE_NO_WINDOW`, plus
      the detached flags where the design asks for them; on POSIX, `start_new_session=True`. Standard input is null,
      and output goes to a log file that ends with the exit code.
    - Timeouts kill the process, or its group on POSIX.
    - `run_check(pack)`: `sys.executable -m shapein3d.parts check <pack>`, at most one per Pack, stopped after 900 s,
      with its log `.venv/_logs/studio-check-<pack>.log` replaced at each run, and a monitor that records its end.
    - _Requirements: 4.10, 7.6, 7.7, 21.11, 23.4_

  - [x] 11.2 Implement `my_apps/MoldAndMagic/studio_build_worker.py`
    - `--design <history copy>`: runs `build_design`, then `measure_mesh` on each built part, and prints one
      `studio-build-1` document as [Worker output] gives it: vertices rounded to 0.0001 mm, triangles, the size, the
      volume or its problem, the components, the parts not built with their problem texts (by their `parts[i]` path),
      the other problems and the triangle total.
    - The volume rule: unit mm, `volume_is_meaningful` true, and `absolute_volume` not None, divided by 1000.
    - `--engine-check`: builds a 10 x 10 x 5 mm box with a 4 mm hole through it with `build_design(mapping)` and
      prints `studio-engine-1`. The same function runs in-process for `main.py --check-engine`.
    - The worker imports only `load_design`, `build_design`, `DesignError` and `measure_mesh`.
    - _Requirements: 4.5, 4.8, 5.4, 5.5, 5.6, 13.2, 19.4, 21.1, 21.2_

  - [x] 11.3 Implement `my_apps/MoldAndMagic/studio_builds.py`
    - `BuildManager`:
      - a queue keyed by SHA-256, with the open pack first, and one worker at a time through the runner, with a
        900 s timeout;
      - a failure on a timeout, a non-zero exit, a signal or output that is not one valid document;
      - a cache of at most 8 results or 256 MB, least recently used first out;
      - "too large" above 1,000,000 triangles;
      - the mesh payload with the colours of Requirement 4.2, repeated after the eighth part;
      - the size `L x W x H mm` to 0.1 mm, with each part's size when there is more than one part;
      - the volume texts and the total, and the parts not built;
      - the worker's standard error written to the Studio_Log.
    - _Requirements: 4.5, 4.6, 4.8, 4.10, 5.4, 5.5, 5.6_

  - [x] 11.4 Write the property test for size and volume in `tests/test_studio_object.py`
    - **Property 14: Size and volume are formatted from the meshes**
    - **Validates: Requirements 5.4, 5.5**
    - Generate bounds and measurements for the formatting functions, and add one example with a real `build_design`
      result.

  - [x] 11.5 Write the property test for the mesh payload in `tests/test_studio_object.py`
    - **Property 15: The mesh payload matches the built meshes**
    - **Validates: Requirements 4.5, 4.8**

  - [x]* 11.6 Write the property test for the build cache in `tests/test_studio_builds.py`
    - **Property 16: A built design is cached by its hash**
    - **Validates: Requirements 4.6**

  - [x] 11.7 Implement `my_apps/MoldAndMagic/studio_watcher.py`
    - The look loop, every 0.5 s over every pack, with an injectable clock:
      - a change is seen from `os.stat` (`st_mtime_ns`, size, file id);
      - `design.json` is read, hashed with SHA-256 and loaded with `load_design`, then read again, and the look is
        repeated when its bytes changed in between;
      - the last good snapshot is kept when a file cannot be read for a moment.
    - The facts kept:
      - the `DesignFacts`;
      - the card title from the `object` of `answers.json`, and the approvals;
      - the line "Failed checks in a row: <n>" under `## Check count` in `notes.md`, the format that the
        `auto-check-design` hook writes;
      - the Report, through `parse_report`, with the 10 s wait while it is missing;
      - the count of Versions recorded since the last Report, for "maybe for an earlier version".
    - What it does with them: calls the HistoryKeeper, queues builds, swaps immutable `PackSnapshot`s under a lock,
      and raises the revision on every change, including changes that come only with time.
    - Events: the first look sets a baseline and raises none. After it, a new Pack or a new Current_Report adds an
      event; the last 50 are kept. Folders whose names are not Pack names are listed as skipped.
    - _Requirements: 3.5, 3.7, 7.1, 7.2, 7.4, 7.5, 7.8, 8.1, 8.4, 9.3, 15.4_

  - [x]* 11.8 Write unit tests for the watcher in `tests/test_studio_watcher.py`
    - Cover the 10 s wait for a missing Report, a file that cannot be read for a moment, no events at the baseline,
      the revision changing with time alone, and "maybe for an earlier version".
    - _Requirements: 7.4, 7.8, 9.3_

- [x] 12. The server and its routes
  - [x] 12.1 Implement `my_apps/MoldAndMagic/studio_server.py` and `my_apps/MoldAndMagic/studio.html`
    - Look up `http.server`, `socketserver`, `socket`, `secrets` and `hmac` with Context7 first.
    - `StudioServer(ThreadingHTTPServer)`: bound to 127.0.0.1, HTTP/1.0, a 30 s socket timeout and
      `allow_reuse_address = False`, with `SO_EXCLUSIVEADDRUSE` on Windows and `SO_REUSEADDR` on POSIX.
    - The port choice from 8731 to 8741: the identity probe on a port that is taken, exit code 3 when this
      repository's Mold & Magic already answers, and exit code 4 when no port is free.
    - The checks of [Request gate], in its order.
    - The response headers: the CSP with a new nonce for each page, `X-Frame-Options`, `nosniff`, `Referrer-Policy`,
      `Cross-Origin-Resource-Policy`, `no-store` for `/api/`, and no CORS header.
    - The list of static files, made at start, and the JSON error shape.
    - `log_message`, `log_error` and `handle_error` write to the Studio_Log, and an unexpected error gives a plain
      500.
    - `studio.html`: a template with `<meta>` elements for the token, the instance and the system; the import map,
      with the nonce, mapping `three` and `three/addons/` to `https://cdn.jsdelivr.net/npm/three@0.160.0/`; and
      `<script type="module" src="/assets/studio.js">`. It has no `style` attributes.
    - _Requirements: 1.3, 1.4, 2.1, 2.2, 2.3, 2.5, 2.6, 2.7, 2.10, 4.1, 16.1, 16.2_

  - [x] 12.2 Implement the read routes in `my_apps/MoldAndMagic/studio_app.py`
    - `StudioApp` builds the parts. After the bind and the Studio_State write, it starts the watcher and the engine
      check in a worker.
    - `GET /api/identity`.
    - `GET /api/overview`, with its query (`view`, `pack`, `old`, `started`, `since`). It answers `nextStep`, the
      packs, the skipped folders, the events, the welcome checklist, the settings (with `lastPack` through
      `reopen_pack`), the revision, the platform and `startCommand`.
    - `GET /api/packs/<pack>` and `GET /api/packs/<pack>/versions/<n>`, each of which queues its build.
    - `GET /api/packs/<pack>/meshes/<sha256>`: 200, 202, 404 or 409.
    - `GET /api/printers`.
    - The payloads follow [API payloads].
    - _Requirements: 3.1, 3.2, 3.3, 3.5, 3.6, 3.7, 3.8, 3.9, 4.5, 4.6, 4.7, 4.8, 5.1, 5.2, 5.3, 5.4, 5.5, 5.6, 5.7, 5.8, 5.9, 6.1, 6.7, 7.2, 7.3, 7.5, 8.7, 8.8, 9.2, 9.3, 12.2, 12.3, 12.7, 13.1, 13.2, 13.3, 14.1, 14.2, 15.4_

  - [x] 12.3 Implement the change and download routes in `my_apps/MoldAndMagic/studio_app.py`
    - `GET /api/packs/<pack>/part.stl`: the Print_Gate is decided again from disk, the file goes out as `<pack>.stl`,
      and `part_NOT_OK.stl` is never served.
    - `POST /api/packs/<pack>/check`: 202, `already_checking` or `no_design`.
    - `POST /api/packs/<pack>/approve`: the Print_Gate from disk, the request's `sha256` checked against the current
      and newest Version, then `studio_approve`, with the codes `not_ready` and `design_changed`.
    - `POST /api/packs/<pack>/open-in-slicer`: the Print_Gate, the finder run again, then the start; `slicer_failed`
      offers Download STL.
    - `POST /api/settings`, `POST /api/printer` and `POST /api/stop`. The shutdown stops the watcher and kills a
      running build worker; task 16.1 adds the chat step before them.
    - _Requirements: 1.7, 7.6, 7.7, 9.4, 9.5, 10.1, 10.2, 10.4, 10.5, 10.7, 10.8, 12.4, 12.5, 12.6, 13.6, 13.7, 13.8_

  - [x] 12.4 Write the property test for served paths in `tests/test_studio_security.py`
    - **Property 2: Only allow-listed paths are served**
    - **Validates: Requirements 2.5, 2.6, 9.5**

  - [x] 12.5 Write the property test for response headers in `tests/test_studio_security.py`
    - **Property 4: Every response carries the safe headers and no CORS header**
    - **Validates: Requirements 2.3**

  - [x] 12.6 Write the property test for the cards in `tests/test_studio_overview.py`
    - **Property 6: Cards are one per pack, in descending OB number, with the right title**
    - **Validates: Requirements 3.1, 3.2, 3.7**

  - [x]* 12.7 Write the property test for the port choice in `tests/test_studio_ports.py`
    - **Property 8: The chosen port is the lowest free one**
    - **Validates: Requirements 1.4**

  - [x] 12.8 Write the property test for the Print_Gate in `tests/test_studio_nextstep.py`
    - **Property 21: The Print_Gate holds only when everything is ready and current**
    - **Validates: Requirements 7.3, 9.1, 9.2, 9.3, 9.4**
    - Include the approve, open-in-slicer and download handlers, which decide the gate again from disk.

  - [x] 12.9 Write the property test for downloads in `tests/test_studio_slicers.py`
    - **Property 28: Download serves only the current passing STL**
    - **Validates: Requirements 12.6, 9.5**

  - [x] 12.10 Write the property test for plain error answers in `tests/test_studio_errors.py`
    - **Property 34: No person-facing message leaks internals**
    - **Validates: Requirements 16.1, 16.2**

  - [x] 12.11 Write the property test for Mold & Magic's SDK imports in `tests/test_studio_imports.py`
    - **Property 35: Mold & Magic imports only the allowed SDK names**
    - **Validates: Requirements 21.1, 22.13**
    - Parse `main.py` and every `my_apps/MoldAndMagic/studio_*.py` with `ast`, so that files added later are checked too.

  - [x] 12.12 Write the overview examples of Requirement 22.3 in `tests/test_studio_overview.py`
    - Temporary Packs in every card state, including Approved, with their Report dates; a folder whose name is not a
      Pack name, which gives the skipped message; and an empty `packs/`, which gives "No objects yet: click Make
      something new".
    - _Requirements: 22.3, 3.1, 3.3, 3.6, 3.7_

  - [x] 12.13 Write the object examples of Requirement 22.4 in `tests/test_studio_object.py`
    - A tiny passing design and a tiny failing one in temporary Packs. Check the state, the findings, the 9 checks
      with "Not needed here", the size, the volume and the meshes through the real worker.
    - Run Check it now through its route once, with the real Check_Command. Run the real Check_Command at most once
      per design in a session, to stay within 120 s.
    - _Requirements: 22.4, 7.6_

  - [x] 12.14 Write the Approve examples of Requirement 22.5 in `tests/test_studio_approve.py`
    - Through the route: exactly one record added to each file, with the earlier text kept byte for byte; a second
      Approve adds nothing; and nothing changes when the Print_Gate does not hold or `answers.json` is broken or
      missing.
    - _Requirements: 22.5, 10.5, 10.7_

  - [x] 12.15 Write the slicer examples of Requirement 22.7 in `tests/test_studio_slicers.py`
    - An empty temporary root finds nothing, and the view then offers Download STL and the free slicer's link.
    - A stand-in file is found, and the start (a stand-in) receives an argument list that holds only the program, or
      the opener, and the absolute path of `part.stl`.
    - A start that fails gives a plain message and offers Download STL.
    - _Requirements: 22.7, 12.4, 12.5, 12.7_

  - [x] 12.16 Write the broken-pack examples of Requirement 22.8 in `tests/test_studio_errors.py`
    - No `design.json`, invalid JSON, a design with problems, an unreadable Report and a missing `answers.json` each
      give a Plain_Message. The server keeps answering, and no answer contains "Traceback".
    - _Requirements: 22.8, 16.2_

- [x] 13. Checkpoint: the server
  - Run Mold & Magic's tests in the background, read the log, and check that the suite stays within 120 s.
  - Ensure all tests pass, ask the user if questions arise.

- [x] 14. Chat_Bridge: process, start and lifecycle
  - [x] 14.1 Write the Chat_Stand_In and its scenarios
    - `my_apps/MoldAndMagic/tests/chat_stand_in.py`, standard library only:
      - it reads the scenario named by `STUDIO_STAND_IN_SCENARIO`;
      - it writes its argv, its working folder and every message it receives to `STUDIO_STAND_IN_TRANSCRIPT`;
      - it carries out the steps of [The Chat_Stand_In] (`reply`, `error`, `send` with `$session`, `wait`, `await`,
        `raw`, `spawn_child`, `exit`, `ignore_eof`);
      - it opens no socket.
    - `my_apps/MoldAndMagic/tests/chat_scenarios/*.json`: one file for each row of the scenario table, using the shapes
      observed in `.venv\_logs\acp_signed_out.log` and `acp_two_turns_summary.log`, with ids and times replaced.
    - _Requirements: 31.1, 31.15_

  - [x] 14.2 Write the test of the observed shapes in `tests/test_studio_chat_shapes.py`
    - Read every scenario file and check the shapes:
      - the authentication-required error, with code -32000 and its message;
      - `agent_message_chunk` updates with `content.type` `text` and `content.text`;
      - `turn_completion` with `promptTurnSummaries` entries of unit `credit`, sent before the prompt's response;
      - `presetStores` entries with `scope`, `file` and `read`.
    - _Requirements: 31.15_

  - [x] 14.3 Implement the process handling of `my_apps/MoldAndMagic/studio_chat.py`
    - Look up `subprocess`, `threading`, `queue`, `ctypes` (job objects) and `os.killpg` with Context7 first.
    - `ChatBridge` with an injectable process start. By default it starts the found Kiro_CLI with
      `["acp", "--agent-engine", "v3"]`, the repository root as working folder, no shell, pipes for all three
      streams, `CREATE_NO_WINDOW` on Windows and `start_new_session=True` on POSIX. It never passes
      `--trust-all-tools` or `--trust-tools`.
    - On Windows the process goes into a job object with "kill on job close" right after the start; on POSIX it gets
      its own process group.
    - The threads:
      - the reader, with the 8 MiB line limit and `line_too_long`;
      - the standard error drain, which logs only each line's level tag and length;
      - the one writer, with a queue, where a broken pipe marks the process as lost;
      - the supervisor, every 0.25 s, with deadlines that the tests can shorten.
    - Closing: steps 1 to 6 of [Closing chat], with the 3 s variant after a Windows console close event.
    - An optional wire observer, which is off unless set.
    - In `tests/conftest.py`: an in-memory fake process (two queues that stand for the pipes), and a guard that fails
      any test whose Chat_Bridge would start a program other than the Chat_Stand_In or the fake.
    - _Requirements: 21.11, 25.1, 25.2, 25.3, 27.8, 30.1, 30.2, 30.7, 31.1_

  - [x] 14.4 Implement the lifecycle in `my_apps/MoldAndMagic/studio_chat.py`
    - The states of [Lifecycle], with each Failed reason and each Chat_Panel line from its table.
    - The start:
      - `initialize` and `session/new` with exactly the params of [Messages the Chat_Bridge sends and handles];
      - Signed_Out on code -32000 with a message that starts with "Authentication required";
      - the saved-rules finder on the `session/new` answer, before the Autopilot change, which adds at most one line
        right after "New chat: …";
      - Autopilot set to `off` with `session/set_config_option`, confirmed from the answer or a later
        `config_option_update`;
      - one 120 s deadline for the whole start.
    - Resecuring when Autopilot shows `on`, with a running Turn cancelled.
    - Unknown requests get -32601 at once; unknown notifications and update kinds are ignored and counted; nothing
      else is sent.
    - The Conversation: its id, its messages, an event log of at most 5,000 events or 4 MB, `next_seq`, and a
      condition variable.
    - `ChatState`: `phase`, `reason`, `available`, `line`, `spinner`, `offer`, `fix` (the install or login command)
      and `buttons` from `button_modes(state)`.
    - New chat and Start chat again.
    - _Requirements: 25.4, 25.6, 25.13, 25.14, 25.15, 25.16, 26.3, 26.4, 26.5, 26.6, 26.7, 27.1, 27.2, 27.9, 27.13, 27.14, 28.4, 30.4, 30.6, 30.8_

  - [x] 14.5 Write the property test for Chat_Available in `tests/test_studio_chat_start.py`
    - **Property 48: Chat_Available holds exactly when every start condition holds**
    - **Validates: Requirements 27.1, 27.2, 27.13, 31.8**

  - [x] 14.6 Write the property test for the saved-rules line in `tests/test_studio_chat_saved_rules.py`
    - **Property 59: The saved-rules line shows exactly when a readable source holds a rule**
    - **Validates: Requirements 27.9, 27.13, 27.14, 27.15, 31.14**
    - Drive the bridge with the fake process, on a temporary repository for each example.

  - [x] 14.7 Write the start examples of Requirements 31.4, 31.5 and 31.8 in `tests/test_studio_chat_start.py`
    - `signed_out` gives Signed_Out, the `kiro-cli login` line and copy buttons.
    - With no Kiro_CLI (two empty temporary folders as LOCALAPPDATA and PATH), the panel's data gives the install
      command for this system and copy buttons.
    - `stream` has Autopilot set `off` before Chat_Available; `autopilot_stuck` leaves chat not available;
      `never_starts` reaches the shortened start deadline.
    - The stand-in's argv never holds `--trust-all-tools` or `--trust-tools`.
    - _Requirements: 31.4, 31.5, 31.8, 26.4_

  - [x] 14.8 Write the close examples of Requirement 31.9 in `tests/test_studio_chat_close.py`
    - With `stream`, stopping closes the stand-in's standard input and the stand-in ends.
    - `ignore_eof` is stopped after the shortened wait, and its grandchild is gone too.
    - _Requirements: 31.9, 30.1, 30.2_

  - [x] 14.9 Write the saved-rules examples of Requirement 31.14 in `tests/test_studio_chat_saved_rules.py`
    - `presets` shows the line once and Mold & Magic is Chat_Available. `presets_empty`, `presets_missing` and
      `presets_unread` add no line, and the unread store is logged.
    - `stream` shows the line on a temporary repository whose `.kiro/settings/mcp.json` has an `autoApprove` entry,
      and on one whose `.kiro/agents/` holds a profile with an allow rule.
    - _Requirements: 31.14, 27.9, 27.14_

- [x] 15. Chat_Bridge: Turns, permissions and the buttons
  - [x] 15.1 Implement Turns, permission answers and the reply stream in `my_apps/MoldAndMagic/studio_chat.py`
    - Sending: refused unless the state is Ready and no Turn runs. The Turn, the person's message and an empty reply
      are created before the `session/prompt` is queued.
    - Chunks are appended in arrival order, with the blank line where the `messageId` changes.
    - A Turn ends exactly once, on its response, its error or the loss of the process, in one of the five final
      states with its line. A `session/prompt` that answers the authentication-required error gives Signed_Out.
    - The Credits_Line, as [Messages the Chat_Bridge sends and handles] gives it.
    - Stop: every pending Permission_Request is answered `cancelled`, `session/cancel` is sent once, and every request
      that arrives while Cancelling is answered `cancelled`. After the 30 s deadline the process is stopped and the
      state becomes Failed (`cancel_timeout`).
    - Each Permission_Request is decided by `decide` as it arrives and answered exactly once, with an action line,
      also outside a Turn.
    - The events (`state`, `message`, `chunk`, `action`, `done`, `conversation`) and `poll(conversation, after)`: it
      answers at once when events exist, and otherwise within 20 s, with 100 ms more to gather chunks. A missing,
      foreign or too old cursor gets a snapshot.
    - _Requirements: 25.5, 25.7, 25.8, 25.9, 25.10, 25.11, 25.12, 25.16, 26.3, 27.4, 27.6, 27.7, 27.10, 27.11, 28.6, 28.7, 29.1, 29.2, 29.3, 29.4, 29.5, 29.6, 30.5, 30.7_

  - [x] 15.2 Implement the message texts in `my_apps/MoldAndMagic/studio_chat.py`
    - `message_text(kind, pack, text)` gives `/design-interview`, `/design-interview repair: `,
      `In packs/<pack>: <text>` or the typed text.
    - `copy_text(kind, pack, text)` gives the copy texts of Requirement 11. The page uses the same templates.
    - A text that is empty once surrounding spaces are removed is refused with the design's wording, and so is a
      text longer than 2,000 characters, with its length.
    - _Requirements: 11.1, 11.2, 11.3, 11.4, 11.5, 28.1, 28.2, 28.3, 28.5_

  - [x] 15.3 Write the property test for answering every request in `tests/test_studio_chat_wire.py`
    - **Property 38: Every request from the Chat_Process gets exactly one answer**
    - **Validates: Requirements 25.13, 27.6**

  - [x] 15.4 Write the property test for the methods sent in `tests/test_studio_chat_close.py`
    - **Property 39: The Chat_Bridge sends only the five methods**
    - **Validates: Requirements 25.15, 26.7, 30.4**

  - [x] 15.5 Write the property test for Signed_Out in `tests/test_studio_chat_start.py`
    - **Property 47: Signed_Out follows the authentication-required error**
    - **Validates: Requirements 26.3**

  - [x] 15.6 Write the property test for one Chat_Process per Conversation in `tests/test_studio_chat_turns.py`
    - **Property 49: One Conversation has one Chat_Process**
    - **Validates: Requirements 25.1, 25.5, 25.6, 30.6**

  - [x] 15.7 Write the property test for how a Turn ends in `tests/test_studio_chat_turns.py`
    - **Property 50: Every Turn ends exactly once, on its prompt response**
    - **Validates: Requirements 25.8, 25.9, 25.10, 25.12, 28.6**

  - [x] 15.8 Write the property test for the reply text in `tests/test_studio_chat_turns.py`
    - **Property 51: A reply is its chunks in arrival order**
    - **Validates: Requirements 25.7, 25.14**

  - [x] 15.9 Write the property test for Stop in `tests/test_studio_chat_stop.py`
    - **Property 52: Stop cancels every pending permission and the Turn**
    - **Validates: Requirements 29.3, 31.3**

  - [x] 15.10 Write the property test for the Credits_Line in `tests/test_studio_chat_turns.py`
    - **Property 55: The Credits_Line is the sum of the Turn's credit summaries**
    - **Validates: Requirements 29.5, 29.6, 31.12**

  - [x] 15.11 Write the property test for the button modes in `tests/test_studio_buttons.py`
    - **Property 53: The buttons copy exactly when chat is not available**
    - **Validates: Requirements 11.1, 11.4, 11.5, 28.4, 28.6**

  - [x] 15.12 Write the property test for the sent text in `tests/test_studio_buttons.py`
    - **Property 54: The sent text is exactly the button's template**
    - **Validates: Requirements 28.1, 28.2, 28.3, 28.5**

  - [x]* 15.13 Write the property test for the clipboard text in `tests/test_studio_buttons.py`
    - **Property 26: The clipboard text is exactly the template**
    - **Validates: Requirements 11.1**

  - [x]* 15.14 Write the property test for the reload resume in `tests/test_studio_chat_resume.py`
    - **Property 56: A reloaded page rebuilds the same transcript**
    - **Validates: Requirements 30.5**

  - [x] 15.15 Write the property test for keeping chat text off the disk in `tests/test_studio_chat_privacy.py`
    - **Property 57: No chat text reaches the disk**
    - **Validates: Requirements 30.7, 21.5**

  - [x]* 15.16 Write the property test for plain chat lines in `tests/test_studio_chat_lines.py`
    - **Property 45: Every chat line is a Plain_Message**
    - **Validates: Requirements 16.1, 27.7, 27.11**

  - [x] 15.17 Write the Turn examples of Requirements 31.2, 31.4 and 31.12 in `tests/test_studio_chat_turns.py`
    - `stream`: the chunks in order, the Turn ends on `end_turn`, and the Credits_Line comes from `turn_completion`.
    - `two_messages`: one Chat_Process and one `session/new` in the stand-in's transcript.
    - `no_credits` gives "credits not reported", and `signed_out_on_prompt` gives Signed_Out.
    - `exit_mid_turn` ends the Turn as lost and the state as Failed (`exited`), with no message resent.
    - `noise`: unreadable lines are skipped, an unknown request gets -32601, and updates of `_kiro/` methods and of
      other sessions are ignored.
    - _Requirements: 31.2, 31.4, 31.12, 25.13, 25.14, 25.16_

  - [x] 15.18 Write the Stop examples of Requirements 31.3 and 31.8 in `tests/test_studio_chat_stop.py`
    - `stop_pending`, with an injected decision that waits: the pending request is answered `cancelled`, one
      `session/cancel` is sent, the later request is answered `cancelled`, and the Turn ends "Stopped".
    - `cancel_ignored` is stopped after the shortened wait, with Failed (`cancel_timeout`).
    - `autopilot_on`: the Turn is cancelled, Autopilot is set `off` again, and the state returns to Ready.
    - _Requirements: 31.3, 31.8, 27.2, 29.4_

  - [x] 15.19 Write the permission examples of Requirements 31.6, 31.7 and 31.13 in `tests/test_studio_chat_permissions.py`
    - With `permissions` and `blocks_and_web`, every refusal and every allowance is checked in the stand-in's
      transcript, with its action line.
    - No answer chooses an "always" option or carries `_meta`.
    - _Requirements: 31.6, 31.7, 31.13_

- [x] 16. Chat routes, wiring and the Live_Check harness
  - [x] 16.1 Wire the Chat_Bridge into `my_apps/MoldAndMagic/studio_app.py` and `my_apps/MoldAndMagic/studio_server.py`
    - The bridge starts after the bind and the Studio_State write, and never in a server that exits with code 3 or 4.
    - `POST /api/chat/poll`, `/api/chat/send`, `/api/chat/stop` and `/api/chat/new` go through the whole request gate,
      POST only, with the design's refusal codes and messages.
    - `/api/stop` and every other way the server ends close chat first (chat routes stop answering), then stop the
      watcher and the worker.
    - Row 2 of the next step line and the welcome checklist's "log in to Kiro" follow the bridge's phase.
    - _Requirements: 2.11, 13.12, 14.1, 25.1, 27.12, 30.1, 30.3, 30.8_

  - [x] 16.2 Write the property test for change and chat requests in `tests/test_studio_security.py`
    - **Property 3: A change or chat request needs POST, Mold & Magic's Origin and the token**
    - **Validates: Requirements 2.1, 2.2, 2.11, 27.12, 31.10**

  - [x] 16.3 Write the property test for what Mold & Magic writes in `tests/test_studio_boundary.py`
    - **Property 36: Mold & Magic writes only inside its allow-list**
    - **Validates: Requirements 21.5, 21.6, 21.7, 22.12**
    - Use the write recorder of `conftest.py` over the route and chat scenarios, and the `matcher` of every hook.

  - [x] 16.4 Write the security examples of Requirements 22.9 and 31.10 in `tests/test_studio_security.py`
    - A wrong Host; a wrong or missing Origin; a wrong or missing token; path traversal and unknown files; each chat
      route refused, as each change route is; and a server that listens on 127.0.0.1 only.
    - _Requirements: 22.9, 31.10, 2.1, 2.2, 2.11_

  - [x] 16.5 Write the restart example of Requirement 31.11 in `tests/test_studio_chat_close.py`
    - Two server starts on one temporary repository with the stand-in: the second starts a fresh Conversation with
      `session/new`, and the Packs' History is kept.
    - _Requirements: 31.11, 30.4, 30.8_

  - [x] 16.6 Implement the Live_Check harness `my_apps/MoldAndMagic/tests/live_check.py`
    - It runs the real server in-process on a free port, with the real `find_kiro_cli` and the real start, and prints
      the address.
    - It sets the wire observer, which writes `.venv\_logs\studio_live_check.log`: for each message in either
      direction, the time, method or kind, id, `_meta.kiro.consent`, `_meta.kiro.mcpTool`, option kinds, the answer
      chosen, `stopReason`, `promptTurnSummaries`, the Autopilot values, the `presetStores` scopes and counts, and
      each text's length, never the text itself.
    - A `--stand-in <scenario>` mode, for the browser check of task 22.4, uses the Chat_Stand_In on a temporary copy
      of the repository instead.
    - pytest does not collect it.
    - _Requirements: 23.8, 23.9, 23.10, 30.7_

  - [x] 16.7 Write the observer test in `tests/test_studio_live_check_observer.py`
    - On Chat_Stand_In traffic carrying a unique marker text, the observer's log holds the structured fields and
      never the marker.
    - _Requirements: 23.10, 30.7_

- [x] 17. Checkpoint: the chat
  - Run Mold & Magic's tests in the background, read the log, and check that the suite stays within 120 s and that no
    test started a program other than the Chat_Stand_In. Shared generators may move into `tests/conftest.py` here.
  - Ensure all tests pass, ask the user if questions arise.

- [x] 18. The launcher
  - [x] 18.1 Implement `my_apps/MoldAndMagic/main.py`
    - It parses on Python 3.6 or later and checks the version against a module constant.
    - It looks for `shapein3d.parts` with `importlib.util.find_spec`. When it is missing, it restarts with the `.venv`
      Python (`os.execv` on POSIX; on Windows `subprocess.call`, with Ctrl+C ignored in the parent and the child's
      exit code passed on). Without that Python, it prints the setup message and exits with 1, or with 0 in `--hook`.
    - Then it calls `studio_launcher.main`.
    - _Requirements: 1.8, 1.9, 18.7_

  - [x] 18.2 Implement `my_apps/MoldAndMagic/studio_launcher.py`
    - Look up `webbrowser`, `signal` and `ctypes` (`SetConsoleCtrlHandler`) with Context7 first.
    - The modes of [Launcher]. An unknown option gives one plain line.
    - Finding a running Mold & Magic: the port in the Studio_State first, then 8731 to 8741; a bind test before each
      identity GET, which has a 1.5 s timeout on 127.0.0.1.
    - The foreground mode:
      - two console lines;
      - Ctrl+C caught;
      - on Windows, the console handler for close, logoff and shutdown, with the 3 s wait for chat;
      - on POSIX, SIGHUP and SIGTERM;
      - "Mold & Magic has stopped." only after chat has closed.
    - The detached start:
      - `pythonw` next to `sys.executable`, with `DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP | CREATE_NO_WINDOW`,
        first with `CREATE_BREAKAWAY_FROM_JOB` and again without it if that is refused;
      - `start_new_session` on POSIX;
      - null stdio and `close_fds`;
      - then a wait of at most 8 s for the launch ID and the identity.
    - The browser opens per Requirements 1.1, 1.2 and 18.4, but not in `--hook` when Mold & Magic already runs, nor
      with `--no-browser`.
    - `--hook` reads no input, ignores extra arguments, prints one line and always exits with 0 within 9.5 s.
    - `--stop` sends `POST /api/stop` with the Origin and the token, waits at most 15 s, and prints its line.
    - `sys.excepthook` and `threading.excepthook` write the details to the Studio_Log and print one plain line.
    - _Requirements: 1.1, 1.2, 1.5, 1.6, 1.7, 1.10, 16.1, 18.2, 18.4, 18.5, 18.6, 18.7, 18.8, 30.1, 30.3_

  - [x] 18.3 Write the launcher integration tests in `tests/test_studio_launcher.py`
    - The tests run on a temporary copy of the repository layout (`my_apps/MoldAndMagic` and `packs/`), with `--port` on a
      free range. Every child gets LOCALAPPDATA and PATH pointing to empty folders, so the real Kiro_CLI is never
      found, and BROWSER pointing to a stand-in that records what it opens.
    - The identity answer.
    - `--background` returns within 10 s, and a second `--background` reuses the running server with exit 0 and no
      second server.
    - `--hook` prints one line, exits with 0, and opens nothing when Mold & Magic already runs.
    - `--stop` with a running Mold & Magic and without one.
    - The `.venv` restart decision and the setup message.
    - An unknown option's line, and no "Traceback" in any output.
    - _Requirements: 1.1, 1.2, 1.5, 1.6, 1.7, 1.8, 1.9, 1.10, 18.4, 18.5, 18.6, 18.7, 18.8_

- [x] 19. The page
  - [x] 19.1 Write `my_apps/MoldAndMagic/Assets/studio.css` and `Assets/favicon.svg`
    - One system font stack, and the accent colours and the tick, cross and dash colours of [The page].
    - Buttons at least 44 px high, `:focus-visible`, `prefers-color-scheme` with a theme attribute, and
      `prefers-reduced-motion`.
    - No horizontal scrolling from 360 px to 3840 px wide; the columns stack at 720 px; the chat is a 380 px column
      from 1100 px.
    - A fixed Notice slot that covers no button, and the spinner.
    - _Requirements: 15.5, 17.1, 17.2, 17.3, 17.4, 17.5_

  - [x] 19.2 Write `my_apps/MoldAndMagic/Assets/studio-view3d.js`
    - Look up three.js 0.160.0 with Context7 first (`BufferGeometry`, `OrbitControls`, `GridHelper`,
      `MeshStandardMaterial`).
    - The scene of the 3D view bullet in [The page]:
      - `camera.up` set to +Z before the controls are made;
      - the lights, and the 10 mm grid turned onto the bed;
      - indexed geometry with `flatShading`, parts in their colours, and components green and see-through;
      - drag to turn, scroll to zoom, rendering on `change` and on resize;
      - replaced geometries and materials disposed.
    - _Requirements: 4.1, 4.2, 4.3, 4.4, 4.7, 17.3, 23.4_

  - [x] 19.3 Write the core of `my_apps/MoldAndMagic/Assets/studio.js`
    - Hash routing, and the last Pack reopened.
    - The overview poll every second. The pack view is fetched again only when the revision changes.
    - The Objects_List: cards as buttons, dates through `Intl.DateTimeFormat`, the skipped message, the empty state,
      and Try an example, with its message when the example is missing.
    - The Object_View:
      - the status line with spinners, the findings, the size and volume, and the Check_Panel with Details;
      - the Print_Gate message, or Approve, Open in <Slicer>, the slicer choice and Download STL, and "No slicer found
        on this computer" with the link (`rel="noopener noreferrer"`);
      - Check it now and Checking…;
      - the Ask for a change box (2,000 characters);
      - the History list and old Versions;
      - the 3D view through `import()`, with the fallback text when three.js cannot load.
    - The Next_Step_Line, with Cmd+V on a Mac.
    - The Notices.
    - The "Mold & Magic has stopped" banner, a retry every 2 s, and a reload when the server answers with another
      instance.
    - All text goes in through `textContent` and styles through the CSSOM. The pure helpers are exported, and the UI
      starts only when `document` exists.
    - _Requirements: 1.11, 2.9, 3.1, 3.2, 3.3, 3.4, 3.6, 3.7, 3.8, 3.9, 4.7, 4.9, 5.1, 5.4, 5.5, 6.1, 7.2, 7.3, 7.5, 7.6, 8.7, 8.8, 9.2, 9.3, 10.8, 12.2, 12.3, 12.5, 12.6, 12.7, 14.1, 14.2, 15.1, 15.4, 15.5, 16.3, 16.4, 16.5_

  - [x] 19.4 Add the welcome checklist, the printer choice and the theme to `my_apps/MoldAndMagic/Assets/studio.js`
    - The checklist shows when it is neither finished nor skipped, and can be reopened from the header.
    - The 4 items. "Log in to Kiro" follows the chat's phase: a box to tick when no Kiro_CLI is found, a tick by
      itself, or the `kiro-cli login` line with Start chat again.
    - The printer choice: the Printer_List, "My printer is not in the list" with the ranges, and "I don't know".
    - `POST /api/printer` and `POST /api/settings`.
    - The System, Light and Dark switch, remembered in the Studio_State.
    - _Requirements: 13.1, 13.2, 13.3, 13.4, 13.5, 13.6, 13.7, 13.8, 13.11, 13.12, 17.4_

  - [x] 19.5 Add the three buttons and the Copy_Helper to `my_apps/MoldAndMagic/Assets/studio.js`, and draw `Assets/kiro-chat.svg`
    - Each button's mode (send, busy or copy) comes from the chat state, with the line beside it, and the Ask for a
      change button reads Send or Copy to match.
    - A send goes to `POST /api/chat/send`. When the server answers `chat_not_available`, the button switches to Copy
      and says so. While busy, the button says "Kiro is still answering: press Stop to send something else".
    - The Copy_Helper uses `navigator.clipboard.writeText`. When that fails, it shows the text selected in a box, with
      the "Copy this text by hand" line.
    - After a copy: the "Copied" line (Cmd+V on a Mac), the picture with its alt text, and what to type next. The page
      records `started`.
    - `kiro-chat.svg`: an original drawing as [The page] describes it, with no logo, screenshot or copied artwork.
    - _Requirements: 11.1, 11.2, 11.3, 11.4, 11.5, 11.6, 11.7, 11.8, 11.9, 28.1, 28.2, 28.3, 28.4, 28.6, 28.8_

  - [x] 19.6 Write `my_apps/MoldAndMagic/Assets/studio-chat.js`
    - The "Chat with Kiro" button in the header, showing the chat's state in words; open and close; the overlay with
      Close below 1100 px; the focus moved to the box; Esc to close.
    - The long-poll loop on `POST /api/chat/poll` with its cursor, applying events and snapshots.
    - The transcript: Kiro's replies as plain text with `pre-wrap` through `textContent`, action lines with a tick or
      a cross, and Mold & Magic lines in grey; the Credits_Line under each ended reply.
    - While a Turn runs: "Kiro is thinking…" and Stop.
    - The box of 2,000 characters with a counter, and Send.
    - New chat or Start chat again while no Turn runs.
    - The command to run, with its own Copy button.
    - "Kiro replied" announced once, and the state line `aria-live`.
    - It shares the chat's state with `studio.js`, for the buttons and the checklist.
    - _Requirements: 2.9, 17.1, 17.2, 17.3, 17.4, 17.5, 25.7, 25.11, 26.2, 26.3, 26.5, 26.6, 27.7, 27.9, 27.11, 28.5, 28.6, 28.7, 28.9, 29.1, 29.2, 29.3, 29.5, 29.6, 30.5, 30.8_

  - [x] 19.7 Write the static page test in `tests/test_studio_page.py`
    - `Assets/*.js` uses no `innerHTML`, `outerHTML`, `insertAdjacentHTML` or `document.write`.
    - `studio.html` has no `style` attribute.
    - The served page's import map names three.js 0.160.0 and carries the nonce that its CSP allows.
    - Every Assets file name matches the pattern of the static file list.
    - _Requirements: 2.3, 2.5, 2.9, 4.1_

  - [x]* 19.8 Write a Node suite for the page's pure helpers in `my_apps/MoldAndMagic/tests/js/`
    - The clipboard template, the mirror of the next step line, the date format, the plain-text insertion, and
      applying chat events to the transcript. It runs with `node --test` and is skipped when Node.js is missing.
    - _Requirements: 2.9, 11.1, 14.1, 30.5_

- [x] 20. Steering, hook, setup scripts, README and `.gitignore`
  - [x] 20.1 Add Mold & Magic's local files to `.gitignore`
    - Under a comment: `packs/*/history/`, `/my_printer.json` and `my_apps/MoldAndMagic/state.json`.
    - _Requirements: 8.10, 20.4_

  - [x] 20.2 Make the two additions to `.kiro/steering/design-interview.md`
    - Read the file first. Add the stage 4 line about `my_printer.json` and the default printer, and the
      `## Repair` paragraph after the stages, with the design's exact wording. Change nothing else.
    - _Requirements: 20.3_

  - [x] 20.3 Write `.kiro/hooks/start-studio.json`
    - Exactly as [Start_Hook] gives it: v1, SessionStart, one command action that serves cmd.exe, PowerShell and sh,
      and `timeout` 15.
    - _Requirements: 18.1, 18.3_

  - [x] 20.4 Check the hook command in each shell
    - From the repository root, run the hook's command with JSON on stdin in cmd.exe, in Windows PowerShell 5.1, and
      in PowerShell 7 when it is present. In WSL, run it in `sh` and `bash` from a temporary folder whose
      `.venv/bin/python` is a stand-in script that records its arguments. Run each in the background with a log.
    - Each must exit with 0, print exactly one line, return within 10 s, and leave the server running after its
      shell has ended. Stop Mold & Magic afterwards with `main.py --stop`. Starting Mold & Magic starts the
      Chat_Process, which sends no prompt and spends no credits.
    - Automated shell checks done (see `.venv\_logs\studio_hook_checks.log`): cmd.exe and Windows PowerShell 5.1
      pass; PowerShell 7 and WSL not run (not installed / not driven).
    - **pending: needs the person to open a new Kiro session** (the real-session check below).
    - Then check in real Kiro sessions: opening the folder starts Mold & Magic, the browser opens once, and the address
      line is in the session's context; a second session opens nothing and prints the line again. If the Implementer
      cannot open a new session itself, ask the person to do it.
    - Record which result came from which check in `.venv\_logs\studio_hook_checks.log`.
    - _Requirements: 18.2, 18.4, 18.5, 18.6, 18.7, 18.8_

  - [x] 20.5 Write `setup.bat` and `setup.sh`
    - Confirm the uv and Node.js install pages with Fetch.
    - Write the seven steps of [Setup scripts, README, steering and .gitignore]: go to the script's folder; find
      Python 3.12 or later; create or reuse `.venv`; install with pip's output in `.venv/_logs/setup.log`; run
      `main.py --check-engine`; check for uvx and npx; and print the next-step line.
    - The scripts need no administrator rights and change nothing outside the repository except pip's cache.
    - _Requirements: 19.1, 19.2, 19.3, 19.4, 19.5, 19.6, 19.7, 19.8, 23.4_

  - [x] 20.6 Add the Quick start and Chat with Kiro sections to `README.md`
    - The two sections as the design describes them, each as a Contents entry, in that order.
    - The relative links resolve, and the sections hold no Python block and name no extra other than
      `geometry-mesh`. No other section changes.
    - _Requirements: 20.1, 20.2, 20.5_

  - [x]* 20.7 Write tests for the README sections and the hook file in `tests/test_studio_docs.py`
    - The README's two sections and their Contents entries.
    - The hook's shape: v1, SessionStart, a command action, a timeout of at most 15, and no matcher.
    - _Requirements: 18.1, 20.1, 20.5_

- [x] 21. Checkpoint: the whole Mold & Magic
  - Run Mold & Magic's tests in the background, read the log, and check that they finish within 120 s with every
    `*_API_KEY` removed and no network.
  - Ensure all tests pass, ask the user if questions arise.

- [x] 22. Every gate before the Live_Check
  - [x] 22.1 Run every gate and compare it with the baseline
    - Each command runs in the background with its log under `.venv\_logs\` ending with its exit code.
    - From `packages/shapein3d-sdk`:
      - `python -W error::DeprecationWarning -m pytest -q -p no:cacheprovider`;
      - `python -m ruff check --config pyproject.toml . ../../examples ../../my_apps/MoldAndMagic`;
      - `python scripts/check_types.py`;
      - `python -W error -m compileall -q src tests scripts benchmarks ../../examples ../../my_apps/MoldAndMagic`;
      - `python -W error scripts/determinism_report.py`;
      - `python -m pytest -q -p no:cacheprovider tests/test_docs.py`.
    - From the repository root:
      - `python -m mypy --config-file my_apps/MoldAndMagic/tests/mypy.ini`;
      - `python -m pytest -q -p no:cacheprovider my_apps/MoldAndMagic`;
      - `python -m pytest -q -p no:cacheprovider tests/test_packs.py tests/test_catalogue.py`;
      - `git diff --check`.
    - Check that `git status --porcelain packages/shapein3d-sdk` is empty, and search the new and changed files for
      the name of any AI vendor, model or coding assistant.
    - Compare the counts with `.venv\_logs\studio_baseline_summary.log`. A failure is fixed at its cause and the gate
      run again; no test is removed, skipped or weakened.
    - _Requirements: 21.8, 21.9, 23.1, 23.2, 23.3, 23.7_

  - [x] 22.2 Run `setup.bat` in a fresh copy and check `setup.sh`
    - Copy the working tree, without `.venv/` and `.git/`, to a temporary folder. Run `setup.bat` there twice in the
      background with logs: the first run creates `.venv` and passes the engine check, and both runs end with the
      same next-step line.
    - Run `sh -n setup.sh` (WSL or Git's sh). Remove the temporary copy afterwards.
    - _Requirements: 23.6, 19.7_

  - [x] 22.3 Check the Studio_Page in a browser
    - Run Mold & Magic from a temporary copy of the repository layout with a failing temporary Pack added, so that
      nothing in the repository changes, and never press Approve on the real OB1 or OB2.
    - Check the Objects_List, the Object_Views of OB1 and OB2, the failing Pack, light and dark mode, and a window
      360 px wide.
    - If the Implementer cannot drive a browser itself, ask the person to look and report.
    - Done without a person: headless Edge driven over the DevTools protocol on a temporary copy of the layout, with
      a failing temporary Pack. Screenshots and logs are under `.venv\_logs\shots\` and `.venv\_logs\ui_*.log`.
      Checked: Objects_List, Object_Views of OB1, OB2 and the failing Pack (3D canvas drawn, checks panel), light and
      dark mode, 360 px (no element past the window edge), welcome checklist, printer choice, no console errors.
      Fixed: the `/favicon.ico` 404 (icon link in `studio.html`), the stretched "Try an example" button, and the
      checkbox row of the checklist wrapping at 360 px (`studio.css`).
    - _Requirements: 23.5_

  - [x] 22.4 Check the Chat_Panel in a browser with the Chat_Stand_In
    - Use `tests/live_check.py --stand-in` with `stream` (a streamed reply), `stop_pending` (Stop), `permissions` (a
      refused action), `signed_out` (Signed_Out) and `presets` (the saved-rules line). For no Kiro_CLI, use a run with
      LOCALAPPDATA and PATH pointing to empty folders.
    - If the Implementer cannot drive a browser itself, ask the person to look and report.
    - Done without a person (headless Edge, `live_check.py --stand-in`, LOCALAPPDATA and PATH pointing to an empty
      folder): `stream` (reply and credits line), `stop_pending` (Stop, then "Stopped"), `permissions` (refused
      action lines), `signed_out` and `signed_out_on_prompt` (the `kiro-cli login` line), `presets` (saved-rules
      line), and a Mold & Magic with no Kiro_CLI (install command). Fixed: a refused action line put its cross on a line of
      its own (`li.action` picked up the flex `.action` rule; `studio.css`). Re-checked at 360 px.
    - _Requirements: 23.8_

- [x] 23. Live_Check with the real Kiro CLI, then the report, the commit and the push
  - [x] 23.1 Run the Live_Check once
    - Only after every gate of task 22 passes. Check first that the Kiro_CLI is found and that `session/new` succeeds
      (signed in). If the Kiro_CLI is missing, the person is Signed_Out or there is no internet connection, tell the
      person what stopped it and ask before committing.
    - Run `python my_apps/MoldAndMagic/tests/live_check.py` from the repository root in the background, with its console
      output in `.venv\_logs\studio_live_check_run.log` ending with its exit code. The observer writes
      `.venv\_logs\studio_live_check.log`.
    - Carry out steps 1 to 8 of [Live_Check with the real Kiro CLI (Req 23.9)] in one Conversation:
      - the start, and the saved-rules line;
      - a one-word reply with its Credits_Line;
      - the Blocks_Command allowed;
      - a file write refused, after which `live_check_refused.txt` does not exist and `git status --porcelain` is
        unchanged;
      - the fetch MCP server;
      - `web_search` and `web_fetch`;
      - Stop;
      - `main.py --stop`, after which no `kiro-cli` process remains.
    - Record in the log what the Live_Check observed: each Permission_Request's structured fields and the answer, the
      `session/cancel` and its `stopReason`, how the MCP tools and the built-in web tools are named, Autopilot across
      Turns, the credits of each Turn and the session's total.
    - If the Implementer cannot drive the browser itself, ask the person to type the messages and press Stop while
      the harness logs.
    - _Requirements: 23.8, 23.9, 23.10, 23.12, 30.2_

  - [x] 23.2 Act on what the Live_Check observed
    - Compare it with the documented shapes and with the open points 3, 4 and 8 of [Gaps in the requirements] (a
      command's working folder, a web request's `resource`, Autopilot across Turns).
    - If a shape differs, change the Permission_Allow_List or the bridge, add a Chat_Stand_In scenario that sends the
      real shape, run every gate of task 22 again and find them all passing. Ask the person before running the
      Live_Check again.
    - If nothing differs, record "no change".
    - _Requirements: 23.10, 23.11, 24.8_

  - [x] 23.3 Report to the person
    - What was built, the Chat_Panel included.
    - How to start Mold & Magic: the Setup_Script, opening the folder in Kiro, starting it by hand, its address, and
      `kiro-cli login` for chat.
    - The results of the gates against the baseline, any difference found on the official pages (tasks 7.1, 7.3, 9.1
      and 20.5), and what the Live_Check observed, with the credits it spent.
    - _Requirements: 24.1, 24.9_

  - [x] 23.4 Stage the change by name and check what is staged
    - Stage Mold & Magic's files, the hook, the setup scripts, `README.md`, `.gitignore` and `design-interview.md` by
      name.
    - Check that nothing of the following is staged: a `.env` file other than `.env.example`, a file under `.venv/`,
      a History, `my_printer.json`, `state.json`, or an API key (a value given to a name that ends in `_API_KEY`, or
      a string shaped like a key in `git diff --cached`).
    - If something is, unstage it and tell the person before going on.
    - _Requirements: 24.2, 24.3_

  - [x] 23.5 Commit
    - Make one commit with the message `Add Mold & Magic with Kiro chat (App 1)` (changed at the person's decision), only after task 23.1 (or the person's
      agreement to commit without it) and with every gate passing after it. Never skip a hook.
    - _Requirements: 21.9, 24.4, 24.8_

  - [x] 23.6 Push and report the commit's hash
    - If the branch is `main` and `origin` is `https://github.com/rajeevkumar-05/ShapeIn3D.git`, push in the
      background with a log; otherwise ask the person first. When the push succeeds, report the hash.
    - _Requirements: 24.5, 24.6, 24.7_

## Notes

- **Running commands.** Every command runs in the background with its output in a log under `.venv\_logs\` that
  ends with the exit code (`tech.md`), and the log is read afterwards. Mold & Magic's tests run from the repository
  root:

  ```powershell
  New-Item -ItemType Directory -Force .venv\_logs | Out-Null
  .venv\Scripts\python.exe -m pytest -q -p no:cacheprovider my_apps/MoldAndMagic 2>&1 | ForEach-Object { "$_" } | Out-File -Encoding utf8 .venv\_logs\studio_tests.log
  "exit $LASTEXITCODE" | Out-File -Encoding utf8 -Append .venv\_logs\studio_tests.log
  ```

  `conftest.py` removes every `*_API_KEY` variable and blocks every connection except to 127.0.0.1, so no test signs
  in or spends credits (Requirements 22.1 and 31.1).
- **The real Kiro CLI.** No test starts it. In-process tests use the fake process or the Chat_Stand_In, and every
  child server in the tests gets LOCALAPPDATA and PATH pointing to empty folders. Only tasks 20.4 (start only, no
  prompt) and 23.1 (the Live_Check) start the real Kiro CLI.
- **Property tests.** Each one uses Hypothesis with at least 100 examples and starts with the comment
  `# Feature: app-01-studio, Property <n>: <text>`. Its generators sit in its own test file, so that tasks of one
  wave never write the same file; the checkpoint tasks may move generators that several files use into
  `conftest.py`.
- **Optional tasks (`*`).** These are extra tests that neither Requirement 22 nor Requirement 31 names: the unit tests
  of `studio_files.py`, the saved-rules finder and the watcher; Properties 7, 8, 13, 16, 19, 26, 29, 30, 33, 45 and
  56; the Node suite; and the README and hook test. Every test that Requirements 22 and 31 name, and every property
  that guards safety or privacy (10, 28, 37, 38, 53, 57), is required.
- **The oracle of Property 9.** The oracle is the `report.txt` that the public check command writes, not a private
  SDK name. `tests/test_studio_report.py` runs `python -m shapein3d.parts check` on temporary copies of a tiny passing
  design and a tiny failing one, and `parse_report` must read each result back to the same first line and findings.
  No private name of the SDK, such as `shapein3d.parts._report`, is imported in Mold & Magic's code or in its tests
  (Requirements 21.1 and 22.13).
- **Documentation and official pages.** Context7 is used before writing code that uses three.js or the Python
  standard library, and Fetch for the printers, the slicers, the ACP pages and the uv and Node.js pages
  (Requirement 23.4). No size or address is invented.
- **What stays unchanged.** `requirements.md`, `design.md` and `.config.kiro` stay unchanged, and so does every file
  under `packages/shapein3d-sdk/`, `catalogue/` and `.kiro/settings/`. Code, comments, documents and the commit
  message name no AI vendor, model or coding assistant (`structure.md`).

## Task Dependency Graph

```json
{
  "waves": [
    { "id": 0, "tasks": ["1.1"] },
    { "id": 1, "tasks": ["1.2"] },
    { "id": 2, "tasks": ["2.1", "2.3", "3.1", "7.1", "7.3", "8.1", "8.3"] },
    { "id": 3, "tasks": ["2.2", "2.4", "3.2", "3.3", "4.1", "5.1", "7.2", "7.4", "7.5", "8.2", "8.4", "9.1", "9.8"] },
    { "id": 4, "tasks": ["3.4", "4.2", "4.3", "4.4", "4.5", "5.2", "6.1", "7.6", "9.2", "9.9"] },
    { "id": 5, "tasks": ["3.5", "4.6", "5.3", "6.2", "7.7", "7.8", "9.3"] },
    { "id": 6, "tasks": ["3.6", "5.4", "6.3", "9.4"] },
    { "id": 7, "tasks": ["5.5", "6.4", "9.5"] },
    { "id": 8, "tasks": ["9.6"] },
    { "id": 9, "tasks": ["9.7"] },
    { "id": 10, "tasks": ["10"] },
    { "id": 11, "tasks": ["11.1", "11.2"] },
    { "id": 12, "tasks": ["11.3"] },
    { "id": 13, "tasks": ["11.4", "11.6", "11.7"] },
    { "id": 14, "tasks": ["11.5", "11.8", "12.1"] },
    { "id": 15, "tasks": ["12.2"] },
    { "id": 16, "tasks": ["12.3"] },
    { "id": 17, "tasks": ["12.4", "12.6", "12.7", "12.8", "12.9", "12.10", "12.11", "12.13", "12.14"] },
    { "id": 18, "tasks": ["12.5", "12.12", "12.15", "12.16"] },
    { "id": 19, "tasks": ["13"] },
    { "id": 20, "tasks": ["14.1", "14.3"] },
    { "id": 21, "tasks": ["14.2", "14.4"] },
    { "id": 22, "tasks": ["14.5", "14.6", "14.8"] },
    { "id": 23, "tasks": ["14.7", "14.9"] },
    { "id": 24, "tasks": ["15.1"] },
    { "id": 25, "tasks": ["15.2"] },
    { "id": 26, "tasks": ["15.3", "15.4", "15.5", "15.6", "15.9", "15.11", "15.14", "15.15", "15.16", "15.19", "16.1"] },
    { "id": 27, "tasks": ["15.7", "15.12", "15.18", "16.2", "16.3", "16.5", "16.6"] },
    { "id": 28, "tasks": ["15.8", "15.13", "16.4", "16.7"] },
    { "id": 29, "tasks": ["15.10"] },
    { "id": 30, "tasks": ["15.17"] },
    { "id": 31, "tasks": ["17"] },
    { "id": 32, "tasks": ["18.1", "18.2", "19.1", "19.2", "19.3", "19.6", "20.1", "20.2"] },
    { "id": 33, "tasks": ["18.3", "19.4", "20.3", "20.5"] },
    { "id": 34, "tasks": ["19.5", "20.4", "20.6"] },
    { "id": 35, "tasks": ["19.7", "19.8", "20.7"] },
    { "id": 36, "tasks": ["21"] },
    { "id": 37, "tasks": ["22.1"] },
    { "id": 38, "tasks": ["22.2", "22.3"] },
    { "id": 39, "tasks": ["22.4"] },
    { "id": 40, "tasks": ["23.1"] },
    { "id": 41, "tasks": ["23.2"] },
    { "id": 42, "tasks": ["23.3"] },
    { "id": 43, "tasks": ["23.4"] },
    { "id": 44, "tasks": ["23.5"] },
    { "id": 45, "tasks": ["23.6"] }
  ]
}
```
