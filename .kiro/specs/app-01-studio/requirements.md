# Requirements Document

## Introduction

Mold & Magic (App 1) lives in `my_apps/MoldAndMagic/`. It is for anyone who wants a printed part that fits a real item
and does not know CAD. The roles stay as in `.kiro/steering/product.md`:

- **Kiro is the brain.** The person talks to Kiro (`/design-interview`): in Mold & Magic's Chat_Panel while Mold & Magic
  is Chat_Available, and otherwise in Kiro's own chat, by copy and paste. Kiro writes and repairs each pack's
  `design.json`, runs the check through the `auto-check-design` hook and records the answers.
- **Mold & Magic is the window.** It shows, checks and prints what Kiro makes: it lists the packs, shows one in 3D with
  its check results, keeps every version, records the person's approval and opens a passing part in a slicer. While
  it is Chat_Available, it also carries the person's messages to Kiro through the Kiro_CLI and Kiro's replies back,
  and lets Kiro do only what the Permission_Allow_List allows.
- **The SDK is the geometry layer.** Mold & Magic uses only public names of `shapein3d.parts` and its public check
  command, and builds no geometry itself.

The change adds `my_apps/MoldAndMagic/` (`main.py` with the Chat_Bridge, one web page with the Chat_Panel, `Assets/`,
`tests/` with the Chat_Stand_In), `.kiro/hooks/start-studio.json`, `setup.bat` and `setup.sh`. It changes `README.md`
(a Quick start and a "Chat with Kiro" section), `.gitignore` and `.kiro/steering/design-interview.md` (Q2 to Q4). It
changes no SDK module, `shapein3d.parts` included. In a pack, Mold & Magic writes only `history/` and, on Approve,
`answers.json` and `notes.md`; `report.txt`, `part.stl`, `part_NOT_OK.stl` and `preview.html` stay the check
command's. What Kiro writes through the Chat_Panel is Kiro's work, and the Permission_Allow_List limits it.

Measured while writing this document (Windows, the repository's `.venv`): `load_design` takes about 0.01 s per pack,
`build_design` 8.8 s for OB1 and 3.0 s for OB2, and `check_design` 25.2 s and 22.6 s. So a change of state can show
within 2 seconds, while a new 3D view needs a few seconds more.

Measured on the Kiro_CLI on 2026-11-30 (`kiro-cli 3.7.1` at `%LOCALAPPDATA%\Kiro-Cli\kiro-cli.exe`, which is also the
`kiro-cli` on PATH). A probe started `kiro-cli acp --agent-engine v3` in the repository root, sent only `initialize`
and `session/new`, never `session/prompt`, and then closed it, so no credit was spent (logs:
`.venv\_logs\kiro_cli_version.log`, `kiro_cli_acp_help.log`, `acp_probe.log`):

- `initialize` answered after about 16 s and `session/new` about 5 s later, so chat is ready about 21 s after the
  Chat_Process starts. `initialize` listed two sign-in methods in `authMethods`; `session/new` succeeded, so this
  machine is signed in.
- Autopilot is a session option: the `configOptions` entry with `id` `autopilot` has `currentValue` `on` by default
  ("Agent executes tools without confirmation"); its other value, `off`, is named "Supervised" ("Agent asks for
  approval before file changes"). Kiro's V3 ACP page says that a client changes an option with
  `session/set_config_option`.
- With `"mcpServers": []` the session still loads the workspace's `.kiro/settings/mcp.json`: Context7 and fetch
  connecting, thingfinder disabled.
- The `session/new` answer lists the saved permission presets of the user and of this workspace under
  `_meta.kiro.presetStores`; both lists were empty.
- An `available_commands_update` lists `design-interview` (a manual steering file) as a command.
- `kiro-cli acp --help` lists `--trust-all-tools` and `--trust-tools` as v2-only flags; Kiro's V3 ACP page says V3
  rejects them.
- When the probe closed the Chat_Process's standard input, the process ended by itself 4.8 s later with code 0.
- Observed in two earlier runs on 2026-11-30, made before the probe above. Their logs are in `.venv\_logs\`:
  - `acp_signed_out.log` (16:50) is a run while signed out. `initialize` answered after 0.06 s and listed one sign-in
    method, `kiro-login` ("Run 'kiro-cli login' in a terminal, then reconnect to this agent."). `session/new` answered
    with the JSON-RPC error `` {"code": -32000, "message": "Authentication required. Not logged in. Set the
    KIRO_API_KEY environment variable or run `kiro-cli login` first. Then reconnect to start the Kiro agent."} ``,
    and the Chat_Process wrote "Not logged in. ..." to its standard error. The run stopped there and sent no prompt.
  - `acp_two_turns.log` (17:42, summarised in `acp_two_turns_summary.log`) is a signed-in run that sent two real
    `session/prompt` requests, so it spent credits at the time: 0.038 and 0.021 credits, 0.059 in all.
    `initialize` answered after 4.2 s and `session/new` 3.7 s later, so chat was ready about 8 s after the start.
  - In that run, a `session/prompt` takes its content in `prompt`: `{"sessionId": "<id>", "prompt": [{"type": "text",
    "text": "<message>"}]}`.
  - Each piece of a reply is a `session/update` whose `update` is `{"sessionUpdate": "agent_message_chunk",
    "content": {"type": "text", "text": "<text>"}, "_meta": {"kiro": {"executionId": ..., "turnId": ...,
    "replayId": ...}}}`.
  - The credits come in a `session/update` whose `update` is a `session_info_update` with `_meta.kiro.kind`
    `turn_completion`. Its `_meta.kiro.promptTurnSummaries` is a list of `{"unit": "credit", "unitPlural": "credits",
    "usage": <number>}`, beside `elapsedTime` (in ms), `status` (`success`), `turnId` and `requestIds`. It arrived
    before the `session/prompt` response, as did a `session_info_update` with `_meta.kiro.kind` `turn_end` and a
    `stopReason`. The response itself was `{"stopReason": "end_turn"}`.
  - The `session/new` answer holds `_meta.kiro.presetStores` as one entry per scope, each with its `file` and `read`
    (`{"ok": true, "presets": []}`): the user's `~\.kiro\settings\permissions.yaml` and, for this workspace, a
    `permissions.yaml` under `~\.kiro\workspace-roots\<id>\` (`~` is the person's home folder). Both files are outside
    the repository.
  - The second prompt asked what the first reply had been, and Kiro answered it: both Turns ran in one Conversation in
    one Chat_Process.
  - `_kiro/mcp/status` showed Context7 with `autoApprove`: `.kiro/settings/mcp.json` lists Context7's `query-docs`
    under `autoApprove`, so that tool runs without a permission request.
- Not yet observed, because each needs a real Turn that asks for an action: a real permission request (the
  `capability` and `resource` of its `_meta.kiro.consent` for writing a file and for running a command, and how a
  command's working folder is given), a Stop (`session/cancel`), and how a permission request names a tool of the
  fetch and Context7 MCP servers and Kiro's built-in `web_fetch` and `web_search`. Kiro's ACP pages
  (https://kiro.dev/docs/cli/acp/ and https://kiro.dev/docs/cli/v3/acp-migration/, read with Fetch on 2026-11-30)
  and the ACP specification (https://agentclientprotocol.com/protocol/prompt-turn) describe them:
  `session/request_permission` is a request from the agent whose `options[]` have the kinds `allow_once`,
  `allow_always`, `reject_once` and `reject_always`, with `_meta.kiro.consent` (`capability`, `resource`) and, for an
  MCP tool, the host-resolved `_meta.kiro.mcpTool.identity` (`serverName`, `toolName`); a turn ends only with the
  `session/prompt` response; `session/cancel` is a notification, pending permission requests are answered with the
  outcome `cancelled`, and the prompt then returns the stop reason `cancelled`. The design takes these from those
  pages, and the Live_Check confirms them (Q25, Requirement 23.9).
- Install commands, from Kiro's CLI page (https://kiro.dev/docs/cli/, read with Fetch on 2026-11-30): in Windows
  PowerShell `irm 'https://cli.kiro.dev/install.ps1' | iex`; on macOS and Linux
  `curl -fsSL https://cli.kiro.dev/install | bash`. Kiro's setup page (https://kiro.dev/docs/cli/setup/) gives
  `kiro-cli login` for sign-in failures.

Out of scope: new packs, any change to `shapein3d.parts`, and the unseen-request test of `.kiro/steering/testing.md`,
which is run before the project is submitted. Also out of scope: signing in to Kiro for the person, choosing Kiro's
model or mode, and showing an earlier chat again after a restart.

Known limits: versions saved while Mold & Magic is not running are not kept; "current" is decided from file times, so a
file restored with an older time can look out of date until it is checked again; the 3D view needs an internet
connection to load three.js. While Mold & Magic is Chat_Available, it knows from the Kiro_CLI whether the person is
signed in and whether Kiro is still answering; otherwise (no Kiro_CLI, Signed_Out, or chat not started) it cannot see
whether the person is signed in to Kiro or whether Kiro is waiting for an answer, and the person copies and pastes.
Chat needs the Kiro_CLI, a one-time `kiro-cli login` and an internet connection, takes about 8 to 21 s to start,
and spends Kiro credits on every message. A restart starts a fresh chat. The Permission_Allow_List governs only what
Kiro asks permission for in the Chat_Panel: what Kiro's own settings let it do without asking (for example reading
files in Supervised mode, a hook, or a Saved_Permission_Rule such as Context7's `autoApprove` entry; Q20), and what
the person does in Kiro's own window, are outside it. Kiro's `web_fetch` and `web_search` and the fetch MCP server
can reach any web address that Kiro chooses (Q24). If the Server is killed without its shutdown, the Chat_Process is
expected to end when its standard input closes, as the probe observed.

## Decisions

On 2026-11-30 the person accepted every proposed default of Q1 to Q8; each of these points states the decision. On
the same day the person asked for Kiro chat inside Mold & Magic (Requirements 25 to 31), and Q8 changed with it. Q9 to
Q23 were then proposed for details the chat request left open, and on 2026-11-30 the person decided them: Q15 and Q20
changed at the person's request, the others as proposed. The person's answers of the same day also added Q24 and
Q25.

- **Q1 Volume.** `shapein3d.parts` and the objects it returns give no volume: `Mesh3D` has `bounds`, which gives the
  size, but no volume. The person agreed that Mold & Magic may call `shapein3d.geometry.measure_mesh` on the meshes
  `build_design` returns, because that public SDK function only measures. It is the one SDK name outside
  `shapein3d.parts` that Mold & Magic imports.
- **Q2 Saved printer.** `my_printer.json` in the repository root, git-ignored (it describes this person's printer),
  and one line in stage 4 of `.kiro/steering/design-interview.md` that offers it as the default.
- **Q3 "I don't know" printer.** A 220 x 220 x 250 mm bed and a 0.4 mm nozzle. No file defines a default printer
  today: these are the values the person accepted as the default in the OB1 interview
  (`packs/OB1_galaxy_a36_case/answers.json`, stage 4). The Implementer writes them into stage 4 of
  `design-interview.md`, so that the interview and Mold & Magic use the same values.
- **Q4 Repair.** `/design-interview repair: ` asks for a part that mends or replaces a broken real item. A short
  Repair paragraph in `design-interview.md`: Kiro asks what broke, what it fits or attaches to, and the broken piece's
  sizes (measured, or from a photo next to a bank card), then follows the usual stages.
- **Q5 Browser at session start.** The Start_Hook opens the browser only when it starts Mold & Magic, not when the
  Mold & Magic is already running.
- **Q6 History in git.** `packs/*/history/` is git-ignored.
- **Q7 Where each value comes from.** The status line, the findings and the 9 checks come from `report.txt` (Kiro's
  check). The 3D view, the size and the volume come from `build_design`, run by Mold & Magic in the background and kept
  by the design's SHA-256. "Within 2 seconds" means that the change and the new state show within 2 s; the new 3D view
  follows when its build ends, with a spinner until then.
- **Q8 Kiro login.** Chat when available, copy and paste otherwise. Where the Kiro_CLI is found, a `session/new`
  that succeeds shows that the person is signed in, so the Welcome_Checklist ticks "log in to Kiro" by itself once the
  Mold & Magic is Chat_Available, and shows `kiro-cli login` while Signed_Out (Requirement 13.12). Where the Kiro_CLI is not
  found, Mold & Magic cannot see the sign-in state, so the person ticks that item (Requirement 13.4). Changed on
  2026-11-30 at the person's request.
- **Q9 When chat starts.** The Chat_Bridge starts the Chat_Process when the Server starts, also when the Start_Hook
  starts Mold & Magic, so that chat is ready about 8 to 21 s later; until then the buttons copy (Requirements 25.1 and
  28.4). Starting sends no `session/prompt`.
- **Q10 What closing Mold & Magic covers.** Ctrl+C, closing the console window, `main.py --stop`, and the Server ending
  after an error it catches. A killed Server or a power loss runs no shutdown; the Chat_Process is then expected to
  end when its standard input closes (Requirement 30).
- **Q11 New chat.** One "New chat" button, which reads "Start chat again" after chat fails or the person is
  Signed_Out, offered while no Turn runs; it ends the Chat_Process cleanly and starts a fresh one with a new
  Conversation (Requirement 30.6).
- **Q12 Matching a file write.** A write is allowed only when the file's real path, with `..` and links resolved, lies
  inside this repository's `packs/` or `catalogue/`. Also refused: a path on another drive or share, a Windows
  alternate data stream (a `:` after the drive), a file in a Pack's `history/` (Mold & Magic's History), and a Pack's
  `report.txt`, `part.stl`, `part_NOT_OK.stl` and `preview.html` (the Check_Command's files, so that a written Report
  can never fake a pass) (Requirement 27.3).
- **Q13 Matching the check command.** Allowed only when the whole command is `<python> -m shapein3d.parts check
  <folder>`, where `<python>` is `python`, `python3`, `python.exe` or the repository's `.venv` Python
  (`.venv\Scripts\python.exe` or `.venv/bin/python`, relative or absolute), `<folder>` is one Pack directly inside
  `packs/` (relative, or absolute after resolving), and the command has no other argument, no chaining (`&&`, `||`,
  `;`, `&`), no pipe, no redirection (`<`, `>`), no substitution (`` ` ``, `$(`, `%...%`) and no line break, and runs
  in the repository root (Requirement 27.3).
- **Q14 Reading files.** Reading files is not on the Permission_Allow_List, so a file-read Permission_Request is
  refused and shown (reading web pages is Q24). Kiro's V3 page describes Supervised mode as asking before file
  changes, so reads inside the repository are expected not to ask; the design and the Live_Check confirm it.
- **Q15 Listing the blocks.** `.kiro/steering/geometry-rules.md` asks Kiro to run `python -m shapein3d.parts blocks`
  before proposing pieces. The Blocks_Command is on the Permission_Allow_List because it only prints. It is allowed
  only when the whole command is `<python> -m shapein3d.parts blocks`, matched exactly like the Check_Command in Q13:
  the same `<python>` forms, no other argument, no chaining, no pipe, no redirection, no substitution and no line
  break, and run in the repository root (Requirement 27.3). Changed on 2026-11-30 at the person's request.
- **Q16 No credits reported.** When a Turn ends without a `turn_completion` whose `promptTurnSummaries` holds a
  `usage` in the unit `credit`, the Credits_Line reads "credits not reported" (Requirement 29.6).
- **Q17 Page reload during a reply.** The Server keeps the Conversation's messages in memory; a reloaded Studio_Page
  shows them, with the reply streamed so far, and goes on streaming (Requirement 30.5).
- **Q18 Chat text on disk.** Mold & Magic saves no chat text to disk; the Studio_Log records chat events and errors
  without the messages' text (Requirement 30.7).
- **Q19 How replies show.** Kiro's replies show as plain text with their line breaks; Markdown is not rendered
  (Requirement 25.11).
- **Q20 Saved permission rules.** Saved_Permission_Rules stay the person's own settings, and Mold & Magic refuses no
  chat because of them (Requirement 27.13), although such a rule can let Kiro act without asking Mold & Magic. When a Conversation starts
  and any Saved_Permission_Rule is found, the Chat_Panel shows one line: "Kiro has saved permission rules Mold & Magic
  can't see" (Requirement 27.9). Mold & Magic reads no file outside the repository (Requirement 2.8), so it finds the
  rules in two places: in the `session/new` answer, whose `_meta.kiro.presetStores` names each store's `file` (the
  user's and this workspace's `permissions.yaml`, both outside the repository), whether Kiro read it and its presets;
  and in Kiro's settings files inside this repository, such as the `autoApprove` lists of `.kiro/settings/mcp.json`.
  The design settles the exact files and fields and how an allow rule is told from another rule. Where Mold & Magic
  cannot tell whether such rules exist (the answer has no `presetStores`, or a store was not read), it shows nothing
  extra (Requirement 27.14). Today `.kiro/settings/mcp.json` auto-approves Context7's `query-docs`, so the line shows
  at every chat start in this repository. Changed on 2026-11-30 at the person's request.
- **Q21 Waiting times.** 120 s for the Chat_Process to answer `initialize`, `session/new` and the Autopilot change (8
  to 21 s measured); 30 s for the `session/prompt` response after `session/cancel`, after which the Chat_Process is
  ended; 10 s for the Chat_Process to end after its standard input closes (4.8 s measured) (Requirements 26.4, 29.4
  and 30.1).
- **Q22 Autopilot turned on.** When a `config_option_update` shows Autopilot `on`, the Chat_Bridge cancels any running
  Turn, sets Autopilot `off` again and counts chat as not available until the change is confirmed (Requirement 27.2).
- **Q23 Typing during a reply.** While a Turn runs, the Chat_Panel sends nothing new; the person presses Stop first.
  No message is queued or sent as steering (Requirement 28.6).
- **Q24 Reading the web.** Kiro's built-in `web_fetch` and `web_search` are on the Permission_Allow_List because they
  only read, and the size path (step 2 of "Sizes" in `.kiro/steering/geometry-rules.md`) needs official spec pages.
  Every write stays limited to the file writes of the Permission_Allow_List (Q12). The Chat_Bridge recognises these
  tools only from the request's structured fields (Requirement 27.5); the design names the fields, and the Live_Check
  confirms them (Requirement 27.3). Decided on 2026-11-30 at the person's request.
- **Q25 Live check.** On 2026-11-30 the person agreed that the Implementer runs the Live_Check once, after the build,
  and that it may spend a few Kiro credits (Requirements 23.8 and 23.9).

## Additions beyond the request

Each one avoids a dead end or a part wrongly shown as ready. On 2026-11-30 the person kept all of them.

- **A1** Check it now, for a pack whose design has had no report for 15 minutes (Requirement 7.5), so that Mold & Magic
  never says "Kiro is working…" forever.
- **A2** No Approve or slicer when the design changed twice before its report came (Requirement 9.3).
- **A3** An approval belongs to one version of the design (Requirement 10.6).
- **A4** A warning when the design was checked for another printer than the saved one (Requirement 6.7).
- **A5** `main.py --stop`, and `main.py` restarting itself with the repository's `.venv` Python (Requirements 1.7
  and 1.8).
- **A6** Old versions open in 3D from the history (Requirement 8.8).
- **A7** A printer that is not in the list can be typed in from its manual (Requirement 13.7).

## Glossary

- **Mold & Magic**: Mold & Magic, the app in `my_apps/MoldAndMagic/`: the Launcher, the Server and the Studio_Page.
- **Launcher**: `my_apps/MoldAndMagic/main.py`, the one program the person runs.
- **Server**: the local web server that the Launcher starts, written with the Python standard library.
- **Studio_Page**: the one web page that the Server serves, with three.js 0.160.0.
- **Studio_State**: `my_apps/MoldAndMagic/state.json`, git-ignored: the Welcome_Checklist's progress, the Pack opened last,
  the light or dark choice, the chosen Slicer and the running Server's port.
- **Studio_Log**: `.venv/_logs/studio.log`, where the details of errors go.
- **Pack**: a folder `packs/OB<n>_<name>/` directly inside `packs/`, where `<n>` is a number from 1 and `<name>` uses
  lowercase letters, digits and `_`.
- **Check_Command**: `python -m shapein3d.parts check <pack>`. It writes `report.txt`, `part.stl` (when the design
  passes) or `part_NOT_OK.stl` (built but failing) and `preview.html`, and exits with 0 (passes), 1 (fails) or 2
  (missing or invalid; no new report).
- **Blocks_Command**: `python -m shapein3d.parts blocks`, which prints the building blocks and rules and writes no
  file (Q15).
- **Report**: a Pack's `report.txt`. Its first line is `PASSES EVERY CHECK` or `FAILS: <n> findings`; each further
  line is one finding, `<rule>: <message>`, with its measured and required values when it has them.
- **Current_Report**: a Report whose file time is the same as or later than that of the Pack's `design.json`.
- **Pending**: the state of a Pack whose `design.json` loads and that has no Current_Report.
- **Kiro_Working**: Pending, with `design.json` changed less than 15 minutes ago. 15 minutes (900 s) is the longest
  one pack's check may take in `tests/test_packs.py`.
- **Not_Checked**: Pending, with `design.json` changed 15 minutes ago or more.
- **Version**: one content of a Pack's `design.json`, identified by the SHA-256 of its bytes and numbered 1, 2, 3, ...
  per Pack in the order Mold & Magic first sees it.
- **History**: a Pack's `history/` folder: a copy of every Version, with its result.
- **History_Keeper**: the part of the Server that records Versions and their results.
- **Rule**: one of the 9 entries of `shapein3d.parts.RULES`. A finding may also name `build`, `design` or `export`.
- **Print_Gate**: the condition under which Mold & Magic offers Approve, Open in slicer and Download STL (Requirement 9).
- **Objects_List**: the "My objects" view, with one card per Pack.
- **Object_View**: the view of one Pack.
- **Check_Panel**: the part of the Object_View that shows the 9 Rules.
- **Next_Step_Line**: the one line at the top of the Studio_Page that says what the person does next.
- **Notice**: a short message that shows for 8 seconds without blocking anything.
- **Copy_Helper**: the part of the Studio_Page that copies a message for Kiro's chat to the clipboard.
- **Slicer**: Bambu Studio, PrusaSlicer, OrcaSlicer or UltiMaker Cura.
- **Slicer_Finder**: the part of the Server that looks for an installed Slicer.
- **Welcome_Checklist**: the checklist shown on first start.
- **Printer_List**: `my_apps/MoldAndMagic/Assets/printers.json`: printers with their official bed size and nozzle.
- **Printer_File**: the person's chosen printer (Q2: `my_printer.json`).
- **Default_Printer**: the printer used for "I don't know" (Q3).
- **Start_Hook**: `.kiro/hooks/start-studio.json`, a SessionStart hook in the v1 format with a command action.
- **Setup_Script**: `setup.bat` (Windows) or `setup.sh` (macOS and Linux) in the repository root.
- **README**: the repository's root `README.md`.
- **Studio_Tests**: the offline tests in `my_apps/MoldAndMagic/tests/`.
- **Plain_Message**: words the person sees: everyday words that say what happened and what to do next, with no rule
  identifier, exception name, traceback, HTTP status code or raw JSON. A pack folder name such as
  `OB1_galaxy_a36_case` may appear.
- **Implementer**: Kiro, while it builds this spec.
- **Kiro_CLI**: Kiro's command-line program, `kiro-cli` (`kiro-cli.exe` on Windows), found as Requirement 26.1 says.
- **Chat_Process**: one running `kiro-cli acp --agent-engine v3` process that the Chat_Bridge started.
- **Chat_Bridge**: the part of the Server that starts the Chat_Process, speaks newline-delimited JSON-RPC 2.0 with it
  over its standard input and output, answers its Permission_Requests and passes messages between it and the
  Chat_Panel.
- **Chat_Panel**: the part of the Studio_Page where the person chats with Kiro.
- **Conversation**: the one Kiro session that `session/new` creates in a Chat_Process; it ends when that Chat_Process
  ends.
- **Turn**: one `session/prompt` request and everything the Chat_Process sends for it until its response.
- **Chat_Available**: the state in which the Kiro_CLI was found, the Chat_Process is running, `initialize` and
  `session/new` answered without error (which shows that the person is signed in) and Autopilot is confirmed `off`
  (Requirement 27.1). Saved_Permission_Rules do not change it (Q20).
- **Signed_Out**: the state in which the Chat_Process answers a request with the authentication-required error: a
  JSON-RPC error with code `-32000` whose message starts with "Authentication required" (as observed in
  `.venv\_logs\acp_signed_out.log`).
- **Permission_Request**: a `session/request_permission` request from the Chat_Process.
- **Permission_Allow_List**: the four kinds of action that the Chat_Bridge allows (Requirement 27.3): writing a file
  inside `packs/` or `catalogue/`, running the Check_Command or the Blocks_Command, using a tool of the MCP server
  fetch or Context7, and using Kiro's built-in `web_fetch` or `web_search`.
- **Saved_Permission_Rule**: a rule saved in Kiro's own settings that lets Kiro act without asking Mold & Magic: a
  preset listed under `_meta.kiro.presetStores` in the `session/new` answer, or an allow rule in Kiro's settings
  files inside this repository, such as an `autoApprove` entry of `.kiro/settings/mcp.json` (Q20).
- **Live_Check**: the one run of the Chat_Panel against the real Kiro_CLI, after the build, that the person agreed
  to on 2026-11-30 (Q25, Requirement 23.9).
- **Credits_Line**: the small text under a reply with the credits that its Turn spent.
- **Chat_Stand_In**: a small program in the Studio_Tests that speaks the same newline-delimited JSON-RPC 2.0 as the
  Chat_Process and is used in its place, so that no test signs in or spends credits.

## Wording

### The 9 checks

| Rule | Title in the Check_Panel | Short reason (Notices and finding labels) | Applies when |
|---|---|---|---|
| `sound_mesh` | One solid piece | not one solid piece | always |
| `fits_bed` | Fits your printer | too big for the printer | the design names a printer |
| `flat_base` | Sits flat on the bed | base too small to sit flat | always |
| `overhang` | Prints without support | needs support | always |
| `min_wall` | Walls thick enough | wall too thin | always |
| `hole_edge` | Holes stay inside the part | a hole breaks through | a part has a hole or a slot |
| `no_collision` | Room for the real item | hits the real item | the design has a component |
| `joins` | Pieces fit together | pieces don't fit together | the design has a join |
| `strength` | Strong enough | an arm is too weak | a part has an arm |
| `build` | (status line only) | a part can't be built | |
| `design` | (status line only) | the design asks for an unknown check | |
| `export` | (status line only) | the file couldn't be saved | |

### The next step line

The Next_Step_Line is the line of the first row that matches, read from the top.

| Row | Where | Situation | Next_Step_Line |
|---|---|---|---|
| 1 | anywhere | The Welcome_Checklist is shown and not finished | Finish the welcome checklist |
| 2 | Objects_List | Make something new or Fix something broken was sent in the Chat_Panel or copied, and no new Pack has appeared since | While Chat_Available: Answer Kiro's questions in the chat panel. Otherwise: Paste it into Kiro's chat (Ctrl+V), then answer Kiro's questions |
| 3 | Objects_List | `packs/` holds no Pack | No objects yet: click Make something new |
| 4 | Objects_List | otherwise | Open an object, or click Make something new |
| 5 | Object_View | An old Version is shown | This is an old version: click Back to the current version |
| 6 | Object_View | The Pack has no `design.json` | Answer Kiro's question in the chat |
| 7 | Object_View | `design.json` does not load and changed less than 15 minutes ago | Kiro is fixing the design: wait a moment |
| 8 | Object_View | `design.json` does not load and changed earlier | Click Ask for a change and ask Kiro to fix it |
| 9 | Object_View | Kiro_Working | Kiro is working… wait for the check |
| 10 | Object_View | Not_Checked, or the result may be for an earlier version (Requirement 9.3) | Click Check it now |
| 11 | Object_View | The check fails and `notes.md` counts 8 or more failed checks in a row | Kiro needs your decision: read its message in the chat |
| 12 | Object_View | The check fails and the Report was written less than 15 minutes ago | Kiro is fixing it: the next version appears here by itself |
| 13 | Object_View | The check fails and the Report was written earlier | Click Ask for a change and tell Kiro what to fix |
| 14 | Object_View | The check passes and the current Version is not approved | Look at your part and approve it |
| 15 | Object_View | The check passes, the Version is approved and a Slicer is found | Open it in your slicer to print |
| 16 | Object_View | The check passes, the Version is approved and no Slicer is found | Download the STL and open it in your slicer to print |

Two situations have no row of their own. The person confirmed their wording on 2026-11-30:

- **The 3D build failed but the Report is readable.** The Next_Step_Line comes from the Report as usual: the line of
  the first of rows 11 to 16 that matches. The build failure shows as a Notice, not as the next step.
- **The Report cannot be read, or its first line has neither of its two forms (Requirement 5.9), though
  `design.json` loads.** The Next_Step_Line is "Click Check it now" (row 10's line), since that is the action offered.

## Requirements

### Requirement 1: Start Mold & Magic

**User Story:** As the person, I want one command that opens Mold & Magic, so that I never end up with two copies or a
blank browser.

#### Acceptance Criteria

1. WHEN the Launcher starts and no Mold & Magic for this repository is running, THE Launcher SHALL start the Server and open
   the Studio_Page in the default browser within 10 seconds.
2. WHEN the Launcher starts and a Mold & Magic for this repository is already running, THE Launcher SHALL open that Mold & Magic's
   page in the browser and exit with code 0 without starting a second Server.
3. THE Server SHALL listen on 127.0.0.1 only, on a fixed default port.
4. IF the default port is in use by another program, THEN THE Launcher SHALL use the first free port among the 10
   ports after it and record it in the Studio_State.
5. WHILE the Launcher runs in a console window, THE Launcher SHALL print only Plain_Messages there: Mold & Magic's
   address and how to stop it.
6. WHEN the person presses Ctrl+C or closes the console window, THE Launcher SHALL stop the Server with a one-line
   Plain_Message and no traceback.
7. WHEN the Launcher is run with `--stop`, THE Launcher SHALL stop the running Mold & Magic and exit with code 0 (A5).
8. IF the Launcher runs with a Python that cannot import `shapein3d.parts` and the repository's `.venv` Python exists,
   THEN THE Launcher SHALL restart itself with the `.venv` Python (A5).
9. IF the Launcher runs with a Python that cannot import `shapein3d.parts` and the repository has no `.venv` Python,
   THEN THE Launcher SHALL print one Plain_Message that says to run the Setup_Script, and exit with a non-zero code.
10. WHERE the Launcher is started with `--background`, THE Launcher SHALL start the Server as a separate background
    process without a console window and return within 10 seconds.
11. WHEN the Studio_Page opens and the Pack opened last still exists, THE Studio_Page SHALL reopen that Pack's
    Object_View, and otherwise show the Objects_List.

### Requirement 2: Keep the local server safe

**User Story:** As the person, I want Mold & Magic to answer only my own browser on my own computer, so that no web page
or other computer can approve a part, read my files or start a program.

#### Acceptance Criteria

1. THE Server SHALL answer a request only when its Host header is `127.0.0.1:<port>` or `localhost:<port>`, and refuse
   any other request with a short plain text (protection against DNS rebinding).
2. THE Server SHALL make a change (approve, run a check, open a Slicer, save the printer or a setting, send a chat
   message, stop a Turn, start a new chat) only for a POST request whose Origin header is Mold & Magic's own address
   and which carries the secret token that the Server writes into the Studio_Page at each start.
3. THE Server SHALL send no cross-origin permission headers, and SHALL send headers that stop other sites from showing
   the Studio_Page in a frame and that allow scripts only from Mold & Magic itself and `https://cdn.jsdelivr.net`.
4. WHEN a request names a Pack, THE Server SHALL accept the name only if it is a Pack name and the folder's real path,
   with links resolved, is directly inside `packs/`.
5. THE Server SHALL serve only the Studio_Page, the files in `Assets/`, its own data answers and, while the Print_Gate
   holds, the Pack's `part.stl`.
6. IF a request asks for any other path, including `..`, an absolute path, a backslash or an encoded form of these,
   THEN THE Server SHALL refuse it with a Plain_Message.
7. THE Server SHALL refuse a request body larger than 64 KB, and read at most 1 MB of a Pack's `report.txt`,
   `answers.json` or `notes.md`.
8. THE Server SHALL read files only inside the repository, and THE Slicer_Finder SHALL only check whether its listed
   programs exist.
9. THE Studio_Page SHALL insert text from pack files (names, answers, findings) and from the Chat_Process (Kiro's
   replies, the actions Kiro asks for) as plain text, so that markup in a file or a reply never runs.
10. THE Mold & Magic SHALL treat every value from a file, a request or the Chat_Process as data, and evaluate, execute or
    import none of them.
11. THE Server SHALL answer every chat route (the chat state, the reply stream, sending a message, Stop and New chat)
    only for a POST request that passes the Host check of 2.1, whose Origin header is Mold & Magic's own address and
    which carries the secret token of 2.2, and refuse any other with a short plain text.

### Requirement 3: My objects

**User Story:** As the person, I want to see all my objects at a glance, so that I can open any of them with one click.

#### Acceptance Criteria

1. THE Objects_List SHALL show one card per Pack, highest OB number first, each with the object's name, its state and
   the date of its Report in the person's own date format.
2. THE Objects_List SHALL show as a card's name the `object` text of the Pack's `answers.json` when it has one, and
   otherwise the folder name with `_` shown as spaces, with the folder name in small text below it.
3. THE Objects_List SHALL show one state per card: "PASSES" or "FAILS: <n>" (from a Current_Report), "Kiro is
   working…" (Kiro_Working), "Not checked yet" (Not_Checked), "No design yet" (no `design.json`) or
   "Can't be read" (`design.json` does not load), plus "Approved" when the current Version is approved
   (Requirement 10.6).
4. WHEN the person clicks a card, THE Studio_Page SHALL open that Pack's Object_View.
5. WHEN a Pack is added or removed, or a Pack's `design.json` or Report changes, THE Objects_List SHALL show the change
   within 2 seconds.
6. IF `packs/` holds no Pack, THEN THE Objects_List SHALL show "No objects yet: click Make something new".
7. IF `packs/` holds a folder whose name is not a Pack name, THEN THE Objects_List SHALL say in one Plain_Message that
   Mold & Magic skips that folder and that Kiro can rename it.
8. WHEN the person clicks Try an example, THE Studio_Page SHALL open the Object_View of `OB1_galaxy_a36_case`.
9. IF `packs/OB1_galaxy_a36_case/` is missing, THEN THE Studio_Page SHALL say in a Plain_Message that the example is not
   in this copy of the repository.

### Requirement 4: The 3D view

**User Story:** As the person, I want to turn my part around and see the real item inside it, so that I can judge
whether it looks right.

#### Acceptance Criteria

1. THE Object_View SHALL show the Pack in 3D with three.js 0.160.0 from `https://cdn.jsdelivr.net/npm/three@0.160.0/`,
   loaded through an import map (`three` to `build/three.module.js`, `three/addons/` to `examples/jsm/`), as
   `preview.html` does.
2. THE Object_View SHALL show each part in the colour that `preview.html` gives it (`#4c78a8`, `#f58518`, `#b279a2`,
   `#e45756`, `#eeca3b`, `#9d755d`, `#ff9da6`, `#bab0ac`, by the part's position in the design) and each component (a
   real item) see-through green (`#22c55e`, opacity 0.3), with +Z up and a 10 mm grid on the bed.
3. WHEN the person drags in the 3D view, THE Object_View SHALL turn the object.
4. WHEN the person scrolls in the 3D view, THE Object_View SHALL zoom.
5. THE Server SHALL send the 3D view the vertices and triangles, in mm, of each part and each component that
   `build_design` returns for the Pack's current `design.json`.
6. THE Server SHALL run `build_design` in the background, apart from the requests, and keep each result by the
   design's SHA-256, so that a Version already built shows without being built again.
7. WHILE a Version's meshes are being built, THE Object_View SHALL show the previous Version, if there is one, with a
   spinner and "Updating the 3D view…".
8. IF a part is not built, THEN THE Object_View SHALL name the part with its problem's plain text and show the other
   parts.
9. IF three.js cannot be loaded, THEN THE Object_View SHALL say "The 3D view needs an internet connection to load;
   everything else works" and show everything else.
10. IF a build fails, stops abnormally or takes longer than 15 minutes, THEN THE Mold & Magic SHALL stop that build, keep
    running and show a Plain_Message in place of the 3D view.

### Requirement 5: Status, size and volume

**User Story:** As the person, I want to read in plain words whether my part passes, how big it is and how much
material it holds, so that I know whether it is ready.

#### Acceptance Criteria

1. WHEN the Pack has a Current_Report, THE Object_View SHALL show its first line as the status line ("PASSES EVERY
   CHECK" or "FAILS: <n> findings"), and below it each finding in the Report's words, with its measured and required
   values, labelled with its short reason from the Wording table.
2. WHILE the Pack is Kiro_Working, THE Object_View SHALL show "Kiro is working…" with a spinner as the status line, and
   the last Report's findings greyed under "Result of the previous version".
3. WHILE the Pack is Not_Checked, THE Object_View SHALL show "Not checked yet" as the status line, and the last
   Report's findings greyed under "Result of the previous version".
4. THE Object_View SHALL show the object's size as length x width x height in mm, to 0.1 mm, from the bounds of the
   built parts as placed in the design, and each part's size when there is more than one part.
5. THE Object_View SHALL show the volume of each part and of all parts together in cm³, to 0.1 cm³ (Q1).
6. IF a part's volume cannot be measured, THEN THE Object_View SHALL say so in plain words in place of that volume.
7. IF the Pack's `design.json` does not load, THEN THE Object_View SHALL show "This design can't be read" with the
   plain text of each problem that `DesignError` lists.
8. IF the Pack has no `design.json`, THEN THE Object_View SHALL show "No design yet: Kiro is still asking questions".
9. IF the Report cannot be read or its first line has neither of its two forms, THEN THE Object_View SHALL say so in a
   Plain_Message and offer Check it now.

### Requirement 6: The 9 checks

**User Story:** As the person, I want to see each check as a tick or a cross with one line of reason, so that I can
tell what is good and what Kiro still has to fix.

#### Acceptance Criteria

1. THE Check_Panel SHALL list the 9 Rules in the order of `shapein3d.parts.RULES`, read from `RULES` when the Server
   starts, each with its title from the Wording table, a mark (a tick, a cross or a grey dash) and a one-line reason.
2. IF `RULES` holds a rule that has no title in the Wording table, THEN THE Check_Panel SHALL show that rule with the
   description that `RULES` gives it.
3. WHEN the Current_Report has a finding of a Rule, THE Check_Panel SHALL show a cross with the first finding's
   measured and required values in plain words (its message when it has no values), "and <n> more" when there are
   more, and every finding of that Rule under Details.
4. WHEN the Current_Report has no finding of a Rule and the Rule applies to the design (Wording table), THE
   Check_Panel SHALL show a tick with a one-line plain reason.
5. WHEN a Rule other than `fits_bed` does not apply to the design, THE Check_Panel SHALL show a grey dash with "Not
   needed here" and why, for example "no holes or slots".
6. WHEN the design names no printer, THE Check_Panel SHALL show `fits_bed` as a grey dash with "Not checked: the design
   names no printer" and the next step "Tell Kiro your printer".
7. WHERE a Printer_File exists and the design's printer bed or nozzle differs from it, THE Check_Panel SHALL say beside
   "Fits your printer" which printer the design was checked for, and suggest asking Kiro to check it for the saved
   printer (A4).
8. IF the Current_Report has a finding of rule `build`, THEN THE Check_Panel SHALL show each Rule without a finding as
   a grey dash with "Not checked: a part could not be built" in place of a tick.
9. WHILE the Pack is Pending, THE Check_Panel SHALL show the last Report's marks greyed.
10. THE Object_View SHALL show the findings of `build`, `design`, `export` and of any rule that is not in `RULES` under
    the status line.

### Requirement 7: Live refresh

**User Story:** As the person, I want Mold & Magic to follow Kiro's work by itself, so that I never have to press
refresh.

#### Acceptance Criteria

1. WHILE Mold & Magic runs, THE Server SHALL look at the `design.json` and the Report of every Pack at least once a
   second.
2. WHEN the `design.json` or the Report of the open Pack changes, THE Object_View SHALL show the new state, status line
   and Check_Panel within 2 seconds, with no click.
3. WHILE the open Pack is Kiro_Working, THE Object_View SHALL show "Kiro is working…" and hide Approve, Open in slicer
   and Download STL.
4. WHILE the Report has been missing for less than 10 seconds after it was there (the Check_Command removes it before
   writing its results), THE Mold & Magic SHALL keep showing the previous state.
5. WHILE the open Pack is Not_Checked, THE Object_View SHALL offer Check it now (A1).
6. WHEN the person clicks Check it now, THE Server SHALL run the Check_Command on that Pack with Mold & Magic's own
   Python, as a background process started with an argument list and with its output in a log under `.venv/_logs/`,
   and THE Object_View SHALL show "Checking…" until it ends.
7. THE Server SHALL run at most one Check_Command per Pack at a time, and stop one that runs longer than 15 minutes
   with a Plain_Message.
8. IF a file cannot be read for a moment while it is being written, THEN THE Mold & Magic SHALL keep the last good view and
   read the file again at its next look.

### Requirement 8: History

**User Story:** As the person, I want every version that Kiro saves to be kept with its result, so that I can see what
failed and how it was fixed.

#### Acceptance Criteria

1. WHEN the History_Keeper sees a Pack's `design.json` whose content differs from the Pack's newest Version, THE
   History_Keeper SHALL copy its bytes into the Pack's History as the next Version within 2 seconds, with its number,
   the time it was seen and its SHA-256.
2. WHEN the History_Keeper sees a content equal to the Pack's newest Version, THE History_Keeper SHALL leave the
   History as it is.
3. WHEN the History_Keeper first sees a Pack that has a `design.json` and no History, THE History_Keeper SHALL record
   that `design.json` as Version 1.
4. WHEN a Current_Report appears before the next Version, THE History_Keeper SHALL record it as that Version's result:
   passes, or fails with its finding lines.
5. IF a Version does not load, THEN THE History_Keeper SHALL record "can't be read" with its problems as that
   Version's result.
6. IF a newer Version replaces a Version before any Current_Report appears, THEN THE History_Keeper SHALL record "not
   checked" as that Version's result.
7. THE Object_View SHALL list the Versions newest first, with their number, time and result, and say for each Version
   that follows a failing one which checks it fixed and which still fail.
8. WHEN the person clicks an old Version, THE Object_View SHALL show it in 3D, with its findings, under "Old version
   <n>: not the current design", and without Approve, Open in slicer or Download STL (A6).
9. THE History_Keeper SHALL only add to the History, and leave every Version copy and result it wrote unchanged.
10. THE History_Keeper SHALL give every History file a name other than `design.json`, and THE Implementer SHALL list
    `packs/*/history/` in `.gitignore` (Q6).

### Requirement 9: The print gate

**User Story:** As the person, I want Approve and printing to appear only for a part that passed every check, so that
I never print a failing or out-of-date part.

#### Acceptance Criteria

1. THE Print_Gate SHALL hold for a Pack only when its `design.json` loads, it has a Current_Report whose first line is
   exactly `PASSES EVERY CHECK`, and its `part.stl` exists with a file time the same as or later than that of
   `design.json`.
2. WHILE the Print_Gate does not hold, THE Object_View SHALL hide Approve, Open in slicer and Download STL, and say why
   in one Plain_Message.
3. IF `design.json` changed more than once after the previous Report, THEN THE Print_Gate SHALL not hold for the next
   Report, and THE Object_View SHALL say "This result may be for an earlier version" and offer Check it now (A2).
4. WHEN a request to approve, open a Slicer or download arrives, THE Server SHALL decide the Print_Gate again itself,
   and refuse the request with a Plain_Message when it does not hold.
5. THE Mold & Magic SHALL offer `part_NOT_OK.stl` to no Slicer and for no download.

### Requirement 10: Approve

**User Story:** As the person, I want to approve a passing part with one click, so that my approval is recorded where
Kiro reads it.

#### Acceptance Criteria

1. WHEN the person clicks Approve while the Print_Gate holds, THE Mold & Magic SHALL add one entry at the end of the
   `answers` list of the Pack's `answers.json`: `{"stage": "checkpoint 2", "question": "Do you approve the checked
   part?", "answer": "Approved in Mold & Magic: version <n>, design <first 12 hex digits of its SHA-256>.",
   "source": "the person, Mold & Magic, <YYYY-MM-DD>"}`.
2. WHEN the person clicks Approve while the Print_Gate holds, THE Mold & Magic SHALL add the line `- <YYYY-MM-DD>: the person
   approved version <n> (design <12 hex digits>) in Mold & Magic; the check passed.` at the end of the section
   `## Approvals` of the Pack's `notes.md`, adding that section at the end of the file when it is missing.
3. THE Mold & Magic SHALL keep the exact text of every existing entry of `answers.json` and of every existing line of
   `notes.md`, keep the files' line endings, and write each file through a temporary file that is then moved into
   place.
4. THE Mold & Magic SHALL write both records or neither.
5. WHEN the person clicks Approve for a Version that is already approved, THE Mold & Magic SHALL leave both files unchanged
   and say that it is already approved.
6. THE Mold & Magic SHALL count the current Version as approved only when `answers.json` holds a checkpoint 2 approval that
   names the Version's 12 hex digits, or a checkpoint 2 approval without them (made outside Mold & Magic) while the
   current Version is the first Version the History_Keeper recorded for the Pack (A3).
7. IF `answers.json` or `notes.md` is missing, cannot be read, is not in its usual form, or changes while Mold & Magic
   writes, THEN THE Mold & Magic SHALL change neither file and show a Plain_Message with the next step.
8. WHEN the approval is recorded, THE Object_View SHALL show "Approved" with its date within 2 seconds.

### Requirement 11: Messages for Kiro's chat

**User Story:** As the person, I want Mold & Magic to send what I say to Kiro in its Chat_Panel, or prepare it for
pasting when chat is not available, so that I never have to retype it.

While Mold & Magic is Chat_Available, the three buttons send their message in the Chat_Panel (Requirement 28);
otherwise they copy, as this requirement says.

#### Acceptance Criteria

1. WHILE Mold & Magic is not Chat_Available, WHEN the person types a change in the Ask for a change box and clicks
   Copy, THE Copy_Helper SHALL copy `In packs/<pack>: <text>` to the clipboard.
2. IF the Ask for a change box is empty, THEN THE Studio_Page SHALL send or copy nothing and ask the person to type
   what to change.
3. THE Studio_Page SHALL accept up to 2,000 characters in the Ask for a change box.
4. WHILE Mold & Magic is not Chat_Available, WHEN the person clicks Make something new, THE Copy_Helper SHALL copy
   `/design-interview ` (with its trailing space).
5. WHILE Mold & Magic is not Chat_Available, WHEN the person clicks Fix something broken, THE Copy_Helper SHALL copy
   `/design-interview repair: ` (Q4).
6. WHEN a copy succeeds, THE Studio_Page SHALL show "Copied: now paste it into Kiro's chat (Ctrl+V)", with Cmd+V on a
   Mac, and a small picture from `Assets/` of where Kiro's chat is.
7. WHEN Make something new or Fix something broken is sent in the Chat_Panel (while Chat_Available) or copied
   (otherwise), THE Studio_Page SHALL also say what to type next: in the Chat_Panel's box once Kiro asks, or after
   the pasted words in Kiro's chat, for example "a holder for two AA batteries".
8. IF copying to the clipboard fails, THEN THE Studio_Page SHALL show the text, selected, in a box with "Copy this text
   by hand (Ctrl+C), then paste it into Kiro's chat".
9. THE Mold & Magic SHALL use its own drawing as the picture of where the chat is.

### Requirement 12: Open in slicer and Download STL

**User Story:** As the person, I want to send a passing part to my slicer with one click, so that I can print it.

#### Acceptance Criteria

1. THE Slicer_Finder SHALL look for each Slicer only at a fixed list of its usual install locations on Windows, macOS
   and Linux, each taken from the Slicer's official installer or documentation during the design.
2. WHEN the Print_Gate holds and one Slicer is found, THE Object_View SHALL offer "Open in <Slicer>".
3. WHEN the Print_Gate holds and more than one Slicer is found, THE Object_View SHALL let the person choose one, and
   THE Mold & Magic SHALL remember the choice in the Studio_State.
4. WHEN the person clicks Open in <Slicer>, THE Server SHALL start that Slicer's program from its found path, with an
   argument list and no shell, and with the absolute path of the Pack's `part.stl` as its only file, and THE
   Object_View SHALL show "Opening in <Slicer>…".
5. IF the Slicer cannot be started, THEN THE Object_View SHALL show a Plain_Message and offer Download STL.
6. WHILE the Print_Gate holds, THE Object_View SHALL offer Download STL, which saves the Pack's `part.stl` as
   `<pack>.stl`.
7. IF no Slicer is found, THEN THE Object_View SHALL show "No slicer found on this computer", Download STL, and a link
   to the official download page of a free Slicer.

### Requirement 13: Welcome checklist and printer

**User Story:** As a first-time user, I want a short checklist, so that I know everything is ready and Kiro knows my
printer.

#### Acceptance Criteria

1. WHEN the Studio_Page opens and the Welcome_Checklist is neither finished nor skipped, THE Studio_Page SHALL show it
   with 4 items: design engine ready, Mold & Magic running, log in to Kiro, and your printer.
2. THE Welcome_Checklist SHALL tick "design engine ready" only when the Server built a small built-in design with a cut
   through `build_design` without a problem, and otherwise say to run the Setup_Script and restart Mold & Magic.
3. THE Welcome_Checklist SHALL tick "Mold & Magic running" once the Studio_Page has loaded its data from the Server.
4. WHERE the Kiro_CLI is not found, THE Welcome_Checklist SHALL show "log in to Kiro" as a box that the person ticks
   after signing in to Kiro and opening this folder (Q8).
5. THE Welcome_Checklist SHALL offer under "your printer" every printer of the Printer_List, "My printer is not in the
   list" and "I don't know".
6. WHEN the person picks a printer from the list, THE Mold & Magic SHALL save the Printer_File with the printer's maker and
   model, `bed` as [x, y, z] in mm, `nozzle` in mm, its source and the date.
7. WHEN the person picks "My printer is not in the list", THE Mold & Magic SHALL ask for its bed size and nozzle from the
   printer's manual (each bed side 50 to 1000 mm, the nozzle 0.1 to 2.0 mm) and save them with the source "the
   person" (A7).
8. WHEN the person picks "I don't know", THE Mold & Magic SHALL save the Default_Printer with the source "the design
   interview's default" (Q3).
9. THE Mold & Magic SHALL write the Printer_File with the field names of a design's `printer` (`bed`, `nozzle`), so that
   Kiro can copy them into a design.
10. THE Printer_List SHALL hold at least 6 printers from at least 2 makers, each with its bed size and nozzle read
    from the maker's official spec page with Fetch, that page's https URL and the date it was read, and leave out a
    printer whose page does not state them. Changed on 2026-12-01 at the person's decision from "at least 3 makers":
    other makers are covered by typing a printer in from its manual and by the "I don't know" defaults.
11. THE Studio_Page SHALL let the person reopen the Welcome_Checklist at any time to change the printer.
12. WHERE the Kiro_CLI is found, THE Welcome_Checklist SHALL tick "log in to Kiro" by itself once Mold & Magic is
    Chat_Available, show `kiro-cli login` and Start chat again while Signed_Out, and otherwise show the Chat_Panel's
    reason why chat is not available (Q8).

### Requirement 14: The next step line

**User Story:** As the person, I want one line that always says what to do next, so that I am never stuck.

#### Acceptance Criteria

1. THE Studio_Page SHALL always show one Next_Step_Line at the top: the line of the first matching row of the next
   step table (Wording).
2. WHEN the situation changes, THE Studio_Page SHALL show the new Next_Step_Line within 2 seconds.

### Requirement 15: Notices

**User Story:** As the person, I want a gentle message when Kiro saves a new version, so that nothing changes without
my noticing.

#### Acceptance Criteria

1. WHEN a new Current_Report appears for the open Pack and it passes, THE Studio_Page SHALL show the Notice "New
   version: passes every check".
2. WHEN a new Current_Report appears for the open Pack and it fails while `notes.md` counts fewer than 8 failed checks
   in a row (or has no count), THE Studio_Page SHALL show the Notice "Kiro is fixing: <short reason>", with the short reason of its
   first finding (Wording table), for example "Kiro is fixing: wall too thin".
3. WHEN a new Current_Report appears for the open Pack and it fails while `notes.md` counts 8 or more failed checks in
   a row, THE Studio_Page SHALL show the Notice "Kiro needs your decision: <short reason>".
4. WHEN a new Pack appears, or a Pack that is not open gets a new Current_Report, THE Studio_Page SHALL show a Notice
   that names the object, with an Open button.
5. THE Studio_Page SHALL remove a Notice after 8 seconds or when it is clicked, place it so that it covers no button,
   and announce it politely to screen readers.

### Requirement 16: Plain words, empty and loading states

**User Story:** As the person, I want every message in plain words with a next step and no blank screens, so that I
always know what is happening.

#### Acceptance Criteria

1. THE Mold & Magic SHALL show the person only Plain_Messages, in the Studio_Page and in its console window, apart from
   Kiro's own replies in the Chat_Panel, and write the details of each error to the Studio_Log.
2. IF anything unexpected fails while the Server handles a request, THEN THE Server SHALL answer with a Plain_Message,
   write the details to the Studio_Log and keep running.
3. WHILE the Studio_Page loads the Objects_List, an Object_View or the 3D view, THE Studio_Page SHALL show a spinner
   with what it is loading.
4. THE Studio_Page SHALL put words in every empty list or view: what it is waiting for and what to do.
5. IF the Server stops answering, THEN THE Studio_Page SHALL say "Mold & Magic has stopped: start it again with
   <command>" and reconnect by itself once the Server answers again.

### Requirement 17: Look and feel

**User Story:** As the person, I want a clean, calm window that works on any screen, so that Mold & Magic is easy to
use.

#### Acceptance Criteria

1. THE Studio_Page SHALL use one font family, the system's own interface font (nothing is downloaded), and one accent
   colour for buttons, links and focus, with green and red kept for ticks and crosses.
2. THE Studio_Page SHALL make every button at least 44 px high, with words on it.
3. THE Studio_Page SHALL show every control without horizontal scrolling at window widths from 360 px to 3840 px, and
   resize the 3D view with the window.
4. THE Studio_Page SHALL follow the system's light or dark setting, offer a switch that the Studio_State remembers,
   and keep a text contrast of at least 4.5:1 in both.
5. THE Studio_Page SHALL let every button be reached and pressed with the keyboard, with a visible focus.

### Requirement 18: Start with Kiro

**User Story:** As the person, I want Mold & Magic to start when I open Kiro, so that I never have to start it myself.

#### Acceptance Criteria

1. THE Start_Hook SHALL be one file, `.kiro/hooks/start-studio.json`, in the v1 format, with the trigger SessionStart,
   a command action and a timeout of at most 15 seconds.
2. WHEN a Kiro session starts and no Mold & Magic for this repository is running, THE Start_Hook SHALL start Mold & Magic as a
   detached background process (Requirement 1.10) and return within 10 seconds, on Windows, macOS and Linux.
3. WHERE one command cannot serve every system, THE Start_Hook SHALL hold one entry per system, and an entry for
   another system SHALL end at once with no effect.
4. WHEN the Start_Hook starts Mold & Magic, THE Launcher SHALL open the Studio_Page in the browser (Q5).
5. WHEN a Kiro session starts and Mold & Magic is already running, THE Start_Hook SHALL leave it running and open
   nothing.
6. WHEN Mold & Magic is running at the end of the Start_Hook's command, THE Start_Hook SHALL print one line with the
   Mold & Magic's address, which Kiro receives.
7. IF the Setup_Script has not been run or Mold & Magic cannot start, THEN THE Start_Hook SHALL end within 10 seconds
   without blocking the session.
8. THE Start_Hook SHALL run without reading any input.

### Requirement 19: Setup scripts

**User Story:** As a first-time user, I want one script that installs everything, so that I can start without knowing
Python.

#### Acceptance Criteria

1. WHEN the person runs a Setup_Script from any folder, THE Setup_Script SHALL work in the repository that holds it.
2. IF no Python 3.12 or later is found, THEN THE Setup_Script SHALL print one line that names where to get it
   (`https://www.python.org/downloads/`) and stop with a non-zero exit code.
3. THE Setup_Script SHALL create `.venv` when it has no Python (and reuse it otherwise), and install
   `packages/shapein3d-sdk[geometry-mesh]` in editable mode, with pip's output in `.venv/_logs/setup.log`.
4. THE Setup_Script SHALL check that the design engine works, with the same check as Requirement 13.2.
5. THE Setup_Script SHALL check whether uv (`uvx`, for the Fetch server) and Node.js (`npx`, for Context7 and
   thingfinder) are installed, and name the official install page of each one that is missing.
6. THE Setup_Script SHALL end with one line that tells the person what to do next.
7. WHEN a Setup_Script runs on a working installation, THE Setup_Script SHALL leave it working and end with the same
   next-step line.
8. THE Setup_Script SHALL need no administrator rights, and change no file outside the repository other than pip's
   own cache.

### Requirement 20: README, steering and git-ignore

**User Story:** As a new user, I want a short Quick start, so that I know the first three things to do.

#### Acceptance Criteria

1. THE README SHALL have a short "Quick start" section, listed in its Contents list, that says: run the Setup_Script,
   open the folder in Kiro (Mold & Magic opens by itself), click Make something new (with chat it goes to Kiro in the
   Chat_Panel; otherwise paste it into Kiro's chat), answer Kiro's questions, approve the part and open it in the
   slicer; and how to start Mold & Magic by hand.
2. THE README SHALL keep every relative link and anchor resolving, as `packages/shapein3d-sdk/tests/test_docs.py`
   checks.
3. THE Implementer SHALL add to `.kiro/steering/design-interview.md` one line in stage 4 about the Printer_File and the
   Default_Printer (Q2, Q3) and one short Repair paragraph (Q4), and change nothing else in it.
4. THE Implementer SHALL list Mold & Magic's local files in `.gitignore`: `packs/*/history/`, the Printer_File and the
   Studio_State.
5. THE README SHALL have a short "Chat with Kiro" section, listed in its Contents list, that says: sign in once with
   `kiro-cli login`, with the install commands of Requirement 26.2 when the Kiro_CLI is missing; every message spends
   Kiro credits, shown in small text under each reply; what Mold & Magic lets Kiro do (the Permission_Allow_List); and
   that without chat the copy buttons still work, with Kiro's own chat.

### Requirement 21: What Mold & Magic uses and writes

**User Story:** As the owner of the repository, I want Mold & Magic to stay inside its limits, so that the SDK, the
packs and the hooks keep working as they do.

#### Acceptance Criteria

1. THE Mold & Magic SHALL import from the SDK only the public names of `shapein3d.parts` (its `__all__`) and, per Q1,
   `shapein3d.geometry.measure_mesh`, and no module whose name starts with `_`.
2. THE Mold & Magic SHALL take its meshes from `build_design` and its checks from the Check_Command, and build no geometry
   itself.
3. THE Mold & Magic SHALL need only the Python 3.12 standard library and the SDK installed with `geometry-mesh`.
4. THE Mold & Magic's own code SHALL open no network connection other than its 127.0.0.1 Server and need no API key; only
   the browser loads three.js from cdn.jsdelivr.net, and only the Kiro_CLI that the Chat_Bridge starts connects to
   Kiro's service, with the person's `kiro-cli login`.
5. THE Mold & Magic SHALL write only History files, the Studio_State, the Printer_File, the Studio_Log, the Check_Command's
   logs under `.venv/_logs/` and, on Approve, the Pack's `answers.json` and `notes.md`; what Kiro writes through the
   Chat_Panel is Kiro's, and the Permission_Allow_List limits it (Requirement 27).
6. THE Mold & Magic SHALL leave `design.json` to Kiro, and `report.txt`, `part.stl`, `part_NOT_OK.stl` and `preview.html`
   to the Check_Command, which Mold & Magic runs only when the person clicks Check it now and Kiro runs only through the
   Permission_Allow_List.
7. THE Mold & Magic SHALL write nothing inside `catalogue/`, `packages/` or `.kiro/`.
8. THE Implementer SHALL leave every file under `packages/shapein3d-sdk/` unchanged.
9. THE Implementer SHALL name no AI vendor, model or coding assistant in Mold & Magic's code, comments, documents and
   specs or in the commit message; only Kiro, the Kiro_CLI, the MCP servers of `tech.md` and the Slicers are named.
10. THE Implementer SHALL lay out `my_apps/MoldAndMagic/` as `.kiro/steering/structure.md` describes an app: `main.py` (the
    one program the person runs, with any helper modules beside it), one web page, `Assets/` and `tests/`, plus the
    git-ignored Studio_State.
11. THE Mold & Magic SHALL start the Kiro_CLI only from the two locations of Requirement 26.1, as a child process with the
    argument list `acp --agent-engine v3`, no shell and the repository root as its working folder, and start no other
    program for the chat.

### Requirement 22: Offline tests

**User Story:** As the owner of the repository, I want offline tests of Mold & Magic, so that a change that breaks it is
caught at once.

#### Acceptance Criteria

1. THE Studio_Tests SHALL run from the repository root with `python -m pytest -q -p no:cacheprovider my_apps/MoldAndMagic`,
   with every network connection except to 127.0.0.1 blocked and every variable whose name ends in `_API_KEY`
   removed, and finish within 120 seconds.
2. THE Studio_Tests SHALL work on temporary copies and change no file in the repository, and their file names SHALL
   start with `test_studio_`, so that they never clash with other test files.
3. THE Studio_Tests SHALL show that the Server lists the Packs of a temporary `packs/` with the right state and date.
4. THE Studio_Tests SHALL show that the Server serves an object's data (its state, findings, the 9 checks with "Not
   needed here", size, volume and meshes) for a small passing design and a small failing one.
5. THE Studio_Tests SHALL show that Approve adds exactly one record to `answers.json` and to `notes.md` and keeps the
   earlier text, that a second Approve adds nothing, and that nothing changes when the Print_Gate does not hold or
   `answers.json` is broken.
6. THE Studio_Tests SHALL show that the History_Keeper keeps one copy per new content and records each Version's
   result.
7. THE Studio_Tests SHALL show that the Slicer_Finder finds nothing on a computer with no Slicer (an empty temporary
   root), that Mold & Magic then offers Download STL and the free Slicer's link, and that a found Slicer is started with
   an argument list that holds only `part.stl` (with the start replaced by a stand-in).
8. THE Studio_Tests SHALL show that a broken Pack (no `design.json`, invalid JSON, a design with problems, an
   unreadable Report, a missing `answers.json`) gives a Plain_Message, that the Server keeps answering, and that no
   answer contains "Traceback".
9. THE Studio_Tests SHALL show that the Server refuses a wrong Host, a wrong or missing Origin or token, path traversal
   and unknown files, and listens on 127.0.0.1 only.
10. THE Studio_Tests SHALL check the Next_Step_Line for every row of the next step table, and every condition of the
    Print_Gate.
11. THE Studio_Tests SHALL show that every Printer_List entry has all its fields, positive sizes, an https source and a
    real date.
12. THE Studio_Tests SHALL check every path that Mold & Magic writes in the tests against the `matcher` of every hook in
    `.kiro/hooks/`, and fail when one matches.
13. THE Studio_Tests SHALL check that Mold & Magic's Python files import only the SDK names that Requirement 21.1 allows.
14. THE Studio_Tests SHALL include the chat tests of Requirement 31, under the conditions of 22.1 (every network
    connection except to 127.0.0.1 blocked, every variable whose name ends in `_API_KEY` removed, within the same 120
    seconds), with the Chat_Stand_In in place of the Kiro_CLI, so that no test signs in or spends credits.

### Requirement 23: Quality gates

**User Story:** As the owner of the repository, I want every existing check to keep passing, so that Mold & Magic breaks
nothing.

#### Acceptance Criteria

1. THE Implementer SHALL run every command of this requirement as a background process with its output in a log file
   under `.venv\_logs\` that ends with the exit code, and read the log.
2. THE Implementer SHALL run, before the change and after it, from `packages/shapein3d-sdk`:
   `python -W error::DeprecationWarning -m pytest -q -p no:cacheprovider`, `python scripts/check_types.py`,
   `python -W error scripts/determinism_report.py`, `python -m ruff check --config pyproject.toml . ../../examples`
   (with `../../my_apps/MoldAndMagic` added after the change) and
   `python -W error -m compileall -q src tests scripts benchmarks ../../examples` (likewise); and from the repository
   root `tests/test_packs.py`, `tests/test_catalogue.py` and `git diff --check`; and SHALL find every one passing.
3. THE Implementer SHALL find the Studio_Tests passing after the change.
4. THE Implementer SHALL look up the three.js 0.160.0 and Python standard library documentation with Context7 before
   writing code that uses them, and read the printers' and Slicers' official pages, Kiro's ACP pages and the ACP
   specification with Fetch.
5. THE Implementer SHALL check the Studio_Page in a browser: the Objects_List, the Object_Views of OB1 and OB2, a
   failing temporary Pack, light and dark mode, and a window 360 px wide.
6. THE Implementer SHALL run `setup.bat` on Windows in a fresh copy of the repository, and check `setup.sh` at least
   with `sh -n` when no macOS or Linux machine is at hand.
7. IF a gate fails, THEN THE Implementer SHALL fix the cause, never remove, skip or weaken a test, and commit nothing
   until every gate passes.
8. THE Implementer SHALL check the Chat_Panel in a browser with the Chat_Stand_In (a streamed reply, Stop, a refused
   action, Signed_Out, no Kiro_CLI and the Saved_Permission_Rule line), and with the real Kiro_CLI once, in the
   Live_Check of 23.9, which the person agreed to on 2026-11-30 (Q25).
9. WHEN every gate of 23.2 to 23.8 other than the Live_Check passes after the build, THE Implementer SHALL run the
   Live_Check once, as the last step before the commit of Requirement 24.4: start Mold & Magic with the real Kiro_CLI
   and, in one Conversation of a few messages that change no file, see a streamed reply with its Credits_Line, an
   allowed Permission_Request (the Blocks_Command), a refused one, a Stop, and a use of the fetch or Context7 MCP
   server and of `web_fetch` or `web_search`.
10. THE Implementer SHALL record in a log under `.venv\_logs\` what the Live_Check observed: each Permission_Request's
    structured fields and the Chat_Bridge's answer, the `session/cancel` and its `stopReason`, how the MCP tools and
    the built-in web tools are named, and the credits that each Turn spent.
11. IF the Live_Check leads to a change of code or tests, THEN THE Implementer SHALL run every gate of 23.2 to 23.8
    other than the Live_Check again and find every one passing before the commit, and run the Live_Check again only
    after the person agrees.
12. IF the Live_Check cannot run (the Kiro_CLI is missing, the person is Signed_Out or there is no internet
    connection), THEN THE Implementer SHALL tell the person what stopped it and ask before committing.

### Requirement 24: Report, commit and push

**User Story:** As the person, I want to know what was built and how to start it, and to have it pushed, so that it is
safe in the repository.

#### Acceptance Criteria

1. WHEN every gate passes, THE Implementer SHALL report what was built, the Chat_Panel included, and how to start the
   Mold & Magic: the Setup_Script, opening the folder in Kiro, starting it by hand, its address, and `kiro-cli login` for
   chat.
2. WHEN the Implementer is about to commit, THE Implementer SHALL stage files by name and check that no `.env` file
   other than `.env.example`, no file under `.venv/`, no History, no Printer_File, no Studio_State and no API key (a
   value given to a name that ends in `_API_KEY`, or a string shaped like a key) is staged.
3. IF such a file or value is staged, THEN THE Implementer SHALL unstage it and tell the person before going on.
4. THE Implementer SHALL commit the whole change, the Chat_Panel, the Chat_Bridge and the Chat_Stand_In included, in
   one commit with the message `Add Mold & Magic (App 1)`.
5. WHEN the branch is `main` and its remote is `origin` (`https://github.com/rajeevkumar-05/ShapeIn3D.git`), THE
   Implementer SHALL push the commit.
6. IF the branch or the remote is not the one in 24.5, THEN THE Implementer SHALL ask the person before pushing.
7. WHEN the push succeeds, THE Implementer SHALL report the commit's hash.
8. THE Implementer SHALL make the commit of 24.4 only after the Live_Check of Requirement 23.9 has run (or the person
   agreed to commit without it, Requirement 23.12) and every other gate of Requirement 23 passes after it
   (Requirement 23.11).
9. THE Implementer SHALL include in the report of 24.1 what the Live_Check observed and the credits it spent.

### Requirement 25: Chat with Kiro through one Kiro CLI process

**User Story:** As the person, I want to talk to Kiro inside Mold & Magic, so that I can design a part without switching
windows.

#### Acceptance Criteria

1. WHEN the Server starts and the Kiro_CLI is found, THE Chat_Bridge SHALL start one Chat_Process (Q9).
2. THE Chat_Bridge SHALL start the Chat_Process with the argument list `acp --agent-engine v3`, the repository root as
   its working folder, no shell, and pipes for its standard input, output and error.
3. THE Chat_Bridge SHALL exchange newline-delimited JSON-RPC 2.0 with the Chat_Process: one JSON object per line, in
   UTF-8, written to its standard input and read from its standard output.
4. WHEN the Chat_Process has started, THE Chat_Bridge SHALL send `initialize` and, once `initialize` answers without
   error, `session/new` with the params `{"cwd": "<repository root>", "mcpServers": []}`.
5. WHEN the person sends a message while Mold & Magic is Chat_Available and no Turn runs, THE Chat_Bridge SHALL send the
   message as one `session/prompt` request in the Conversation's session, to the same Chat_Process.
6. THE Chat_Bridge SHALL send every message of a Conversation to that Conversation's one Chat_Process, and start a
   Chat_Process only for a new Conversation (25.1, 30.4 and 30.6), never one per message.
7. WHILE a Turn runs, THE Chat_Bridge SHALL pass the text of every `session/update` whose `sessionUpdate` is
   `agent_message_chunk` to the Chat_Panel in arrival order, and THE Chat_Panel SHALL show that text within 1 second
   of its arrival at the Server.
8. WHEN the `session/prompt` request returns a response with `stopReason` `end_turn`, THE Chat_Bridge SHALL end the
   Turn, and THE Chat_Panel SHALL show the reply as complete.
9. WHEN the `session/prompt` request returns a response with another `stopReason`, THE Chat_Bridge SHALL end the Turn,
   and THE Chat_Panel SHALL show the reply so far with one Plain_Message: "Stopped" for `cancelled`, and for any
   other reason that the reply was cut short and the person can ask Kiro to go on.
10. IF the `session/prompt` request returns an error, THEN THE Chat_Bridge SHALL end the Turn, and THE Chat_Panel
    SHALL show a Plain_Message with the next step (Requirement 26.3 when Signed_Out), with the details in the
    Studio_Log.
11. THE Chat_Panel SHALL show Kiro's replies as plain text with their line breaks (Q19).
12. THE Chat_Bridge SHALL end a Turn only on its `session/prompt` response, and on no `session/update`.
13. IF the Chat_Process sends a request that the Chat_Bridge does not handle, THEN THE Chat_Bridge SHALL answer that
    request with a JSON-RPC error at once.
14. THE Chat_Bridge SHALL ignore notifications, update types and fields that it does not know, and keep the
    Conversation going.
15. THE Chat_Bridge SHALL send the Chat_Process only `initialize`, `session/new`, `session/set_config_option` (for
    Autopilot), `session/prompt` and `session/cancel`, and answers to the Chat_Process's own requests.
16. IF the Chat_Process ends while Mold & Magic runs, THEN THE Chat_Bridge SHALL end any running Turn with a
    Plain_Message, count Mold & Magic as not Chat_Available, resend no message, and offer Start chat again
    (Requirement 30.6).

### Requirement 26: Find the Kiro CLI and the sign-in

**User Story:** As the person, I want Mold & Magic to tell me exactly what to do when chat cannot work, so that I can fix
it or go on with copy and paste.

#### Acceptance Criteria

1. THE Chat_Bridge SHALL look for the Kiro_CLI first at `%LOCALAPPDATA%\Kiro-Cli\kiro-cli.exe` (where `LOCALAPPDATA`
   is set) and then as `kiro-cli` on PATH, use the first one that exists, and only check whether these files exist.
2. IF the Kiro_CLI is found at neither location, THEN THE Chat_Panel SHALL show "Kiro chat needs the Kiro CLI", the
   install command for the person's system from Kiro's CLI page (in Windows PowerShell
   `irm 'https://cli.kiro.dev/install.ps1' | iex`; on macOS and Linux `curl -fsSL https://cli.kiro.dev/install | bash`),
   then "run `kiro-cli login`, then restart Mold & Magic", and say that the copy buttons work meanwhile.
3. IF the Chat_Process answers `session/new` or a `session/prompt` with the authentication-required error
   ("Authentication required"), THEN THE Chat_Bridge SHALL count Mold & Magic as Signed_Out, and THE Chat_Panel SHALL
   show "Sign in to Kiro: run `kiro-cli login` in a terminal, then click Start chat again" and say that the copy
   buttons work meanwhile.
4. IF the Chat_Process cannot be started, ends before Mold & Magic is Chat_Available, or has not answered `initialize`,
   `session/new` and the Autopilot change within 120 seconds (Q21), THEN THE Chat_Bridge SHALL stop the Chat_Process
   as in Requirement 30.1, and THE Chat_Panel SHALL show a Plain_Message with the next step and Start chat again, with
   the details in the Studio_Log.
5. WHILE the Chat_Bridge starts the Chat_Process, THE Chat_Panel SHALL show "Starting Kiro chat…" with a spinner.
6. WHEN Mold & Magic becomes Chat_Available or stops being Chat_Available, THE Studio_Page SHALL show the change, with
   the reason, within 2 seconds.
7. THE Chat_Bridge SHALL leave sign-in to the person, with no `kiro-cli login` run and no `authenticate` request sent
   by Mold & Magic.

### Requirement 27: Keep Kiro's actions inside the allow-list

**User Story:** As the person, I want Kiro in Mold & Magic to do only the few things a design needs, so that a chat can
never change other files, run other programs or reach services other than the web pages and documentation it reads.

#### Acceptance Criteria

1. WHEN `session/new` answers without error, THE Chat_Bridge SHALL set the session's `autopilot` option to `off` with
   `session/set_config_option`, and count Autopilot as off only when the answer or a later `config_option_update`
   shows its `currentValue` as `off`.
2. WHEN a `config_option_update` shows Autopilot `on`, THE Chat_Bridge SHALL send `session/cancel` for a running Turn,
   set Autopilot `off` again and count Mold & Magic as not Chat_Available until the change is confirmed (Q22).
3. THE Permission_Allow_List SHALL hold exactly four kinds of action: (a) writing a file whose real path, with `..`
   and links resolved, lies inside this repository's `packs/` or `catalogue/`, apart from the files that Q12 excludes;
   (b) running the Check_Command on one Pack, in the form that Q13 gives, or the Blocks_Command, in the form that Q15
   gives; (c) using a tool of the MCP server `fetch` or `Context7`, as the request's host-resolved identity
   `_meta.kiro.mcpTool.identity.serverName` names it; (d) using Kiro's built-in `web_fetch` or `web_search`, as the
   `capability` of the request's `_meta.kiro.consent` names it (Q24).
4. WHEN the Chat_Process sends a Permission_Request that is on the Permission_Allow_List, THE Chat_Bridge SHALL answer
   it with the option of kind `allow_once`.
5. THE Chat_Bridge SHALL decide a Permission_Request only from its structured fields (`_meta.kiro.consent` and
   `_meta.kiro.mcpTool.identity`), and never from its title, its description or its MCP annotations.
6. IF a Permission_Request is not on the Permission_Allow_List, lacks a field that the decision needs, or cannot be
   read, THEN THE Chat_Bridge SHALL refuse it with the option of kind `reject_once`.
7. WHEN the Chat_Bridge refuses a Permission_Request, THE Chat_Panel SHALL show in plain words what Kiro asked to do
   and that Mold & Magic refused it, with the hint that the person can do it in Kiro's own window.
8. THE Chat_Bridge SHALL answer every Permission_Request with a one-time choice only (`allow_once`, `reject_once` or
   the outcome `cancelled`), choose no option of kind `allow_always` or `reject_always`, send no `_meta.kiro.consent`,
   and start the Kiro_CLI without `--trust-all-tools` or `--trust-tools`, so that no permission is saved and nothing
   is trusted for all.
9. WHEN a Conversation starts and a Saved_Permission_Rule is found (Q20), THE Chat_Panel SHALL show the one line
   "Kiro has saved permission rules Mold & Magic can't see" at the start of that Conversation.
10. IF a Permission_Request lacks the option kind that 27.4 or 27.6 needs, THEN THE Chat_Bridge SHALL refuse the
    request with its `reject_once` option when it has one, and otherwise with the outcome `cancelled`.
11. WHEN the Chat_Bridge allows a Permission_Request, THE Chat_Panel SHALL show one line of plain words with what Kiro
    does, for example "Kiro saves packs/OB3_aa_holder/design.json".
12. THE Server SHALL serve every chat route on 127.0.0.1 only (Requirement 1.3) and with the checks of
    Requirement 2.11.
13. WHEN a Saved_Permission_Rule is found as a Conversation starts, THE Chat_Bridge SHALL make Mold & Magic
    Chat_Available as for any other Conversation (Q20).
14. IF Mold & Magic cannot tell whether a Saved_Permission_Rule exists (the `session/new` answer has no
    `presetStores`, or a store's `read.ok` is not true), THEN THE Chat_Panel SHALL add no line about saved rules
    because of the missing list or the unread store (Q20).
15. THE Mold & Magic SHALL find Saved_Permission_Rules only from the `session/new` answer and from files inside this
    repository (Requirement 2.8).

### Requirement 28: Send from the three buttons and the chat box

**User Story:** As the person, I want the buttons I already know to talk to Kiro directly when chat works, so that I
do not have to copy and paste.

#### Acceptance Criteria

1. WHILE Mold & Magic is Chat_Available and no Turn runs, WHEN the person clicks Make something new, THE Chat_Bridge
   SHALL send `/design-interview` as a message.
2. WHILE Mold & Magic is Chat_Available and no Turn runs, WHEN the person clicks Fix something broken, THE Chat_Bridge
   SHALL send `/design-interview repair: ` as a message (Q4).
3. WHILE Mold & Magic is Chat_Available and no Turn runs, WHEN the person types a change in the Ask for a change box and
   clicks Send, THE Chat_Bridge SHALL send `In packs/<pack>: <text>` as a message, with the open Pack's folder name.
4. WHILE Mold & Magic is not Chat_Available, THE Studio_Page SHALL keep the copy behaviour of Requirement 11 for Make
   something new, Fix something broken and Ask for a change.
5. WHILE Mold & Magic is Chat_Available, THE Chat_Panel SHALL offer a box for up to 2,000 characters and a Send button
   that sends its text as a message, and ask the person to type something when the box is empty.
6. WHILE a Turn runs, THE Studio_Page SHALL send no new message, keep the typed text, and say "Kiro is still
   answering: press Stop to send something else" (Q23).
7. WHEN a message is sent, THE Chat_Panel SHALL show the message as the person's, open itself when it is closed, and
   keep the person's and Kiro's messages in order.
8. THE Studio_Page SHALL say beside each of the three buttons whether a click sends to Kiro (while Chat_Available) or
   copies (otherwise), and label the Ask for a change button "Send" or "Copy" to match.
9. THE Chat_Panel SHALL be reachable from the Objects_List and from every Object_View, and follow Requirement 17.

### Requirement 29: Thinking, Stop and credits

**User Story:** As the person, I want to see that Kiro is working, stop it when I want, and know what each message
cost, so that I stay in control of my credits.

#### Acceptance Criteria

1. WHILE a Turn runs, THE Chat_Panel SHALL show "Kiro is thinking…" with a spinner.
2. WHILE a Turn runs, THE Chat_Panel SHALL offer a Stop button.
3. WHEN the person clicks Stop, THE Chat_Bridge SHALL answer every pending Permission_Request of the Turn with the
   outcome `cancelled`, send `session/cancel` for the session and end the Turn when the `session/prompt` response
   arrives, and THE Chat_Panel SHALL show "Stopped".
4. IF the `session/prompt` response has not arrived 30 seconds after `session/cancel` (Q21), THEN THE Chat_Bridge
   SHALL stop the Chat_Process as in Requirement 30.1, and THE Chat_Panel SHALL show a Plain_Message and Start chat
   again.
5. WHEN a `session_info_update` whose `_meta.kiro.kind` is `turn_completion` reports the credits of a Turn (the
   `usage` of its `_meta.kiro.promptTurnSummaries` entries whose `unit` is `credit`), THE Chat_Panel SHALL show them
   in a Credits_Line in small text under that Turn's reply, for example "0.42 credits".
6. IF a Turn ends without a `turn_completion` that reports credits, THEN THE Chat_Panel SHALL show "credits not
   reported" as the Turn's Credits_Line (Q16).

### Requirement 30: Close and restart

**User Story:** As the person, I want closing Mold & Magic to close Kiro's chat too, and a restart to keep my objects,
so that nothing keeps running and nothing is lost.

#### Acceptance Criteria

1. WHEN Mold & Magic stops (Ctrl+C, closing the console window, `main.py --stop`, or the Server ending after an error
   it catches; Q10), THE Chat_Bridge SHALL send `session/cancel` for a running Turn, close the Chat_Process's standard
   input, wait up to 10 seconds for the Chat_Process to end (Q21), and then stop it.
2. THE Chat_Bridge SHALL stop a Chat_Process together with the programs that the Chat_Process started, so that none of
   them runs after Mold & Magic stops.
3. THE Launcher SHALL finish the steps of 30.1 before it prints its one-line stop message (Requirement 1.6) and exits.
4. WHEN Mold & Magic starts again, THE Chat_Bridge SHALL start a fresh Conversation with `session/new` and load no
   earlier session.
5. WHEN the Studio_Page reloads, THE Chat_Panel SHALL show the current Conversation's messages that the Server keeps in
   memory, with any reply streamed so far, and go on streaming that reply (Q17).
6. WHEN the person clicks New chat (or Start chat again) while no Turn runs, THE Chat_Bridge SHALL stop the
   Chat_Process as in 30.1 and start a fresh one with a new Conversation (Q11).
7. THE Mold & Magic SHALL save no chat text to disk, and THE Studio_Log SHALL record chat events and errors without the
   messages' text (Q18).
8. WHEN a new Conversation starts, THE Mold & Magic SHALL keep every Pack, its History and the Studio_State, and THE
   Chat_Panel SHALL start empty with the line "New chat: Kiro knows your objects from their files, not from the
   earlier chat."

### Requirement 31: Chat tests with a stand-in

**User Story:** As the owner of the repository, I want the chat tested offline against a stand-in, so that a change
that breaks the chat or its safety is caught without signing in or spending credits.

#### Acceptance Criteria

1. THE Studio_Tests SHALL run the Chat_Bridge against the Chat_Stand_In in place of the Kiro_CLI, under the
   conditions of Requirement 22.1, with every waiting time shortened for the test, and start no real Kiro_CLI.
2. THE Studio_Tests SHALL show that a reply streamed as several `agent_message_chunk` updates reaches the Chat_Panel's
   data in order, that the Turn ends on `stopReason` `end_turn`, and that several messages go to one Chat_Process.
3. THE Studio_Tests SHALL show that Stop answers a pending Permission_Request with `cancelled`, sends `session/cancel`
   and ends the Turn with "Stopped", and that a Chat_Stand_In that never answers after `session/cancel` is stopped.
4. THE Studio_Tests SHALL show that a Chat_Stand_In that answers with the authentication-required error gives
   Signed_Out, the `kiro-cli login` message and the copy buttons.
5. THE Studio_Tests SHALL show that, with no Kiro_CLI at either location (empty temporary folders), the Chat_Panel
   shows the install commands and the copy buttons.
6. THE Studio_Tests SHALL show that the Chat_Bridge refuses with `reject_once`, and shows, each of these
   Permission_Requests: a write outside `packs/` and `catalogue/`, a write through `..` or a link that leaves them, a
   write to a Report or a History file, another command, the Check_Command with chaining, a pipe or a redirection, a
   tool of another MCP server, a read, and a request whose title alone claims an allowed action.
7. THE Studio_Tests SHALL show that the Chat_Bridge answers each allowed Permission_Request with `allow_once`, and that
   no answer chooses `allow_always` or `reject_always` or carries `_meta.kiro.consent`.
8. THE Studio_Tests SHALL show that a Chat_Stand_In that starts with Autopilot `on` is set `off` before Mold & Magic is
   Chat_Available, that one that keeps Autopilot `on` leaves Mold & Magic not Chat_Available, and that the
   Chat_Stand_In never receives `--trust-all-tools` or `--trust-tools`.
9. THE Studio_Tests SHALL show that stopping Mold & Magic closes the Chat_Stand_In's standard input and ends it, and that
   a Chat_Stand_In that ignores its closed input is stopped after the waiting time.
10. THE Studio_Tests SHALL show that every chat route refuses a wrong Host, a wrong or missing Origin and a wrong or
    missing token.
11. THE Studio_Tests SHALL show that a restart starts a fresh Conversation with `session/new` and keeps the Packs'
    History.
12. THE Studio_Tests SHALL show that a Turn's Credits_Line shows the credits from `turn_completion`, and "credits not
    reported" without them.
13. THE Studio_Tests SHALL show that the Chat_Bridge answers with `allow_once` a Permission_Request for the
    Blocks_Command, for `web_fetch` and for `web_search`, and refuses with `reject_once` the Blocks_Command with
    another argument, chaining, a pipe, a redirection, a substitution or a line break.
14. THE Studio_Tests SHALL show that a Chat_Stand_In whose `session/new` answer lists a saved permission preset, and a
    temporary repository whose Kiro settings hold an allow rule, each leave Mold & Magic Chat_Available with the line
    "Kiro has saved permission rules Mold & Magic can't see", and that empty preset lists, a missing `presetStores` or
    an unread store add no such line.
15. THE Chat_Stand_In SHALL send the shapes observed from the Kiro_CLI (Introduction): the authentication-required
    error with code `-32000`, `agent_message_chunk` updates with `content.text`, `turn_completion` with
    `promptTurnSummaries` entries of unit `credit`, and `presetStores` entries with `file` and `read`.
