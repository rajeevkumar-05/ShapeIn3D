# Requirements Document

## Introduction

BenchKeeper (App 2) lives in `my_apps/BenchKeeper/`. It helps a small business (a workshop, repair shop, small
manufacturer, lab or makerspace) keep running: it makes the tools the business needs (jigs, fixtures, holders) and
keeps the business's own spare parts ready to reprint. The person is the business owner or a member of staff, on
their own computer.

The roles stay as in `.kiro/steering/product.md`:

- **Kiro is the intelligence layer.** The person talks to Kiro (`/design-interview`) in BenchKeeper's Chat_Panel
  while BenchKeeper is Chat_Available, and otherwise in Kiro's own chat, by copy and paste. Kiro writes and repairs
  each pack's `design.json`, runs the Check_Command, records the answers and may add checked component sizes to
  `catalogue/`.
- **BenchKeeper is the window and the ledger.** It keeps the settings, the Parts_Shelf, the stock and the
  Print_Log; it shows each pack in 3D with its check results; it keeps every version; it records approvals; it works
  out cost estimates; and it opens a passing part in a Slicer.
- **The SDK is the geometry layer.** BenchKeeper uses only public names of `shapein3d.parts`,
  `shapein3d.geometry.measure_mesh` (for volume, as app-01-studio Q1 decided) and the public Check_Command, and builds
  no geometry itself.

BenchKeeper is a separate product from Mold & Magic (App 1, `.kiro/specs/app-01-studio/`). It copies and adapts
the parts it needs from Mold & Magic's design (the Server and its request gate, the Object_View, the Check_Panel,
History, Approve, Open in slicer, Download STL and the Kiro chat), and imports nothing from `my_apps/MoldAndMagic/`. It
leaves out Mold & Magic's My objects gallery, photo-to-fit, Try an example and the repair helper; it has its own two
Example_Packs in place of Try an example (D14). It has its own name, port (8750), colours and layout.

The change adds `my_apps/BenchKeeper/` (`main.py`, helper modules beside it, one web page, `Assets/`, `tests/`,
`examples/` and a `README.md`), may add `catalogue/` entries for the Example_Packs' sizes, and changes the
repository's root `README.md` (one "BenchKeeper (App 2)" section and its Contents entry) and `.gitignore`. It changes
nothing under `packages/shapein3d-sdk/`, `my_apps/MoldAndMagic/`, `.kiro/steering/` or `.kiro/hooks/`.

Facts read from the repository while writing this document (2026-12-01):

- `.kiro/hooks/auto-check-design.json` fires only for a `design.json` under a folder named `packs/` (matcher
  `(^|[\\/])packs[\\/](.+[\\/])?design\.json$`), and `tests/test_packs.py` re-checks only the folders in the root
  `packs/`. Packs in `my_apps/BenchKeeper/tools/` and `my_apps/BenchKeeper/parts/` are reached by neither, so the
  BenchKeeper's own flow must run the Check_Command (Requirement 9.2, D3).
- `.kiro/steering/design-interview.md` tells Kiro to make packs as `packs/OB<n>_<name>/`. A BenchKeeper pack lives
  elsewhere, so every message BenchKeeper prepares names the target pack folder (Requirement 7.4, D4).
- `.kiro/hooks/catalogue-entry-guard.json` (and `catalogue-entry-guard-created.json`) runs `tests/test_catalogue.py`
  when a `catalogue/*.json` entry is saved, and fixes the entry without inventing a value (D13).
- The design format of `shapein3d.parts` has no clearance field, and its `no_collision` check tests only that a part
  and a component share no volume. A tool's Clearance therefore reaches the design as sizes (Requirement 7.6).
- `catalogue/` holds only phones and everyday items today (`PH1` to `PH4`, `EV1` to `EV4`).
- Mold & Magic tries ports 8731 to 8741 (app-01-studio design, "Default port"), so BenchKeeper uses 8750, outside that
  range (D1).
- Git does not keep file times, so after a checkout the committed `report.txt` and `part.stl` of an Example_Pack may
  look older than its `design.json`. BenchKeeper therefore never prints an Example_Pack directly (D14).

Out of scope: payments, messages, online accounts, sending anything off the computer other than what the Kiro_CLI
sends with the person's own sign-in (Requirement 18), photo-to-fit, a gallery of every object, examples other than the two Example_Packs, multi-user
access, inventory of anything other than the Parts_Shelf, and any change to the SDK or Mold & Magic.

Known limits: every cost and time is an estimate from a simple formula (Requirement 14); a fill factor stands in for
walls, infill and supports, so real grams differ. Versions saved while BenchKeeper is not running are not kept.
"Current" is decided from file times. A Reprint waiting for "Printed?" is kept only in the Server's memory and is
lost if BenchKeeper stops (N5). The 3D view needs an internet connection to load three.js. The chat needs the
Kiro_CLI, a one-time `kiro-cli login` and an internet connection, and spends Kiro credits on every message.

## Decisions

The person settled every point below; the requirements follow them.

- **D1 Port.** The Server uses 127.0.0.1:8750 only, outside Mold & Magic's range of 8731 to 8741. If 8750 is taken, the
  Launcher says which port is busy and exits; it tries no other port. Mold & Magic's spec is unchanged.
- **D2 Business files in git.** `workshop.json`, `shelf.json`, `print_log.csv`, `photos/`, `tools/`, `parts/`,
  `state.json` and every pack's `history/` in `my_apps/BenchKeeper/` are git-ignored: they are this business's data.
  The Example_Packs in `my_apps/BenchKeeper/examples/` are committed (D14).
- **D3 Checking a pack.** BenchKeeper runs the Check_Command itself 5 seconds after a pack's `design.json` changes
  when no Current_Report exists for it (Requirement 9.2), at most once per design version, and waits while a check
  that Kiro started through the Workshop_Allow_List runs for that pack (N3). No new hook is added.
- **D4 Target folder.** `.kiro/steering/design-interview.md` is unchanged. Every message BenchKeeper prepares for
  Kiro names BenchKeeper pack folder to use and says to use it in place of `packs/OB<n>_<name>/`.
- **D5 Safety_Critical flag.** Only Shelf_Entries (spare parts) have the flag; Tool_Packs have none. The person
  answers yes or no when a Shelf_Entry is made, with no preselected answer. Setting it to yes takes one click;
  clearing it needs the part's name typed to confirm and is recorded in the Part_Pack's `notes.md`.
- **D6 Reprint when the Slicer fails.** The Print_Log line and the stock change are made only after the person
  confirms "Printed" in the Reprint dialog, which is offered once the Slicer has started or the STL has been
  downloaded. A failed start logs nothing.
- **D7 Stock after a reprint.** A reprint adds its quantity to the in-stock quantity for every Reason, "broke"
  included. A separate "Take one from stock" button lowers it by 1 when a spare is used. The in-stock quantity never
  goes above 10,000 (N6).
- **D8 Saved from a tool.** "Save as a spare part" copies the tool's `design.json`, `answers.json` and `notes.md` into
  a new Part_Pack; the two packs are independent afterwards.
- **D9 Month for the saving.** The calendar month in the computer's local time zone; a print counts in the month of
  its Print_Log date.
- **D10 No printer.** Until at least one Workshop_Printer is saved, Design it, Reprint and Open in slicer are not
  offered, and the Next_Step_Line says to add a printer.
- **D11 Material prices and printer speed.** Densities have editable defaults read from a material maker's datasheet;
  price per kg, machine cost per hour and each printer's grams per hour have no default and show "not set" until the
  person enters them. BenchKeeper invents no price.
- **D12 Printer list.** BenchKeeper has its own copy of Mold & Magic's Printer_List, `my_apps/BenchKeeper/Assets/printers.json`,
  made when this spec is built. If Mold & Magic's list does not exist then, the Implementer reads the makers' pages with
  Fetch, as app-01-studio Requirement 13.10 does.
- **D13 Kiro's writes.** From the Chat_Panel, Kiro may write inside an existing
  `my_apps/BenchKeeper/tools/TL<n>_<name>/` or `my_apps/BenchKeeper/parts/PT<n>_<name>/` folder, but not the check's own
  files or `history/`, and inside `catalogue/`, as in Mold & Magic. The existing hooks
  `.kiro/hooks/catalogue-entry-guard.json` and `.kiro/hooks/catalogue-entry-guard-created.json` still check each
  catalogue write; they are unchanged. Kiro may not write in `my_apps/BenchKeeper/examples/` or BenchKeeper's own files,
  and may not create a pack folder: BenchKeeper numbers and creates every folder (N9).
- **D14 Examples.** `my_apps/BenchKeeper/examples/` holds two committed Example_Packs: one tool, a drilling guide
  (`examples/tools/TL1_<name>/`), and one spare part, a knob or a clip (`examples/parts/PT1_<name>/`). Each is a full
  Pack (`design.json`, `answers.json`, `notes.md`, `report.txt`, `part.stl`, `preview.html`) that passes every check,
  with every size taken in the order of `.kiro/steering/geometry-rules.md` and its source recorded. The spare part's
  shelf data is in `examples/example_shelf.json`: one Shelf_Entry, not Safety_Critical, with no Photo and no cost.
  "Open the example" opens an Example_Pack read-only: BenchKeeper shows its 3D view, checks and Cost_Estimate, writes
  nothing in `examples/`, keeps no History for it, and leaves it out of the Dashboard's counts, the Parts_Shelf and the
  Print_Log. To change or print it, the person clicks "Make my own copy", which copies its `design.json`,
  `answers.json` and `notes.md` into the next free Tool_Pack or Part_Pack (with a new Shelf_Entry for the part); the
  copy is then checked and printed like any other Pack.
- **D15 Test piece.** Every new tool shows the tip "Print one test piece first", because Clearance reaches the design
  only as sizes (Requirement 7.6).

Safer choices N1 to N10, also settled:

- **N1** A Part_Pack folder with no Shelf_Entry is never printable (Requirement 10.1).
- **N2** A Print_Log field that a spreadsheet could read as a formula is quoted and prefixed with `'`
  (Requirement 13.7).
- **N3** The automatic check runs at most once per design version and waits for a check Kiro runs through the
  Workshop_Allow_List (Requirement 9.2).
- **N4** A spare part is printed only through Reprint, so every print of it is logged (Requirement 12.5).
- **N5** A Reprint waiting for "Printed?" is kept in memory only and is lost on restart (Requirement 13.12).
- **N6** The in-stock quantity is capped at 10,000 (Requirements 8.2 and 13.1).
- **N7** A Print_Log line in a currency other than the current Currency is left out of the Monthly_Saving
  (Requirement 4.5).
- **N8** The Fix with Kiro message is cut to 2,000 characters and ends with "and <n> more findings in report.txt"
  (Requirement 10.3).
- **N9** Kiro cannot create a pack folder; BenchKeeper numbers and creates them (Requirement 18.3).
- **N10** The change adds no start hook and no setup script, and no test runs the real Kiro_CLI (Requirement 19.13).

## Glossary

- **BenchKeeper**: BenchKeeper, the app in `my_apps/BenchKeeper/`: the Launcher, the Server and the Workshop_Page.
- **Launcher**: `my_apps/BenchKeeper/main.py`, the one program the person runs.
- **Server**: the local web server that the Launcher starts, written with the Python standard library.
- **Workshop_Page**: the one web page that the Server serves, with three.js 0.160.0.
- **Mold & Magic**: Mold & Magic, App 1, in `my_apps/MoldAndMagic/`, specified in `.kiro/specs/app-01-studio/`.
- **Settings_File**: `my_apps/BenchKeeper/workshop.json`: the workshop name, currency, Workshop_Printers, Materials and
  machine cost per hour.
- **Setup_Checklist**: the short first-run checklist that fills the Settings_File.
- **Workshop_Printer**: a printer saved in the Settings_File, with its name, bed `[x, y, z]` in mm, nozzle in mm and
  grams per hour.
- **Printer_List**: `my_apps/BenchKeeper/Assets/printers.json`, printers with their official bed size and nozzle (D12).
- **Material**: an entry of the Settings_File with a name, a density in g/cm³, a price per kg in the Currency and a
  fill factor from 0.05 to 1.0.
- **Currency**: the currency symbol of the Settings_File; ₹ by default.
- **Pack**: a Tool_Pack or a Part_Pack: a folder with `design.json`, `answers.json`, `notes.md` and, after a check,
  `report.txt`, `part.stl` or `part_NOT_OK.stl`, and `preview.html`.
- **Tool_Pack**: a folder `my_apps/BenchKeeper/tools/TL<n>_<name>/`, where `<n>` is a number from 1 and `<name>` uses
  lowercase letters, digits and `_`.
- **Part_Pack**: a folder `my_apps/BenchKeeper/parts/PT<n>_<name>/`, named the same way.
- **Example_Pack**: one of the two committed, read-only folders `my_apps/BenchKeeper/examples/tools/TL1_<name>/` (a
  drilling guide) and `my_apps/BenchKeeper/examples/parts/PT1_<name>/` (a knob or a clip) (D14). An Example_Pack is not a
  Pack: no rule about Packs applies to it unless the rule names it.
- **Example_Shelf**: `my_apps/BenchKeeper/examples/example_shelf.json`, the one read-only Shelf_Entry of the spare-part
  Example_Pack, not Safety_Critical.
- **Test_Piece_Tip**: the line "Print one test piece first", with the reason that the Clearance is built in as sizes
  (D15).
- **Job_Type**: one of: drilling or marking guide; holder for gluing, labelling, assembly or painting; sorting or
  counting tray; tool holder or rack; something else.
- **Workpiece**: the item a tool holds or guides, with its size, how many the tool holds at once and what must stay
  reachable.
- **Clearance**: the gap in mm between a tool and its Workpiece on every side; 0.3 mm by default.
- **Job_Message**: the text BenchKeeper prepares for Kiro from a tool's Job_Type, Workpiece, Clearance, chosen
  Workshop_Printer and target Tool_Pack.
- **Parts_Shelf**: the list of the business's spare parts, kept in `my_apps/BenchKeeper/shelf.json`.
- **Shelf_Entry**: one part on the Parts_Shelf: name, machine or place it is used, optional Photo, keep-on-hand
  quantity, in-stock quantity, cost to buy, Safety_Critical flag, and its Part_Pack.
- **Photo**: an image of a part, kept in `my_apps/BenchKeeper/photos/`.
- **Safety_Critical**: the flag of a Shelf_Entry (Tool_Packs have none) for a part used with gas, heat, brakes, mains electrics or food
  contact, or one that holds a person's weight.
- **Below_Stock**: a Shelf_Entry whose in-stock quantity is lower than its keep-on-hand quantity.
- **Reprint**: printing more pieces of a Shelf_Entry's part, with a quantity, a Reason, a Workshop_Printer and a
  Material.
- **Reason**: one of "broke", "restock" and "new machine".
- **Print_Log**: `my_apps/BenchKeeper/print_log.csv`, one line per confirmed Reprint.
- **Cost_Estimate**: the grams, print time, filament cost, machine cost, cost to print, cost to buy and saving per
  piece of a Pack, each with how it was worked out (Requirement 14).
- **Monthly_Saving**: the sum, over the Print_Log lines of the current month in the current Currency, of (cost to buy per piece minus cost to
  print per piece) times the quantity.
- **Dashboard**: the Workshop_Page's home view.
- **Check_Command**: `python -m shapein3d.parts check <pack folder>`. It writes `report.txt`, `part.stl` (when the
  design passes) or `part_NOT_OK.stl`, and `preview.html`, and exits with 0 (passes), 1 (fails) or 2 (missing or
  invalid).
- **Blocks_Command**: `python -m shapein3d.parts blocks`, which prints the building blocks and writes no file.
- **Report**: a Pack's `report.txt`, whose first line is `PASSES EVERY CHECK` or `FAILS: <n> findings`.
- **Current_Report**: a Report whose file time is the same as or later than that of the Pack's `design.json`.
- **Print_Gate**: the condition of app-01-studio Requirement 9.1, applied to a Pack: `design.json` loads, there is a
  Current_Report whose first line is exactly `PASSES EVERY CHECK`, and `part.stl` is at least as new as `design.json`.
- **Print_Block**: the condition under which a Pack can be printed: the Print_Gate holds and, for a Part_Pack, it has
  a Shelf_Entry and that Shelf_Entry is not Safety_Critical. The Print_Block never holds for an Example_Pack.
- **Object_View**: the view of one Pack: 3D view, status line, findings, Check_Panel, size, volume, Cost_Estimate,
  History, and the actions the Print_Block allows.
- **Check_Panel**: the part of the Object_View that shows the 9 Rules of `shapein3d.parts.RULES`.
- **History**: a Pack's `history/` folder, a copy of every version of its `design.json` with its result.
- **Slicer**: Bambu Studio, PrusaSlicer, OrcaSlicer or UltiMaker Cura.
- **Next_Step_Line**: the one line at the top of the Workshop_Page that says what to do next.
- **Plain_Message**: everyday words that say what happened and what to do next, with no rule identifier, exception
  name, traceback, HTTP status code or raw JSON. A pack folder name may appear.
- **Workshop_State**: `my_apps/BenchKeeper/state.json`, git-ignored: the running Server's port, pid, token and the
  person's view choices.
- **Workshop_Log**: `.venv/_logs/workshop.log`, where the details of errors go.
- **Kiro_CLI**: Kiro's command-line program `kiro-cli`, found as app-01-studio Requirement 26.1 says.
- **Chat_Process**: one running `kiro-cli acp --agent-engine v3` process that the Chat_Bridge started.
- **Chat_Bridge**: the part of the Server that runs the Chat_Process, speaks newline-delimited JSON-RPC 2.0 with it,
  answers its Permission_Requests and passes messages to and from the Chat_Panel.
- **Chat_Panel**: the part of the Workshop_Page where the person chats with Kiro.
- **Conversation**, **Turn**, **Signed_Out**, **Permission_Request**, **Credits_Line**, **Saved_Permission_Rule**:
  as defined in `.kiro/specs/app-01-studio/requirements.md`.
- **Chat_Available**: the Kiro_CLI was found, the Chat_Process runs, `initialize` and `session/new` answered without
  error and Autopilot is confirmed `off`.
- **Workshop_Allow_List**: the actions the Chat_Bridge allows (Requirement 18.3): writing a file inside an existing
  Tool_Pack or Part_Pack or inside `catalogue/`, running the Check_Command or the Blocks_Command, using a tool of the
  MCP server fetch or Context7, and using Kiro's built-in `web_fetch` or `web_search`.
- **Workshop_Tests**: the offline tests in `my_apps/BenchKeeper/tests/`.
- **Chat_Stand_In**: a program in the Workshop_Tests that speaks the same JSON-RPC as the Chat_Process and is used
  in its place.
- **Implementer**: Kiro, while it builds this spec.

## Requirements

### Requirement 1: Start BenchKeeper

**User Story:** As the business owner, I want one command that opens BenchKeeper, so that I can get to my tools and
parts without setup steps each day.

#### Acceptance Criteria

1. WHEN the Launcher starts and no BenchKeeper for this repository is running, THE Launcher SHALL start the Server and
   open the Workshop_Page in the default browser within 10 seconds.
2. WHEN the Launcher starts and a BenchKeeper for this repository is already running, THE Launcher SHALL open that
   BenchKeeper's page and exit with code 0 without starting a second Server.
3. THE Server SHALL listen on 127.0.0.1 port 8750 only.
4. IF port 8750 is in use by another program, THEN THE Launcher SHALL print one Plain_Message that names the port,
   says that another program is using it and how to free it, and exit with a non-zero code without trying another
   port (D1).
5. THE Server SHALL answer an identity request with the app name `shapein3d-workshop`, so that the Launcher tells a
   BenchKeeper from a Mold & Magic or another program on the same port.
6. WHEN the person presses Ctrl+C, closes the console window or runs the Launcher with `--stop`, THE Launcher SHALL
   stop the chat as in Requirement 18.10, then the Server, and print one Plain_Message with no traceback.
7. IF the Launcher runs with a Python that cannot import `shapein3d.parts`, THEN THE Launcher SHALL restart itself
   with the repository's `.venv` Python when it exists, and otherwise print one Plain_Message that names the setup
   command of the root README and exit with a non-zero code.
8. WHILE the Launcher runs in a console window, THE Launcher SHALL print only Plain_Messages there: BenchKeeper's
   address and how to stop it.

### Requirement 2: Keep the local server safe

**User Story:** As the business owner, I want BenchKeeper to answer only my own browser on my own computer, so that
no web page or other computer can read my shelf, change my stock or start a program.

#### Acceptance Criteria

1. THE Server SHALL apply the request gate of app-01-studio Requirement 2 to every request: the Host header must be
   `127.0.0.1:8750` or `localhost:8750`; a change or chat request must be a POST whose Origin is BenchKeeper's own
   address and which carries the secret token of this start; request bodies are at most 64 KB, apart from a Photo
   upload (2.6).
2. THE Server SHALL send no cross-origin permission headers, and SHALL send headers that stop other sites from
   framing the Workshop_Page and that allow scripts only from BenchKeeper itself and `https://cdn.jsdelivr.net`.
3. WHEN a request names a Pack, THE Server SHALL accept the name only if it is a Tool_Pack or Part_Pack name and the
   folder's real path, with links resolved, is directly inside `my_apps/BenchKeeper/tools/` or
   `my_apps/BenchKeeper/parts/` as its prefix says, or, for a request that only reads, is one of the two Example_Packs.
4. THE Server SHALL serve only the Workshop_Page, the files in `my_apps/BenchKeeper/Assets/`, its own data answers
   (Example_Packs included), a Shelf_Entry's Photo, and, while the Print_Block holds, the Pack's `part.stl`.
5. IF a request asks for any other path, including `..`, an absolute path, a backslash or an encoded form of these,
   THEN THE Server SHALL refuse it with a Plain_Message.
6. WHEN a Photo is uploaded, THE Server SHALL accept it only as a JPEG, PNG or WebP of at most 10 MB, identified from
   its first bytes, and save it under a name the Server makes in `my_apps/BenchKeeper/photos/`.
7. THE Workshop_Page SHALL insert text from files, settings and the Chat_Process as plain text, so that markup in them
   never runs.
8. THE BenchKeeper SHALL treat every value from a file, a request or the Chat_Process as data, and evaluate, execute or
   import none of them.
9. IF a change, approve, reprint, open-in-slicer or download request names an Example_Pack, THEN THE Server SHALL
   refuse it with a Plain_Message that offers "Make my own copy" (D14).

### Requirement 3: First-run setup

**User Story:** As the business owner, I want a short checklist the first time, so that costs and the fits-the-bed
check use my own workshop's numbers.

#### Acceptance Criteria

1. WHEN the Workshop_Page opens and the Setup_Checklist is not finished, THE Workshop_Page SHALL show it with 5 items:
   workshop name, currency, printers, materials and machine cost per hour.
2. THE Setup_Checklist SHALL accept a workshop name of 1 to 80 characters.
3. THE Setup_Checklist SHALL offer ₹ as the Currency and let the person replace it with any symbol or code of 1 to
   5 characters.
4. THE Setup_Checklist SHALL let the person add a Workshop_Printer by picking a printer of the Printer_List or by
   entering a name, a bed size (each side 50 to 1000 mm) and a nozzle (0.1 to 2.0 mm), and SHALL ask for its grams
   per hour (0.1 to 1000 g/h) (D11, D12).
5. THE Setup_Checklist SHALL list PLA, PETG, ABS and TPU as Materials, each with an editable density (0.5 to
   3.0 g/cm³), price per kg (0 or more) and fill factor (0.05 to 1.0, default 0.5), and let the person add, rename and
   remove Materials.
6. THE BenchKeeper SHALL take each default density from a material maker's datasheet read with Fetch during the build,
   and record that page's https URL and the date it was read in the Settings_File beside the value.
7. THE Setup_Checklist SHALL accept a machine cost per hour of 0 or more in the Currency.
8. WHEN the person saves a Setup_Checklist item, THE BenchKeeper SHALL write the Settings_File through a temporary file
   that is then moved into place, and keep every other value of it unchanged.
9. IF a value is outside its range or not a number, THEN THE Setup_Checklist SHALL keep the old value and show a
   Plain_Message with the allowed range.
10. WHEN the Settings_File is read back after a save, THE BenchKeeper SHALL get the same values that were saved
    (round trip).
11. IF the Settings_File is missing, cannot be read or is not in its usual form, THEN THE BenchKeeper SHALL show the
    Setup_Checklist with a Plain_Message, and leave the broken file in place until the person saves a new one.
12. THE Workshop_Page SHALL let the person reopen the settings at any time and change every value of the
    Setup_Checklist.
13. WHILE no Workshop_Printer is saved, THE Workshop_Page SHALL offer neither Design it, Reprint nor Open in slicer,
    and THE Next_Step_Line SHALL say "Add a printer in the settings" (D10).

### Requirement 4: The Dashboard

**User Story:** As the business owner, I want one home page that shows what needs doing, so that I see at a glance
which parts to reprint and what BenchKeeper has saved me.

#### Acceptance Criteria

1. THE Dashboard SHALL list every Below_Stock Shelf_Entry with its name, machine or place, in-stock and keep-on-hand
   quantities, lowest in-stock-to-keep-on-hand ratio first, each with a Reprint button when the Print_Block holds and
   the reason when it does not.
2. THE Dashboard SHALL list the 10 most recent Print_Log lines, newest first, with date, part, quantity, Reason and
   estimated cost.
3. THE Dashboard SHALL show the number of tools made, where a tool counts as made when its Tool_Pack's current version
   passes every check and is approved, and list the 5 newest of them.
4. THE Dashboard SHALL show the Monthly_Saving of the current calendar month in the Currency, labelled "estimated", with
   how it was worked out and how many Print_Log lines of the month it covers (D9).
5. IF a Print_Log line of the current month has no cost to buy, no cost to print, or a currency other than the
   current Currency, THEN THE Dashboard SHALL leave that line out of the Monthly_Saving and say how many lines were
   left out and why (N7).
6. THE Dashboard SHALL offer "Make a tool", "Add a spare part" and "Open the example" buttons and show the
   Next_Step_Line.
7. WHEN a Pack, the Parts_Shelf or the Print_Log changes, THE Dashboard SHALL show the change within 2 seconds.
8. IF BenchKeeper has no Shelf_Entry, no Tool_Pack and no Print_Log line, THEN THE Dashboard SHALL say "Nothing here
   yet: make a tool, add a spare part or open the example".
9. THE Dashboard SHALL leave the Example_Packs and the Example_Shelf out of every count, list and Monthly_Saving
   (Requirement 21).

### Requirement 5: Look and feel of its own

**User Story:** As the business owner, I want BenchKeeper to look like its own product, so that I never mix it up
with Mold & Magic.

#### Acceptance Criteria

1. THE Workshop_Page SHALL show the name "BenchKeeper" and the workshop name from the Settings_File in its
   header and in the browser tab title.
2. THE Workshop_Page SHALL use an accent colour other than Mold & Magic's `#2563eb` and `#60a5fa`, keep a text contrast
   of at least 4.5:1 in light and dark mode, and keep green and red for ticks and crosses.
3. THE Workshop_Page SHALL use a layout with a side navigation of Dashboard, Tools, Parts shelf, Print log and
   Settings, which collapses to a menu button below 720 px wide.
4. THE Workshop_Page SHALL make every button at least 44 px high with words on it, reachable and pressable with the
   keyboard with a visible focus, and show every control without horizontal scrolling from 360 px to 3840 px wide.
5. THE Workshop_Page SHALL leave out Mold & Magic's My objects gallery, photo-to-fit, Try an example and Fix something
   broken, and offer its own Open the example (Requirement 21) in place of Try an example.

### Requirement 6: Tools section

**User Story:** As a member of staff, I want to describe a job and its workpiece, so that Kiro can design a jig,
fixture or holder that fits it.

#### Acceptance Criteria

1. THE Tools section SHALL list every Tool_Pack, highest TL number first, with its name, Job_Type, state ("PASSES",
   "FAILS: <n>", "Being designed…", "Not checked yet", "No design yet" or "Can't be read") and "Approved" when its
   current version is approved.
2. WHEN the person clicks Make a tool, THE Workshop_Page SHALL ask for a name, a Job_Type, the Workpiece, the
   Clearance, a Workshop_Printer and a Material.
3. THE Workshop_Page SHALL take the Workpiece's size either as a box (length, width, height, each 0.1 to 1000 mm) or a
   cylinder (diameter and height, each 0.1 to 1000 mm), or from a `catalogue/` entry the person picks.
4. THE Workshop_Page SHALL ask how many Workpieces the tool holds at once (1 to 500) and, in up to 500 characters,
   what must stay reachable (for example where the drill goes).
5. THE Workshop_Page SHALL offer the Clearance as 0.3 mm and accept 0.0 to 5.0 mm.
6. WHERE the Job_Type is "something else", THE Workshop_Page SHALL ask for a description of up to 500 characters.
7. IF a Workpiece size or count is missing or outside its range, THEN THE Workshop_Page SHALL start nothing and show a
   Plain_Message naming the field and its range.
8. WHEN the person clicks Make a tool with valid answers, THE BenchKeeper SHALL create the next free Tool_Pack folder
   `TL<n>_<name>`, choosing `<n>` itself (N9), with `answers.json` holding the person's answers and their source "the
   person, BenchKeeper", and `notes.md` naming any `catalogue/` entry used.
9. WHEN a Tool_Pack is created, THE Workshop_Page SHALL show the Test_Piece_Tip in that tool's Object_View and keep
   showing it there (D15).
10. THE Tools section SHALL offer no Safety_Critical flag for a Tool_Pack (D5).

### Requirement 7: Design it with Kiro

**User Story:** As a member of staff, I want one button that starts Kiro on my job, so that I do not have to explain
the job twice.

#### Acceptance Criteria

1. THE BenchKeeper SHALL make the Job_Message as `/design-interview ` followed by one plain paragraph that names the
   Tool_Pack folder, the Job_Type, the Workpiece's size and its source, the count, what must stay reachable, the
   Clearance, the Workshop_Printer's bed and nozzle and the Material.
2. WHILE BenchKeeper is Chat_Available and no Turn runs, WHEN the person clicks Design it, THE Chat_Bridge SHALL send
   the Job_Message as one message and THE Chat_Panel SHALL open.
3. WHILE BenchKeeper is not Chat_Available, WHEN the person clicks Design it, THE Workshop_Page SHALL copy the
   Job_Message to the clipboard and say "Copied: now paste it into Kiro's chat (Ctrl+V)", with Cmd+V on a Mac.
4. THE Job_Message SHALL tell Kiro to write the design in the named Tool_Pack folder in place of
   `packs/OB<n>_<name>/`, to keep the Workpiece as a component of the design, and to run the Check_Command on that
   folder (D4).
5. THE Job_Message SHALL state the Workpiece's size as the person's measurement or the named `catalogue/` entry, so
   that Kiro invents no size (`.kiro/steering/geometry-rules.md`).
6. THE Job_Message SHALL ask Kiro to make every opening that takes a Workpiece larger than the Workpiece by twice the
   Clearance in each direction across the opening, because the design format has no clearance field.
7. FOR ALL valid tool answers, THE Job_Message SHALL contain each answer's value exactly once and only the characters
   that the person typed or BenchKeeper added, with line breaks in the person's text replaced by spaces.
8. WHEN the Job_Message would be longer than 2,000 characters, THE Workshop_Page SHALL ask the person to shorten what
   must stay reachable or the description, and send or copy nothing.

### Requirement 8: Parts shelf

**User Story:** As the business owner, I want to keep a list of my own spare parts with their stock, so that I know
what to reprint before a machine stops.

#### Acceptance Criteria

1. THE Parts_Shelf SHALL list every Shelf_Entry with its name, machine or place, in-stock and keep-on-hand
   quantities, its Part_Pack's state, "Safety-critical" when flagged, and its Photo when it has one.
2. WHEN the person clicks Add a spare part, THE Workshop_Page SHALL ask for a name (1 to 80 characters), the machine
   or place it is used (up to 120 characters), the keep-on-hand quantity (0 to 10,000), the in-stock quantity (0 to
   10,000), the cost to buy (0 or more in the Currency, or left empty), the Safety_Critical flag and an optional Photo.
3. THE Workshop_Page SHALL show the Safety_Critical question with its categories (gas, heat, brakes, mains electrics,
   food contact, anything holding a person's weight) and no preselected answer, and save the Shelf_Entry only once the
   person has answered yes or no (D5).
4. WHEN a Shelf_Entry is saved, THE BenchKeeper SHALL create the next free Part_Pack folder `PT<n>_<name>`, choosing
   `<n>` itself (N9), with `answers.json` and `notes.md`, and write `shelf.json` through a temporary file that is then moved into place.
5. WHEN the person clicks Design it for a Shelf_Entry, THE BenchKeeper SHALL prepare a message as in Requirement 7 that
   names the Part_Pack folder and asks Kiro to design a replacement from the person's measurements of the old part,
   and send it while Chat_Available or copy it otherwise.
6. WHEN the person clicks "Save as a spare part" on a Tool_Pack, THE BenchKeeper SHALL ask for the Shelf_Entry's fields
   as in 8.2 and copy the tool's `design.json`, `answers.json` and `notes.md` into a new Part_Pack, with one line in
   its `notes.md` naming the Tool_Pack it came from (D8).
7. THE BenchKeeper SHALL keep a Photo only in `my_apps/BenchKeeper/photos/`, and include no Photo and no Shelf_Entry data
   other than the part's name and machine in any message to Kiro.
8. WHEN the person edits a Shelf_Entry, THE BenchKeeper SHALL keep its Part_Pack and every field the person did not
   change.
9. WHEN the person clicks "Take one from stock" and the in-stock quantity is above 0, THE BenchKeeper SHALL lower it by 1
   (D7).
10. WHEN the person deletes a Shelf_Entry, THE BenchKeeper SHALL ask for confirmation, remove the entry and its Photo, and
    keep its Part_Pack folder and its Print_Log lines.
11. IF `shelf.json` cannot be read or is not in its usual form, THEN THE BenchKeeper SHALL show a Plain_Message, change
    nothing in it, and keep showing every Pack.

### Requirement 9: Object view, checks and history

**User Story:** As a member of staff, I want to see a tool or part in 3D with its check results and versions, so that
I can judge whether it is ready.

#### Acceptance Criteria

1. THE Object_View SHALL show a Pack with the behaviour of app-01-studio Requirements 4 to 6 and 8 (the 3D view with
   the part colours and the Workpiece or other components see-through, the status line, the findings, size and
   volume, the 9 checks with their marks and reasons, and the History list), adapted to BenchKeeper's look.
2. WHEN a Pack's `design.json` changes and the Pack has had no Current_Report for 5 seconds, THE Server SHALL run the
   Check_Command on that Pack with BenchKeeper's own Python, as a background process started with an argument list,
   with its output in `.venv/_logs/workshop-check-<pack>.log`, at most one per Pack at a time (D3).
3. IF a Check_Command runs longer than 15 minutes, THEN THE Server SHALL stop it and show a Plain_Message.
4. WHILE the Check_Command runs for the open Pack, THE Object_View SHALL show "Checking…" with a spinner and hide every
   print action.
5. WHEN the `design.json` or the Report of the open Pack changes, THE Object_View SHALL show the new state within 2
   seconds, with no click.
6. THE Object_View SHALL keep every version of a Pack's `design.json` in its `history/` folder with its result, as
   app-01-studio Requirement 8 describes, and give no History file the name `design.json`.
7. THE Server SHALL run `build_design` in a separate worker process and keep each result by the design's SHA-256, as
   app-01-studio Requirement 4.6 and 4.10 describe.
8. THE Server SHALL start the check of 9.2 at most once per version of a Pack's `design.json`, identified by its
   SHA-256, whatever the check's result (N3).
9. WHILE a Check_Command that the Chat_Bridge allowed for a Pack runs, THE Server SHALL start no check of 9.2 for that
   Pack (N3).
10. WHEN a Check_Command that the Chat_Bridge allowed ends and the Pack still has no Current_Report, THE Server SHALL
    start the 5-second wait of 9.2 again for that Pack (N3).

### Requirement 10: The failing-part block

**User Story:** As the business owner, I want only parts that pass every check to be printable, so that we never
waste filament or fit a bad part.

#### Acceptance Criteria

1. THE Print_Block SHALL hold for a Pack only when its Print_Gate holds and, for a Part_Pack, the Part_Pack has a
   Shelf_Entry that is not Safety_Critical.
2. WHILE the Print_Gate does not hold for a Pack, THE Object_View and THE Dashboard SHALL hide Approve, Reprint, Open
   in slicer and Download STL for it, show the Pack's findings, and offer "Fix with Kiro".
3. WHEN the person clicks Fix with Kiro, THE BenchKeeper SHALL prepare the message `In <pack folder>: fix every finding
   of the last check.` followed by the Report's finding lines, and send it while Chat_Available or copy it otherwise.
4. WHEN a request to approve, reprint, open a Slicer or download arrives, THE Server SHALL decide the Print_Block
   again from the files on disk, and refuse the request with a Plain_Message when it does not hold.
5. THE BenchKeeper SHALL offer `part_NOT_OK.stl` to no Slicer and for no download.
6. IF the Fix with Kiro message would be longer than 2,000 characters, THEN THE BenchKeeper SHALL keep only the whole
   finding lines that fit within 2,000 characters together with the closing line `and <n> more findings in
   report.txt`, where `<n>` is the number of finding lines left out (N8).
7. IF a Part_Pack folder has no Shelf_Entry, THEN THE Server SHALL refuse every approve, reprint, open-in-slicer and
   download request for it with a Plain_Message, and THE Object_View SHALL hide every print action for it and offer
   "Add it to the parts shelf" (N1).

### Requirement 11: The safety-critical block

**User Story:** As the business owner, I want parts whose failure could hurt someone to be impossible to print from
BenchKeeper, so that staff always fit the official replacement.

#### Acceptance Criteria

1. WHILE a Shelf_Entry is Safety_Critical, THE Workshop_Page SHALL show "Use the official replacement part" in place
   of Approve, Reprint, Open in slicer and Download STL, wherever that part appears.
2. WHILE a Shelf_Entry is Safety_Critical, THE Server SHALL refuse every approve, reprint, open-in-slicer and download
   request for its Part_Pack with the Plain_Message "Use the official replacement part", whatever its check result.
3. THE BenchKeeper SHALL keep a Safety_Critical Shelf_Entry, its Part_Pack and its Photo, and show its 3D view and checks.
4. WHEN the person sets a Shelf_Entry to Safety_Critical, THE BenchKeeper SHALL apply 11.1 and 11.2 at once.
5. WHEN the person clears the Safety_Critical flag, THE BenchKeeper SHALL first ask the person to type the part's name
   to confirm, and add a line with the date and the change to the Part_Pack's `notes.md` (D5).
6. IF `shelf.json` cannot be read, THEN THE Server SHALL count every Part_Pack as Safety_Critical until it can be read
   again.
7. FOR ALL Shelf_Entries and Pack states, THE Print_Block SHALL not hold for a Safety_Critical Shelf_Entry.

### Requirement 12: Approve and Open in slicer

**User Story:** As a member of staff, I want to approve a passing tool or part and send it to the slicer, so that I
can print it.

#### Acceptance Criteria

1. WHEN the person clicks Approve while the Print_Block holds, THE BenchKeeper SHALL record the approval in the Pack's
   `answers.json` and `notes.md` with the behaviour of app-01-studio Requirement 10 (one entry and one line, the old
   text kept byte for byte, both files or neither), with "BenchKeeper" in place of "Mold & Magic".
2. WHILE the Print_Block holds for a Tool_Pack, THE Object_View SHALL offer Open in <Slicer> and Download STL, with the
   Slicer finding and starting of app-01-studio Requirement 12.
3. THE Server SHALL start a Slicer only from its found path, with an argument list, no shell and the absolute path of
   the Pack's `part.stl` as its only file.
4. IF no Slicer is found or the Slicer cannot be started, THEN THE Object_View SHALL show a Plain_Message and offer
   Download STL, which saves the Pack's `part.stl` as `<pack>.stl`.
5. THE BenchKeeper SHALL open a Part_Pack's `part.stl` in a Slicer or offer it for download only from the Reprint dialog
   of Requirement 13, so that every print of a spare part goes through Reprint (N4).
6. IF an open-in-slicer or download request for a Part_Pack arrives without a Reprint waiting for "Printed?", THEN THE
   Server SHALL refuse it with a Plain_Message that offers Reprint (N4).

### Requirement 13: Reprint

**User Story:** As a member of staff, I want to reprint a spare part in a few clicks and have the stock and log kept
for me, so that the shelf stays right.

#### Acceptance Criteria

1. WHEN the person clicks Reprint while the Print_Block holds, THE Workshop_Page SHALL ask for a quantity (1 to 500,
   and at most 10,000 minus the in-stock quantity; default the amount that brings the in-stock quantity up to
   keep-on-hand, at least 1), a Reason, a Workshop_Printer and a Material, and show the Cost_Estimate for that
   quantity (N6).
2. WHEN the person confirms the Reprint dialog, THE Server SHALL open the Pack's `part.stl` in the chosen Slicer as in
   Requirement 12.3, or offer Download STL when no Slicer is found.
3. WHEN the Slicer has started or the STL has been downloaded, THE Workshop_Page SHALL ask "Printed?" with Printed and
   Cancel (D6).
4. WHEN the person clicks Printed, THE BenchKeeper SHALL append one line to the Print_Log and add the quantity to the
   Shelf_Entry's in-stock quantity, whatever the Reason, "broke" included (D7).
5. IF the Slicer cannot be started and the STL is not downloaded, or the person clicks Cancel, THEN THE BenchKeeper SHALL
   leave the Print_Log and the in-stock quantity unchanged.
6. THE Print_Log line SHALL hold, in this order: `date` (local, YYYY-MM-DD), `part` (the Part_Pack folder name),
   `name`, `quantity`, `reason`, `printer`, `material`, `grams` (estimated, for the whole quantity), `cost_to_print`
   (estimated, for the whole quantity), `cost_to_buy_each` (empty when not set), `currency`.
7. THE BenchKeeper SHALL write the Print_Log as UTF-8 CSV with a header line, append each line with one write followed by
   a flush, and write every field that a spreadsheet could read as a formula (a value starting with `=`, `+`, `-`,
   `@`, a tab or a carriage return), and every field starting with `'`, with one `'` added in front and the whole
   field quoted, so that a spreadsheet shows it as text (N2).
8. FOR ALL Print_Log lines BenchKeeper writes, reading the Print_Log back with BenchKeeper's reader, which removes
   the one `'` that 13.7 added, SHALL give the same field values (round trip).
9. IF the stock change fails after the Print_Log line was appended, THEN THE BenchKeeper SHALL remove that line again,
   so that both records or neither are kept, and show a Plain_Message.
10. WHEN the Reprint is recorded, THE Dashboard and the Parts_Shelf SHALL show the new in-stock quantity and Print_Log
    line within 2 seconds.
11. IF the Print_Log cannot be read or has an unknown header, THEN THE BenchKeeper SHALL show a Plain_Message, append
    nothing to it, and keep the stock unchanged.
12. THE Server SHALL keep a Reprint waiting for "Printed?" only in memory (N5).
13. IF BenchKeeper stops before the person answers "Printed?", THEN THE BenchKeeper SHALL record nothing for that
    Reprint, so that the person starts the Reprint again after a restart (N5).

### Requirement 14: Cost estimates

**User Story:** As the business owner, I want to see what a print costs compared with buying the part, so that I
know when printing saves money.

#### Acceptance Criteria

1. THE BenchKeeper SHALL take a Pack's volume in cm³ from `shapein3d.geometry.measure_mesh` on the meshes `build_design`
   returns, summing every part, as app-01-studio Requirement 5.5 does.
2. THE BenchKeeper SHALL compute grams per piece as volume in cm³ × the Material's density in g/cm³ × the Material's fill
   factor.
3. THE BenchKeeper SHALL compute print time per piece in hours as grams per piece ÷ the Workshop_Printer's grams per
   hour.
4. THE BenchKeeper SHALL compute filament cost per piece as grams per piece ÷ 1000 × the Material's price per kg, machine
   cost per piece as print time per piece × the machine cost per hour, and cost to print per piece as their sum.
5. THE BenchKeeper SHALL compute the saving per piece as the Shelf_Entry's cost to buy minus the cost to print per piece,
   and show a negative saving as "printing costs <amount> more".
6. THE BenchKeeper SHALL multiply every per-piece value by the quantity for a Reprint, and compute from unrounded values,
   rounding only for display: grams to 1 g, time to the minute, money to 2 decimals in the Currency.
7. THE Object_View SHALL label every value of the Cost_Estimate "estimate", and show beside each one how it was worked
   out with the numbers used, for example "38 g = 30.6 cm³ × 1.24 g/cm³ × 0.5 fill".
8. IF the volume cannot be measured, or a value that a step needs is not set, THEN THE Object_View SHALL show "not
   set" or "can't be measured" for that step and every step that depends on it, with what to enter, and show the
   other steps.
9. FOR ALL valid inputs, THE Cost_Estimate SHALL grow or stay the same when the volume, density, fill factor, price per
   kg or machine cost per hour grows, and shrink or stay the same when the grams per hour grows (metamorphic property).
10. THE Monthly_Saving SHALL be the sum, over the Print_Log lines whose date lies in the current local calendar month
    whose `currency` is the current Currency and that have both costs, of (cost to buy each × quantity − cost to
    print) (D9, N7).

### Requirement 15: Next step and plain words

**User Story:** As a member of staff, I want one line that always says what to do next, and messages in plain words,
so that I am never stuck.

#### Acceptance Criteria

1. THE Workshop_Page SHALL always show one Next_Step_Line, the line of the first matching row, read from the top:
   (1) setup not finished: "Finish the setup checklist"; (2) no Workshop_Printer: "Add a printer in the settings";
   (3) on the Dashboard with a Below_Stock part that passes: "Reprint <name>: <n> below keep-on-hand";
   (4) on the Dashboard otherwise: "Make a tool or add a spare part"; (5) in an Object_View of a Safety_Critical part:
   "Use the official replacement part"; (6) in an Object_View of an Example_Pack: "This is an example: make your own
   copy to change or print it"; (7) a Part_Pack with no Shelf_Entry: "Add it to the parts shelf"; (8) a Pack with no
   `design.json`: "Answer Kiro's questions in the chat"; (9) a Pack being checked or designed: "Kiro is working… wait
   for the check"; (10) a failing Pack: "Click Fix with Kiro"; (11) a passing Pack not approved: "Look at it and
   approve it"; (12) a passing, approved Tool_Pack: "Print one test piece first, then open it in your slicer"; (13) a
   passing, approved Part_Pack: "Reprint it when you need more".
2. WHEN the situation changes, THE Workshop_Page SHALL show the new Next_Step_Line within 2 seconds.
3. THE BenchKeeper SHALL show the person only Plain_Messages, apart from Kiro's own replies in the Chat_Panel, and write
   the details of each error to the Workshop_Log.
4. IF anything unexpected fails while the Server handles a request, THEN THE Server SHALL answer with a Plain_Message,
   write the details to the Workshop_Log and keep running.
5. IF the Server stops answering, THEN THE Workshop_Page SHALL say "BenchKeeper has stopped: start it again with
   <command>" and reconnect by itself once the Server answers again.

### Requirement 16: What BenchKeeper uses and writes

**User Story:** As the owner of the repository, I want BenchKeeper to stay inside its own folder, so that the SDK,
Mold & Magic and the packs keep working as they do.

#### Acceptance Criteria

1. THE BenchKeeper SHALL import from the SDK only the public names of `shapein3d.parts` (its `__all__`) and
   `shapein3d.geometry.measure_mesh`, and no module whose name starts with `_`.
2. THE BenchKeeper SHALL import nothing from `my_apps/MoldAndMagic/` and read no file there.
3. THE BenchKeeper SHALL need only the Python 3.12 standard library and the SDK installed with `geometry-mesh`.
4. THE BenchKeeper SHALL write only inside `my_apps/BenchKeeper/`, outside its `examples/` (the Settings_File,
   `shelf.json`, the Print_Log, Photos, the Workshop_State, Packs' `answers.json`, `notes.md` and `history/`, new Pack
   folders), and its logs under `.venv/_logs/`; `design.json` is Kiro's, `catalogue/` entries are Kiro's (D13), and
   `report.txt`, `part.stl`, `part_NOT_OK.stl` and `preview.html` are the Check_Command's.
5. THE Implementer SHALL leave every file under `packages/shapein3d-sdk/`, `my_apps/MoldAndMagic/`, `.kiro/steering/` and
   `.kiro/hooks/` unchanged, and add no start hook and no setup script (N10).
6. THE Implementer SHALL lay out `my_apps/BenchKeeper/` as `.kiro/steering/structure.md` describes an app: `main.py` with
   helper modules beside it, one web page, `Assets/` and `tests/`, plus `README.md`, `examples/`, `tools/` and
   `parts/`.
7. THE Implementer SHALL list in `.gitignore` BenchKeeper's business files and run-time files of D2, and keep
   `my_apps/BenchKeeper/examples/` tracked.
8. THE Implementer SHALL name no AI vendor, model or coding assistant in BenchKeeper's code, comments, documents and
   specs or in the commit message; only Kiro, the Kiro_CLI, the MCP servers of `tech.md` and the Slicers are named.

### Requirement 17: Nothing leaves the computer

**User Story:** As the business owner, I want my shelf, stock, costs and photos to stay on my computer, so that my
business data is private.

#### Acceptance Criteria

1. THE BenchKeeper's own code SHALL open no network connection other than its 127.0.0.1 Server and the pipes to the
   Chat_Process, and need no API key.
2. THE BenchKeeper SHALL offer no payment, no message sending (email, SMS or chat to anyone other than Kiro), no online
   account and no upload.
3. THE BenchKeeper SHALL send Kiro only the messages the person sends or approves in the Chat_Panel or copies, and
   include in them no Photo, stock quantity, cost, price or Print_Log data (8.7).
5. THE Implementer SHALL say in plain words in `my_apps/BenchKeeper/README.md` that BenchKeeper itself sends nothing off the computer, that the
   stock, costs, prices, Photos and the Print_Log are never sent to Kiro, and that only the messages the person sends
   to Kiro in the chat leave the computer, through the Kiro_CLI with the person's own sign-in.
4. THE Workshop_Page SHALL load nothing from outside the computer other than three.js 0.160.0 from
   `https://cdn.jsdelivr.net`.

### Requirement 18: Kiro chat

**User Story:** As a member of staff, I want to talk to Kiro inside BenchKeeper, so that I can design and fix tools
and parts without switching windows.

#### Acceptance Criteria

1. THE Chat_Bridge SHALL run the chat with the behaviour of app-01-studio Requirements 25, 26, 29 and 30: one
   long-running `kiro-cli acp --agent-engine v3` Chat_Process per Conversation, started when the Server starts, with
   an argument list, no shell, the repository root as working folder and newline-delimited JSON-RPC 2.0; replies
   streamed as plain text; Stop; the Credits_Line; and closing the Chat_Process and the programs it started when the
   BenchKeeper stops.
2. WHEN `session/new` answers without error, THE Chat_Bridge SHALL set Autopilot `off` and count BenchKeeper as
   Chat_Available only once the answer or a later `config_option_update` confirms `off`.
3. THE Workshop_Allow_List SHALL hold exactly these actions: (a) writing a file whose real path, with `..` and links
   resolved, lies inside a Tool_Pack or Part_Pack folder that already exists, other than its `report.txt`,
   `part.stl`, `part_NOT_OK.stl`, `preview.html` and anything in its `history/`, or inside this repository's
   `catalogue/`, with the other refusals of app-01-studio Q12 (another drive or share, a Windows alternate data
   stream) (D13, N9); (b) running `<python> -m shapein3d.parts check <pack folder>`
   on one Tool_Pack or Part_Pack, or `<python> -m shapein3d.parts blocks`, matched exactly as app-01-studio Q13 and
   Q15 describe; (c) using a tool of the MCP server `fetch` or `Context7`; (d) using Kiro's built-in `web_fetch` for
   an `http` or `https` address, or `web_search`.
4. WHEN a Permission_Request is on the Workshop_Allow_List, THE Chat_Bridge SHALL answer it with the option of kind
   `allow_once`, and show one line of plain words saying what Kiro does.
5. IF a Permission_Request is not on the Workshop_Allow_List, lacks a field that the decision needs, or cannot be
   read, THEN THE Chat_Bridge SHALL refuse it with `reject_once` (or the outcome `cancelled` when there is none) and
   show what Kiro asked for and that BenchKeeper refused it.
6. THE Chat_Bridge SHALL decide a Permission_Request only from its structured fields (`_meta.kiro.consent` and
   `_meta.kiro.mcpTool.identity`), never from its title, description or annotations.
7. THE Chat_Bridge SHALL choose no option of kind `allow_always` or `reject_always`, send no consent to save, and
   start the Kiro_CLI without `--trust-all-tools` or `--trust-tools`.
8. WHERE the Kiro_CLI is not found, or BenchKeeper is Signed_Out or otherwise not Chat_Available, THE Workshop_Page
   SHALL copy each prepared message (Design it, Fix with Kiro, a typed message) to the clipboard in place of sending
   it, and THE Chat_Panel SHALL show the install command or `kiro-cli login` with the next step.
9. WHEN a Conversation starts and a Saved_Permission_Rule is found, THE Chat_Panel SHALL show the one line "Kiro has
   saved permission rules BenchKeeper can't see", and THE Chat_Bridge SHALL make BenchKeeper Chat_Available as
   usual.
10. WHEN BenchKeeper stops, THE Chat_Bridge SHALL send `session/cancel` for a running Turn, close the Chat_Process's
    standard input, wait up to 10 seconds, and then stop the Chat_Process and every program it started.
11. THE Server SHALL answer every chat route only for a POST request that passes the Host, Origin and token checks of
    Requirement 2.1.
12. THE BenchKeeper SHALL save no chat text to disk, and THE Workshop_Log SHALL record chat events without the messages'
    text.
13. WHEN a `config_option_update` shows Autopilot `on` after it was confirmed `off`, THE Chat_Bridge SHALL cancel a
    running Turn, set Autopilot `off` again, and count BenchKeeper as not Chat_Available until the change is
    confirmed.
14. IF a Permission_Request asks to write inside `my_apps/BenchKeeper/examples/`, to a BenchKeeper file outside a Tool_Pack
    or Part_Pack, or to a path inside `tools/` or `parts/` whose pack folder does not exist yet, THEN THE Chat_Bridge
    SHALL refuse it with `reject_once` as in 18.5 (D13, N9).
15. WHEN the Chat_Bridge allows a write inside `catalogue/`, THE BenchKeeper SHALL leave the checking of that entry to
    the existing hooks `.kiro/hooks/catalogue-entry-guard.json` and `.kiro/hooks/catalogue-entry-guard-created.json`,
    and THE Implementer SHALL leave those hooks unchanged (D13).

### Requirement 19: Offline tests

**User Story:** As the owner of the repository, I want offline tests of BenchKeeper, so that a change that breaks a
cost, the stock or a safety block is caught at once.

#### Acceptance Criteria

1. THE Workshop_Tests SHALL run from the repository root with `python -m pytest -q -p no:cacheprovider
   my_apps/BenchKeeper/tests`, with every network connection except to 127.0.0.1 blocked and every variable whose name
   ends in `_API_KEY` removed, with no sign-in and no credits, and finish within 120 seconds.
2. THE Workshop_Tests SHALL work on temporary folders, change no file in the repository, and have file names that
   start with `test_workshop_`.
3. THE Workshop_Tests SHALL check the cost maths of Requirement 14, including the "not set" and "can't be measured"
   cases, the rounding, a negative saving and the metamorphic property of 14.9.
4. THE Workshop_Tests SHALL show that a confirmed Reprint appends exactly one Print_Log line and adds its quantity to
   the stock, that a cancelled or failed Reprint changes neither, that a failing second write leaves both unchanged,
   that a Reprint with the Reason "broke" adds its quantity, that a quantity taking the stock above 10,000 is refused,
   that a Reprint waiting for "Printed?" when the Server stops records nothing, and that the Print_Log round-trips
   with formula-like values and values starting with `'` quoted and prefixed with `'`.
5. THE Workshop_Tests SHALL show that a Safety_Critical part is refused by every print route whatever its check result,
   that an unreadable `shelf.json` blocks every Part_Pack, that a Part_Pack folder with no Shelf_Entry is refused by
   every print route, and that a passing Part_Pack is refused by open-in-slicer and download outside a Reprint.
6. THE Workshop_Tests SHALL show that a failing, unchecked or out-of-date Pack is refused by every print route and
   shows its findings and Fix with Kiro.
7. THE Workshop_Tests SHALL show that saving the Setup_Checklist round-trips every value, refuses out-of-range values
   and keeps the other values unchanged.
8. THE Workshop_Tests SHALL run the Chat_Bridge against the Chat_Stand_In in place of the Kiro_CLI and show a
   streamed reply, Autopilot set `off` before Chat_Available, an allowed write in an existing Tool_Pack and an allowed
   write in `catalogue/` with `allow_once`, the refusals of a write outside the Packs and `catalogue/`, a write to a
   Pack's `report.txt` or `history/`, a write to `shelf.json` or the Print_Log, a write in `examples/`, a write that
   would create a new pack folder, a chained check command and another MCP server with `reject_once`, the copy fallback with no
   Kiro_CLI and when Signed_Out, and the Chat_Stand_In stopped when BenchKeeper stops.
9. THE Workshop_Tests SHALL show that the Server refuses a wrong Host, a wrong or missing Origin or token, path
   traversal and unknown files, listens on 127.0.0.1 port 8750 only, and that the Launcher exits with a non-zero code
   and tries no other port when 8750 is taken.
10. THE Workshop_Tests SHALL check that BenchKeeper's Python files, the tests included, import only the SDK names of
    Requirement 16.1 and nothing from `my_apps/MoldAndMagic/`.
11. THE Workshop_Tests SHALL check the Job_Message of Requirement 7.7 for any valid tool answers.
12. THE Workshop_Tests SHALL check that every Printer_List entry and every default density has its fields, positive
    values, an https source and a real date.
13. THE Workshop_Tests SHALL use the Chat_Stand_In for every chat test and never start the real Kiro_CLI (N10).
14. THE Workshop_Tests SHALL copy each of the two Example_Packs to a temporary folder, run the Check_Command on the
    copy offline, and find exit code 0 and a Report whose first line is `PASSES EVERY CHECK`; no other pack is
    re-checked by the Workshop_Tests.
15. THE Workshop_Tests SHALL show that every change and print route refuses an Example_Pack, that Make my own copy
    creates the next free Tool_Pack or Part_Pack with the three files, and that the Example_Shelf's entry is not
    Safety_Critical.
16. THE Workshop_Tests SHALL show that the automatic check of Requirement 9.2 runs once per design version and does not
    start while a check allowed by the Chat_Bridge runs for the same Pack.
17. THE Workshop_Tests SHALL show that a Fix with Kiro message from a Report too long for 2,000 characters is cut to
    whole finding lines, at most 2,000 characters, ending with `and <n> more findings in report.txt`.
18. THE Workshop_Tests SHALL show that a Print_Log line in another currency is left out of the Monthly_Saving and
    counted among the lines left out.

### Requirement 20: Quality gates, documents and commit

**User Story:** As the owner of the repository, I want BenchKeeper built with checks at each step and documented, so
that it breaks nothing and a new user can start it.

#### Acceptance Criteria

1. THE Implementer SHALL run every command as a background process with its output in a log file under `.venv\_logs\`
   that ends with the exit code, and read the log.
2. WHILE BenchKeeper is being built, THE Implementer SHALL run only the Workshop_Tests at each checkpoint.
3. WHEN the build is complete, THE Implementer SHALL run once, and find passing: the SDK suite
   (`python -m pytest -q` from `packages/shapein3d-sdk`, with `tests/test_docs.py`), `tests/test_packs.py`,
   `tests/test_catalogue.py`, the Workshop_Tests, ruff and compileall over `my_apps/BenchKeeper`, and `git diff --check`.
4. IF a gate fails, THEN THE Implementer SHALL fix the cause, never remove, skip or weaken a test, and commit nothing
   until every gate passes.
5. THE Implementer SHALL look up the three.js 0.160.0 and Python standard library documentation with Context7 before
   writing code that uses them, and read the material datasheets and printer pages with Fetch.
6. THE Implementer SHALL check the Workshop_Page in a browser: the Setup_Checklist, the Dashboard, a passing and a
   failing temporary Pack, both Example_Packs and Make my own copy, a Safety_Critical part, a Reprint, light and dark
   mode, and a window 360 px wide.
7. THE Implementer SHALL write `my_apps/BenchKeeper/README.md` with a Quick start: install as the root README says, start
   BenchKeeper, its address `http://127.0.0.1:8750/`, the Setup_Checklist, opening the example, making a tool (with
   the Test_Piece_Tip), adding a spare part, reprinting, `kiro-cli login` for chat, and the privacy statement of
   Requirement 17.5.
8. THE Implementer SHALL add a short "BenchKeeper (App 2)" section to the root `README.md`, listed in its Contents list,
   that says what BenchKeeper is for and links to `my_apps/BenchKeeper/README.md`, with every relative link and anchor
   resolving as `packages/shapein3d-sdk/tests/test_docs.py` checks.
9. WHEN every gate passes, THE Implementer SHALL stage files by name, check that no `.env` other than `.env.example`,
   no file under `.venv/` and no business or run-time file of D2 is staged, check that both Example_Packs and the
   Example_Shelf are staged, commit in one commit with the message
   `Add BenchKeeper (App 2)`, and ask the person before pushing.

### Requirement 21: Example packs

**User Story:** As a first-time user or someone giving a demo, I want to open a finished tool and a finished spare
part, so that I see what BenchKeeper makes before I make my own.

#### Acceptance Criteria

1. THE Implementer SHALL add two Example_Packs to `my_apps/BenchKeeper/examples/`: a drilling guide as
   `tools/TL1_<name>/` and a knob or a clip as `parts/PT1_<name>/`, each with `design.json`, `answers.json`,
   `notes.md`, `report.txt`, `part.stl` and `preview.html`, and the Example_Shelf (D14).
2. THE Implementer SHALL take every size of an Example_Pack in the order of `.kiro/steering/geometry-rules.md`, record
   each size's source in its `answers.json`, save a size read from an official spec page to `catalogue/` with its
   source, and record each reference's link and licence in its `notes.md`.
3. THE Implementer SHALL make each Example_Pack with the Check_Command exiting 0 on it, and SHALL commit the
   `report.txt`, `part.stl` and `preview.html` that this check wrote.
4. THE Example_Shelf SHALL hold one Shelf_Entry for the spare-part Example_Pack, with the Safety_Critical flag set to
   no, no Photo and no cost to buy.
5. WHEN the person clicks Open the example, THE Workshop_Page SHALL let the person choose the tool Example_Pack or the
   spare-part Example_Pack and open the chosen one in the Object_View, marked "Example (read-only)".
6. WHILE an Example_Pack is open, THE Object_View SHALL show its 3D view, size, volume, checks, findings and
   Cost_Estimate, and, for the spare part, the Example_Shelf's name and machine or place.
7. WHILE an Example_Pack is open, THE Object_View SHALL offer "Make my own copy" in place of Approve, Reprint, Open in
   slicer, Download STL, Design it and Fix with Kiro.
8. THE BenchKeeper SHALL write nothing inside `my_apps/BenchKeeper/examples/`, keep no History for an Example_Pack and run
   no Check_Command on one.
9. THE Object_View SHALL show an Example_Pack's state from its committed Report and its own `build_design` result,
   never from file times (git keeps none).
10. IF `build_design` fails on an Example_Pack, THEN THE Object_View SHALL show "This example no longer builds" with
    the reason.
11. WHEN the person clicks Make my own copy on the tool Example_Pack, THE BenchKeeper SHALL copy its `design.json`,
    `answers.json` and `notes.md` into the next free Tool_Pack folder, with one line in its `notes.md` naming the
    Example_Pack it came from.
12. WHEN the person clicks Make my own copy on the spare-part Example_Pack, THE BenchKeeper SHALL ask for the
    Shelf_Entry's fields as in Requirement 8.2, with the Example_Shelf's values offered and the Safety_Critical
    question unanswered, and copy the three files into the next free Part_Pack folder as in 21.11.
13. WHEN an Example_Pack is copied, THE BenchKeeper SHALL treat the copy as any other Pack, so that the copy is checked as
    in Requirement 9.2 before any print action is offered.
