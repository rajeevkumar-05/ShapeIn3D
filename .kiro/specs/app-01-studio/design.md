# Design: Mold & Magic (App 1)

## Overview

Mold & Magic is a local web app in `my_apps/MoldAndMagic/`. A Python standard-library server on 127.0.0.1 watches
`packs/`, keeps every version of each pack's `design.json`, builds the current version with
`shapein3d.parts.build_design` in a separate worker process for the 3D view, and reads each pack's `report.txt` for
the checks. One web page with three.js 0.160.0 shows the objects, the 3D view, the 9 checks, the history, Approve, Open
in slicer and Download STL. A SessionStart hook starts Mold & Magic when Kiro opens the folder, and `setup.bat` and
`setup.sh` install everything.

The same server holds the Chat_Bridge. When the server starts and the Kiro CLI is found, the Chat_Bridge starts one
`kiro-cli acp --agent-engine v3` process in the repository root (Q9) and keeps it for the whole Conversation. It speaks
newline-delimited JSON-RPC 2.0 with it: `initialize`, `session/new`, Autopilot set to `off`, then one `session/prompt`
per message. Kiro's reply streams into the Chat_Panel of the page through a long-poll route, and every permission
Kiro asks for is answered by a pure allow-list function: a file write inside `packs/` or `catalogue/`, the check
command, the blocks command, the fetch and Context7 MCP servers, and Kiro's built-in `web_fetch` and `web_search`
(Q12, Q13, Q15, Q24). When a Conversation starts, Mold & Magic looks for Kiro's saved permission rules and, when it finds
any, shows one line in the Chat_Panel; they never stop the chat (Q20). While Mold & Magic is Chat_Available, Make
something new, Fix something broken and Ask for a change send their message in the Chat_Panel; otherwise they copy
it, as before.

The roles stay as `requirements.md` sets them. Kiro writes designs and runs the check through `auto-check-design`. The
Mold & Magic reads what Kiro writes, records versions and approvals, and starts the check command or a slicer only when the
person clicks. While it is Chat_Available, it also carries the person's messages to Kiro and Kiro's replies back, and
answers Kiro's permission requests from the Permission_Allow_List; it never writes a design or runs a tool for Kiro.
The SDK builds and checks.

### What changes

| Kind | Files |
|---|---|
| Added | `my_apps/MoldAndMagic/`: `main.py`, the `studio_*.py` helper modules (the chat ones are `studio_kiro_cli.py`, `studio_jsonrpc.py`, `studio_permissions.py`, `studio_saved_rules.py` and `studio_chat.py`), `studio.html`, `Assets/` (`studio.js`, `studio-chat.js`, `studio-view3d.js`, `studio.css`, `kiro-chat.svg`, `favicon.svg`, `printers.json`), `tests/` (`conftest.py`, `test_studio_*.py`, the Chat_Stand_In `chat_stand_in.py` with its scenarios in `chat_scenarios/`, the Live_Check harness `live_check.py`, `requirements.txt`, `mypy.ini`); `.kiro/hooks/start-studio.json`; `setup.bat`; `setup.sh` |
| Changed | `README.md` (a Quick start section, a Chat with Kiro section and their Contents entries), `.gitignore` (three lines), `.kiro/steering/design-interview.md` (one line in stage 4 and a Repair paragraph) |
| Written at run time | `packs/*/history/`, `my_apps/MoldAndMagic/state.json`, `my_printer.json`, `.venv/_logs/studio.log`, `.venv/_logs/studio-check-<pack>.log`; on Approve, the pack's `answers.json` and `notes.md`. The chat writes no file (Q18); what Kiro writes through the Chat_Panel is Kiro's, inside the Permission_Allow_List |
| Unchanged | Everything under `packages/shapein3d-sdk/` (including `shapein3d.parts`), `catalogue/`, the other hooks and steering files, `.kiro/settings/`, `.github/` |

### Research findings

Measured on this machine (Windows, the repository's `.venv` with Python 3.13.1), 2026-11-30, with probe scripts kept
in the git-ignored `.venv/_logs/`:

- **Sizes of the meshes.** `build_design` on OB1 gives the part `case` with 1,611 vertices and 3,242 triangles
  (166.7 x 82.0 x 11.1 mm) and 5 components (two of them 64-sided cylinders). All of OB1 is 1,895 vertices and 3,790
  triangles, 68 KB as float32 and uint32, about 150 KB as JSON numbers. OB2 is about the same. The 72 teeth are cuts,
  so they add triangles to one part, not separate meshes.
- **Build and check times.** `load_design` takes 0.004 to 0.02 s. `build_design` took 45.8 s for OB1 and 15.0 s for
  OB2 while other probes ran (the requirements measured 8.8 s and 3.0 s on a quiet machine). `measure_mesh` takes
  0.25 s on OB1's case. The check command on a 30 x 20 x 10 mm box with a hole took 6.1 s; on a design that fails
  `fits_bed` and `min_wall` it took 20.6 s.
- **Exact report lines.** The check command writes, for example,
  `min_wall: the shell (parts[0].features[0]) of part "cup" has a wall of 0.5 mm, thinner than the 0.8 mm minimum (measured 0.5 mm, required at least 0.8 mm)`
  and `build: could not verify part "plate": it was not built (cut_touches_nothing at parts[0].features[1]): ...`.
  The first line is always `PASSES EVERY CHECK` or `FAILS: <n> findings` (also for one finding). An invalid design
  exits with 2 and writes no `report.txt`.
- **SDK names read from the code.** `build_design(design) -> BuildResult` with `parts: Mapping[str, Mesh3D]` (built
  parts, in design order), `components: Mapping[str, Mesh3D]` and `problems: tuple[Problem, ...]`; a part with a
  problem is not in `parts`. `Problem` has `code`, `path` (for example `parts[0].features[2].diameter`) and `text`.
  `load_design(path)` raises `DesignError` whose `problems` list every problem; it reads at most 1,000,000 bytes.
  `CheckReport` has `findings` and `build`; `Finding` has `rule`, `involved`, `message`, `measured`, `required` and
  `unit`. `RULES` is a tuple of `RuleInfo` (`name`, `description`, `applies`, `fields`), in this order: `sound_mesh`,
  `fits_bed`, `flat_base`, `overhang`, `min_wall`, `hole_edge`, `no_collision`, `joins`, `strength`.
  `Mesh3D.bounds` is a `BoundingBox3D | None` with `min_corner` and `max_corner` (`Vector3D`) and `unit`.
  `shapein3d.geometry.measure_mesh(mesh, *, exact_volume=False) -> MeshMeasurements` gives `unit` (a `LengthUnit`,
  which is a string enum, so it compares equal to `"mm"`), `vertex_count`, `face_count`, `surface_area`,
  `signed_volume`, `absolute_volume`, `volume_is_meaningful`, `centroid`, `surface_centroid`, `bounding_box` and
  `extents`; the volume values mean nothing unless `volume_is_meaningful` is true.
- **Port binding on Windows.** `http.server.HTTPServer` sets `allow_reuse_address = 1` (CPython 3.13.1,
  `Lib/http/server.py` line 132), and on Windows that lets a second server bind the same port: the probe bound two.
  With `SO_EXCLUSIVEADDRUSE` (available in Python on Windows) the second bind fails with error 10048 (or 10013 when it
  asks for `SO_REUSEADDR`). A connection to a closed port takes 2.0 s on `127.0.0.1` and 4.5 s on `localhost`; a bind
  test takes 0.3 ms. No program listens on 8000 to 9999, and `netsh` lists excluded ranges only from 50000 up.
- **Hook commands.** The one-line command
  `.venv\Scripts\python.exe my_apps\MoldAndMagic\main.py --hook ; .venv/bin/python my_apps/MoldAndMagic/main.py --hook ; exit 0`
  was run (with a stand-in script) from the repository root with JSON on stdin and captured pipes: cmd.exe runs only
  the first program and passes the rest as its arguments (exit 0, 0.26 s); Windows PowerShell 5.1 runs the first part,
  reports the second as not found and exits 0 (0.8 to 1.5 s); POSIX sh (WSL Ubuntu) reports the first part as not
  found, runs the second and exits 0. A stand-in that starts a detached child and exits returned at once in cmd.exe and
  PowerShell; the shells did not wait for the 20 s child. PowerShell itself took 2.5 to 16 s to start on this machine.
- **Line endings.** Both packs' `answers.json` and `notes.md` use LF, have no BOM and end with a newline, although
  `core.autocrlf` is `true`. The branch is `main` and `origin` is `https://github.com/rajeevkumar-05/ShapeIn3D.git`.

Read from documentation and source code:

- **Kiro hooks** ([Hooks](https://kiro.dev/docs/hooks/), [Hook actions](https://kiro.dev/docs/hooks/actions/)): the
  timeout is the field `hooks[].timeout` in seconds (default 60). A command action runs in the project root and gets
  JSON on stdin. On exit 0 its stdout goes into the agent's context; on another exit code its stderr goes to the agent
  as a hook error. File hooks fire on files the agent creates or saves. Kiro's chat is in the secondary side bar on the
  right, opened with Ctrl+Alt+B (Cmd+Opt+B on a Mac) ([Chat](https://kiro.dev/docs/ide/chat/)).
- **three.js r160.** `OrbitControls` computes its turn from `object.up` once, when the controls are created
  ([OrbitControls.js at r160](https://github.com/mrdoob/three.js/blob/r160/examples/jsm/controls/OrbitControls.js)),
  so `camera.up` is set to +Z first, as `_preview.py` does. The manual renders on demand from the controls' `change`
  event. `GLTFLoader` turns on `flatShading` for an indexed geometry without normals, so an indexed `BufferGeometry`
  with `flatShading: true` shows flat faces without a normal attribute
  ([GLTFLoader.js](https://github.com/mrdoob/three.js/blob/dev/examples/jsm/loaders/GLTFLoader.js)). `GridHelper`
  lies in the x-z plane; turning it by 90 degrees about x puts it on the bed.
- **Python standard library** (Context7, `/python/cpython`): `ThreadingHTTPServer` uses daemon threads;
  `send_header` does not check for CRLF, so no request value goes into a header; `subprocess` offers
  `DETACHED_PROCESS`, `CREATE_NO_WINDOW` and `CREATE_NEW_PROCESS_GROUP` on Windows and `start_new_session` (setsid)
  on POSIX.
- **Slicer locations**: see [Slicer_Finder](#slicer_finder); each location has its source.
- **Hypothesis** 6.170.26 (PyPI, 2026-11-30) needs Python 3.11 or later and depends only on `sortedcontainers`. It is
  not installed in `.venv` and is not a dependency anywhere in the repository.

#### Kiro CLI and the chat protocol

Each point says where it comes from: **observed** (a log in the git-ignored `.venv\_logs\`, `kiro-cli 3.7.1`), or
**documented** (from the documentation; the Live_Check confirms it, Req 23.9 and 23.10).

Observed. The signed-out error, the `prompt` field of `session/prompt`, the `content.text` of `agent_message_chunk`,
the credits in `turn_completion` and the `presetStores` entries were all seen in two runs earlier on 2026-11-30
(`acp_signed_out.log` at 16:50 and `acp_two_turns.log` at 17:42, summarised in `acp_two_turns_summary.log`); the
requirements' Introduction records them as observed too. The two-turn run is the only one that sent `session/prompt`,
and it spent 0.059 credits; no run made for this design sends one.

- **Start time varies.** Signed in, `initialize` answered after 4.2 s and `session/new` 3.7 s later
  (`acp_two_turns_summary.log`, 2026-11-30 17:42), after 16 s and 5 s (`acp_probe.log`, 21:13, the requirements'
  probe). A probe made for this design sent only `initialize`, `session/new` and `session/set_config_option`, and ran
  three times. Two runs answered: `initialize` after 29.8 s and 4.4 s, `session/new` 12 s and 3.8 s later
  (`acp_probe_autopilot_1.log`, `acp_probe_autopilot.log`). The third run, which by mistake started at about the same
  time as the first, got no answer to `initialize` within 120 s, and its process did not end within 10 s of its
  standard input closing, so the probe stopped it (its log was overwritten by the concurrent run; the cause, possibly
  two Kiro CLI processes starting at once, is not known). Chat can therefore take from about 8 s to more than the
  120 s of Q21 to start, and the stop-after-10-s path of Req 30.1 is needed in practice.
- **Autopilot** (both answering runs): `session/new` answered with Autopilot `on`, after a `config_option_update` that
  also showed `on`. `session/set_config_option` with `{"configId": "autopilot", "value": "off"}` was answered 0.56 s
  and 3.9 s later with the full `configOptions` list showing `off`, just after a `config_option_update` showing
  `off`. Closing standard input then ended the process by itself in 0.9 s and 3.2 s with code 0.
- **Signed out** (`acp_signed_out.log`, 16:50): `initialize` answers in 0.06 s with one sign-in method (`kiro-login`,
  "Run 'kiro-cli login' in a terminal, then reconnect to this agent"), and `session/new` answers an error with
  `code` -32000 and the `message` "Authentication required. Not logged in. Set the KIRO_API_KEY environment variable
  or run `kiro-cli login` first. Then reconnect to start the Kiro agent." So Signed_Out shows on `session/new`,
  within a second of the start.
- **Prompt shape and two Turns in one process** (`acp_two_turns_summary.log`): `session/prompt` takes
  `{"sessionId": ..., "prompt": [{"type": "text", "text": ...}]}` (the ACP specification's `prompt`, not the older
  `content`) and answered `{"stopReason": "end_turn"}`. The second prompt to the same process used the first one's
  context.
- **Order within a Turn:** `config_option_update`; `session_info_update` with `_meta.kiro.kind`
  `user_message_id_assigned`, `focus_update`, `turn_start`, `steering_inclusion`; `agent_message_chunk` with
  `content: {"type": "text", "text": ...}`; `context_usage`; `turn_completion`; `session_usage`; `turn_end`;
  `focus_update`; and about 60 ms after `turn_end`, the `session/prompt` response.
- **Credits:** `turn_completion` carries `_meta.kiro.promptTurnSummaries` =
  `[{"unit": "credit", "unitPlural": "credits", "usage": 0.0383}]`, `elapsedTime` in ms, `status` `success` and a
  `turnId`, and arrives before the `session/prompt` response. `session_usage` carries the running total of the session
  in `_meta.kiro.credits`. The two one-word Turns cost 0.038 and 0.021 credits (0.059 in all); a short question in
  `kiro-cli chat` cost 0.124 (`headless_workspace_mcp_short.log`).
- **`session/new` answer:** `sessionId`, `configOptions` (Autopilot `on`) and
  `_meta.kiro.presetStores` = `[{"scope": "user", "file": "<home>\\.kiro\\settings\\permissions.yaml", "read":
  {"ok": true, "presets": []}}, {"scope": "workspace", "workspaceRoot": ..., "file": "<home>\\.kiro\\workspace-roots\\<hash>\\permissions.yaml", "read": {...}}]`.
  Both stores were read (`read.ok` true) and both preset lists were empty, in every signed-in run. The store lists
  only presets; it says nothing about plain allow rules in those files.
- **MCP servers** (`acp_two_turns.log`, `acp_probe.log`): with `"mcpServers": []` the session still loads the
  workspace's `.kiro/settings/mcp.json`, with Context7 and fetch connecting and thingfinder disabled, and
  `_kiro/mcp/status` shows Context7 with its `autoApprove` list, because `.kiro/settings/mcp.json` lists Context7's
  `query-docs` there. So that one tool runs without a permission request.
- **Other traffic:** notifications whose method starts with `_kiro/` (`_kiro/mcp/status`, `_kiro/tools/didChange`,
  `_kiro/sessions/changed` and others), arriving before and after the `session/new` answer. Standard error held lines
  such as `[INFO] [KRS] <-- GenerateAssistantResponseCommand done totalEvents=6`. `initialize` names Kiro's own log
  folder in `agentCapabilities._meta.kiro.logging.logDir`.
- **Launch flags** (`kiro_cli_acp_help.log`): `--auth-method` defaults to `cli`, the `kiro-cli login` credentials;
  `--trust-all-tools` and `--trust-tools` are v2-only.

Documented, read with Fetch on 2026-11-30 from Kiro's [ACP](https://kiro.dev/docs/cli/acp/),
[ACP client migration](https://kiro.dev/docs/cli/v3/acp-migration/) and
[Permissions](https://kiro.dev/docs/permissions/) pages and the ACP specification's
[prompt turn](https://agentclientprotocol.com/protocol/prompt-turn),
[tool calls](https://agentclientprotocol.com/protocol/tool-calls),
[session config options](https://agentclientprotocol.com/protocol/session-config-options) and
[slash commands](https://agentclientprotocol.com/protocol/slash-commands) pages:

- **Permission requests.** `session/request_permission` has `params.toolCall` (`toolCallId`, `title`, `status`),
  `params.options[]` (`optionId`, `name`, `kind`) and `params._meta.kiro.consent` with `capability`, `resource`,
  `triggeringResource`, `workspaceRoot` and `persistableConsent`; the example is `capability` `shell` with the command
  as `resource`. An MCP tool call adds `params._meta.kiro.mcpTool` with `version` 1, an `identity` (`serverName`,
  `toolName`) resolved by the host, and optional `annotations`, which must never approve a call. The answer is
  `{"outcome": {"outcome": "selected", "optionId": ...}}` or `{"outcome": {"outcome": "cancelled"}}`; only a
  persistent choice adds `_meta.kiro.consent`.
- **Capabilities** of Kiro's permission system: `fs_read`, `fs_write`, `shell`, `web_fetch`, `web_search`, `mcp`,
  `subagent`, `skill`, `power`, `context`, `diagnostics` and `sandbox_network`. Mold & Magic expects `fs_write` for a
  file write, `shell` for a command, `mcp` for an MCP tool, and `web_fetch` and `web_search` for Kiro's built-in web
  tools (Q24).
- **What Kiro does without asking.** With no `permissions.yaml`, Kiro reads workspace files and runs read-only git and
  system-information commands silently, which confirms Q14's expectation that reads inside the repository do not
  ask. It always refuses writes to `.kiro/settings/` and always asks before writes to `.kiro/agents/`,
  `.kiro/hooks/` and similar folders. It splits compound commands (`;`, `&&`, `||`, `|`) and asks about each part.
  Allow rules and presets in the user's or the workspace's `permissions.yaml` let Kiro act without asking.
- **Where saved rules live** (the Permissions page, read again with Fetch for this update). Rules come from the
  user's `~/.kiro/settings/permissions.yaml`, the per-workspace `~/.kiro/workspace-roots/<hash>/permissions.yaml`
  (both outside the repository), the `permissions` field of an agent profile (custom profiles of a workspace live in
  its `.kiro/agents/`), and session rules made from "always" choices, kept in memory. A preset reaches a session
  either because a permissions file names it under `policies:` or because the client asks for it in
  `_meta.kiro.policyPreset`; Mold & Magic asks for none. Every preset holds allow rules, and `approve-for-me` also
  rules that let Kiro judge an action itself. Rules of every scope combine, and the strictest effect wins. Until the
  person trusts a workspace, Kiro loads none of its agent profiles or MCP configuration and asks before every MCP
  call, also one that `autoApprove` allows; the probes loaded `.kiro/settings/mcp.json`, so this workspace's
  configuration is in use.
- **Config options.** `session/set_config_option` takes `{"sessionId", "configId", "value"}` and answers the complete
  `configOptions` list.
- **Cancel and stop reasons.** `session/cancel` is a notification. The client answers every pending permission
  request with `cancelled`; the agent then answers the prompt with `stopReason` `cancelled`. The stop reasons are
  `end_turn`, `max_tokens`, `max_turn_requests`, `refusal` and `cancelled`.
- **Ending a Turn.** A Turn ends only with its `session/prompt` response or error; `turn_end` is not completion.
  Unknown update types and fields must not fail the session, and an unknown request from the agent gets a JSON-RPC
  error. Slash commands are ordinary prompt text, so `/design-interview` goes in a `session/prompt`.
- **Sign-in.** A signed-out `kiro-cli acp` offers a terminal sign-in method only to a client that declares terminal
  authentication in `initialize`. Mold & Magic declares none, so sign-in stays with the person (Req 26.7).

Not in any log yet, so the Live_Check confirms them (Req 23.9, 23.10): a real permission request (its `capability`
values, whether `resource` is absolute or relative, and how a command's working folder is given), the MCP identity of
a fetch call, how a request names Kiro's built-in `web_fetch` and `web_search` and what their `resource` holds, a
cancelled Turn (`session/cancel` and its `stopReason`), a stop reason other than `end_turn`, and whether Autopilot
stays `off` across Turns. A Context7 permission request may never be seen in this repository, because Context7's
`query-docs` is auto-approved.

Content from these sources was rephrased for compliance with licensing restrictions.

### Decisions

| Question | Decision | Why |
|---|---|---|
| Server | `http.server.ThreadingHTTPServer` subclass bound to `127.0.0.1`, HTTP/1.0, 30 s socket timeout | Standard library only (Req 21.3); one thread per request is enough for one browser |
| Default port | 8731, then the 10 ports after it (8732 to 8741) | Free here, outside the excluded ranges, not a common development port |
| Single instance | Exclusive bind (`SO_EXCLUSIVEADDRUSE` on Windows, `SO_REUSEADDR` only on POSIX, where it cannot share a listening port) plus `GET /api/identity` with a hash of the repository path | Binding is atomic, so two launches at once give one server; the identity tells this repository's Mold & Magic from another program |
| Live refresh | The server looks at every pack every 0.5 s; the page polls `/api/overview` every second | 0.5 + 1 s + drawing stays under 2 s (Req 3.5, 7.2, 14.2); polling also detects a stopped server (Req 16.5) |
| Builds | `build_design` and `measure_mesh` run in a worker process, one at a time, results kept in memory by SHA-256 | A build cannot be stopped inside a thread; a process can be killed after 15 minutes (Req 4.10), and a crash of the mesh engine cannot take the server down |
| Meshes to the page | JSON with flat arrays: vertices rounded to 0.0001 mm, triangles as indices | OB1 is about 150 KB; no endianness or base64 handling; exact to test from Python |
| 3D view | Separate module loaded with dynamic `import()`, so the rest of the page works without three.js | Req 4.9 |
| Hook | One entry with one command that works in cmd.exe, PowerShell and POSIX sh | One command serves every system, so Req 18.3's per-system entries are not needed, and no system reports a hook error |
| Approve | Text insertion (old text kept byte for byte), checked by parsing the result, both files written through temporary files with a rollback | Re-serialising `answers.json` would reformat every entry (Req 10.3) |
| Property tests | Hypothesis 6.170.26 as a test tool of Mold & Magic only (`my_apps/MoldAndMagic/tests/requirements.txt`) | A real property-based library with shrinking; the SDK's dependencies stay unchanged |
| Type check | A Mold & Magic-only mypy configuration, `my_apps/MoldAndMagic/tests/mypy.ini`, strict, run as one more gate | `scripts/check_types.py` covers only the SDK's `src` and `scripts`; its baseline stays untouched |
| Chat process | One `kiro-cli acp --agent-engine v3` child per Conversation, started when the server starts (Q9): an argument list, no shell, the repository root as working folder, pipes for its three streams, `CREATE_NO_WINDOW` on Windows and `start_new_session=True` on POSIX | Req 25.1, 25.2, 21.11; no window opens, and Ctrl+C in Mold & Magic's console does not reach Kiro, so Mold & Magic decides how chat ends |
| Process tree | Windows: right after the start, the Chat_Process goes into a job object (through `ctypes`) with "kill on job close"; POSIX: its own process group, ended with `os.killpg` | Req 30.2 without starting another program (Req 21.11); on Windows the tree also ends when the server itself is killed |
| Client capabilities | `initialize` declares `fs.readTextFile`, `fs.writeTextFile` and `terminal` as false, and no terminal authentication | Kiro then reads, writes and runs commands itself after asking permission, so Mold & Magic never writes or runs anything for Kiro (Req 21.5), and sign-in stays with the person (Req 26.7) |
| Wire format | One JSON object per line, written with `json.dumps(..., ensure_ascii=True, allow_nan=False, separators=(",", ":"))` and read as strict UTF-8 | The line is ASCII (valid UTF-8) and never holds a raw line break; every Python string, lone surrogates from a browser included, round-trips (Property 37) |
| Writing to the process | One writer thread with a queue; request ids are allocated and registered under a lock before the message is queued | A full pipe never blocks a request thread, and no response can arrive before its pending entry exists |
| Reply streaming | `POST /api/chat/poll`, a long-poll: it answers at once when events after the page's cursor exist, and otherwise waits up to 20 s; after the first new event it waits 100 ms more to gather chunks | Req 2.11 requires POST with the token, which `EventSource` cannot send; a long-poll fits the HTTP/1.0 server, reaches the page well within 1 s (Req 25.7), and its cursor resumes the stream after a reload (Q17) |
| Permission decisions | A pure function of the request's `_meta.kiro.consent` and `_meta.kiro.mcpTool` fields and the repository's paths; the Chat_Bridge only applies its result | Testable with Hypothesis; the title, the description and the annotations never reach it (Req 27.5) |
| Saved permission rules | Looked for once per Conversation, when `session/new` answers: the presets in its `_meta.kiro.presetStores`, the `autoApprove` lists of `.kiro/settings/mcp.json` and the allow rules of `.kiro/agents/*.json`. Any rule found adds one Mold & Magic line to the Chat_Panel; chat is never refused for them, and a source that cannot be read adds nothing | Q20 (Req 27.9, 27.13 to 27.15); only the answer and files inside the repository are read (Req 2.8). `autoApprove` counts as a Saved_Permission_Rule, as the requirements' glossary says, so the line shows at every chat start in this repository |
| Live_Check | A harness, `tests/live_check.py`, runs the real server in-process against the real Kiro_CLI with an observer on the Chat_Bridge's wire that logs the structured fields of each message, never chat text; the Implementer uses the Studio_Page in a browser | Req 23.9 and 23.10 need the requests' fields on record, while Mold & Magic itself saves no chat text (Q18); pytest never collects the harness |
| Chat text | Kept in memory only, per Conversation; the Studio_Log gets event names, counts and reason codes | Q18 (Req 30.7) |

## Architecture

### Processes and data flow

```mermaid
flowchart LR
    person([Person]) --> browser["Browser: studio.html and three.js 0.160.0"]
    browser -- "GET every second; POST with Origin and token" --> app
    subgraph server["Mold & Magic server process, 127.0.0.1:8731"]
        app["StudioServer and StudioApp"] --> watcher["Watcher, every 0.5 s"]
        watcher --> history["HistoryKeeper"]
        watcher --> builds["BuildManager"]
        app --> runner["Runner"]
        app --> approve["Approve"]
        app --> finder["Slicer_Finder"]
        app --> bridge["Chat_Bridge and Permission_Allow_List"]
    end
    browser -- "POST /api/chat/* with Origin and token; long-poll" --> app
    builds -- "one at a time" --> worker["Worker process: load_design, build_design, measure_mesh"]
    runner -- "Check it now" --> check["python -m shapein3d.parts check"]
    kiro([Kiro in its own window]) -- "writes design.json and runs the check" --> packs[("packs/OBn_name/")]
    bridge -- "newline-delimited JSON-RPC 2.0 on stdin and stdout" --> cli["Chat_Process: kiro-cli acp --agent-engine v3, cwd = repository"]
    cli -- "after an allowed permission: writes design.json, runs the check" --> packs
    cli -- "fetch and Context7 MCP servers; the person's kiro-cli login" --> service(["Kiro's service and the web"])
    watcher -- "reads" --> packs
    history -- "writes history/" --> packs
    approve -- "writes answers.json and notes.md" --> packs
    check -- "writes report.txt, part.stl, preview.html" --> packs
    worker -- "reads history/vNNNN.json" --> packs
    hook["SessionStart hook"] --> launcher["main.py --hook"]
    launcher -- "starts detached" --> server
    finder -- "starts with part.stl" --> slicer([Slicer])
```

Inside the server process:

| Thread | Does |
|---|---|
| Main | `serve_forever()` (foreground mode) or waits for the stop signal (background mode) |
| Request threads | One per request (`ThreadingHTTPServer`, daemon threads); they read the latest immutable snapshots and call `StudioApp` |
| Watcher | Every 0.5 s: looks at every pack, updates snapshots, records versions and results, raises the revision, adds events, queues builds |
| Build manager | Runs the queued builds, one worker process at a time, with a 900 s timeout |
| Check monitors | One per running Check it now: waits for the check command (900 s timeout), then records its end |
| Chat reader | Reads the Chat_Process's standard output line by line, decodes each line, matches responses to pending requests by id, decides Permission_Requests through the allow-list, applies `session/update` notifications to the Conversation, and answers unknown requests with an error |
| Chat stderr drain | Reads the Chat_Process's standard error so its pipe never fills; writes each line to the Studio_Log as its level tag and length only (Q18) |
| Chat writer | The only thread that writes to the Chat_Process's standard input: takes encoded lines from a queue, writes and flushes them; a broken pipe marks the process as lost |
| Chat supervisor | Every 0.25 s and on every change: checks the deadlines of Q21 (start 120 s, answer after cancel 30 s, end after closed input 10 s), whether the process has ended, and wakes waiting long-polls |

Shared state is a dictionary of immutable `PackSnapshot` values that the watcher replaces as a whole under a lock;
handlers never see a half-updated pack. The Studio_State has one writer, the server, under its own lock. The
Conversation has one lock in the Chat_Bridge: every change to it appends an event with the next sequence number and
notifies a condition variable on which the chat long-polls wait.

### Module layout

`my_apps/MoldAndMagic/` follows `structure.md`: `main.py`, helper modules beside it, one web page, `Assets/` and `tests/`.
Helper modules are flat files named `studio_*.py`, so that with `my_apps/MoldAndMagic` first on `sys.path` none of them can
shadow a standard-library or installed module.

| File | Holds | Uses |
|---|---|---|
| `main.py` | The Launcher's entry. It parses on Python 3.6 or later: checks the version and whether `shapein3d.parts` can be found, restarts with the `.venv` Python (Req 1.8) or prints the setup message (Req 1.9), then calls `studio_launcher.main`. | standard library |
| `studio_launcher.py` | Command-line modes, the single-instance check, the detached start, `--stop`, the browser, the console lines, Ctrl+C and window close | `studio_server`, `studio_settings`, `studio_runner` |
| `studio_server.py` | `StudioServer` (exclusive bind), the request gate (Host, Origin, token, Sec-Fetch-Site, sizes), the router, page and asset responses, JSON errors | `studio_app`, `studio_paths` |
| `studio_app.py` | `StudioApp`: builds the parts at start and has one method per route, returning plain data; tests call it without HTTP | all `studio_*` below |
| `studio_paths.py` | `StudioPaths` (the repository layout), `is_pack_name`, `pack_dir`, the path rules of the router | standard library |
| `studio_files.py` | Bounded reads, atomic writes, strict JSON (no repeated keys, no NaN), line-ending detection | standard library |
| `studio_report.py` | `parse_report`, the Wording table, the 9-check mapping, values in plain words (pure) | `RULES` |
| `studio_status.py` | `PackFacts` to `PackStatus`: card state, status line, Print_Gate, approval counting, Next_Step_Line, Notice texts (pure) | `studio_report` |
| `studio_watcher.py` | The look loop, `PackSnapshot`, revision and events | `load_design`, `DesignError`, `studio_history`, `studio_builds` |
| `studio_history.py` | `HistoryKeeper`: version copies and the append-only log | `studio_files` |
| `studio_builds.py` | `BuildManager`: queue, one worker at a time, cache by SHA-256, mesh payloads | `studio_runner` |
| `studio_build_worker.py` | Worker script: builds one design file and prints one JSON document; also the engine check | `load_design`, `build_design`, `DesignError`, `measure_mesh` |
| `studio_runner.py` | Child processes: flags per system, timeouts, killing, log files | standard library |
| `studio_approve.py` | Approve: the `answers.json` entry and the `notes.md` line, inserted as text; two-file write with rollback | `studio_files` |
| `studio_slicers.py` | Slicer_Finder (fixed locations, each with its source) and the start | standard library |
| `studio_settings.py` | Studio_State, Printer_File, Printer_List, the welcome checklist | `studio_files` |
| `studio_kiro_cli.py` | The Kiro_CLI finder (the two locations of Req 26.1, in order, existence checks only) and the install commands per system (pure apart from the existence checks) | standard library |
| `studio_jsonrpc.py` | Newline-delimited JSON-RPC 2.0: encoding a message to one line, decoding and classifying a line (response, request, notification, unreadable), request ids and the pending table (pure) | standard library |
| `studio_permissions.py` | The Permission_Allow_List: `decide(request, repo) -> PermissionDecision`, with the write rule of Q12, the command rule of Q13 and Q15, the MCP rule and the web rule of Q24; the plain words of each decision (pure; the path checks take an injectable resolver) | `studio_paths` |
| `studio_saved_rules.py` | The [Saved_Permission_Rule finder](#saved_permission_rule-finder): `find_saved_rules(answer, repo, read_text) -> SavedRules` over the `session/new` answer and the repository's `.kiro/settings/mcp.json` and `.kiro/agents/*.json` (pure; file reading injected) | `studio_files`, `studio_paths` |
| `studio_chat.py` | `ChatBridge`: the Chat_Process's start and stop, its threads, the lifecycle of [Chat_Bridge](#chat_bridge), the Conversation, the Turns, the event log and the long-poll; the process start is injectable, so tests run the Chat_Stand_In, and an optional wire observer is set only by the Live_Check harness | `studio_kiro_cli`, `studio_jsonrpc`, `studio_permissions`, `studio_saved_rules`, `studio_runner` |
| `studio.html` | The page, a template: the server fills in the token, the nonce, the instance and the system | |
| `Assets/studio.js` | The page's UI module: routing, polling, views, notices, copy helper, checklist, and the three buttons' send-or-copy choice | |
| `Assets/studio-chat.js` | The Chat_Panel: the chat long-poll, the transcript, Send, Stop, New chat and the plain messages; all text through `textContent` | |
| `Assets/studio-view3d.js` | The 3D view (three.js and `OrbitControls` through the import map) | three.js 0.160.0 |
| `Assets/studio.css`, `Assets/kiro-chat.svg`, `Assets/favicon.svg`, `Assets/printers.json` | Styles, the original drawing of Kiro's chat, the icon, the Printer_List | |
| `tests/` | `conftest.py`, `test_studio_*.py`, `chat_stand_in.py` (the Chat_Stand_In) and `chat_scenarios/*.json`, `live_check.py` (the Live_Check harness, run by hand once; see [Live_Check](#live_check-with-the-real-kiro-cli-req-239)), `requirements.txt` (Hypothesis, pytest), `mypy.ini` | |

The SDK names Mold & Magic imports, and nothing else from the SDK: `load_design`, `build_design`, `DesignError`,
`RULES`, and for type annotations `Design`, `BuildResult` and `Problem`, all in `shapein3d.parts.__all__`; plus
`shapein3d.geometry.measure_mesh` (Q1). It never imports a module whose name starts with `_`, also not under
`typing.TYPE_CHECKING`. Where a function needs a mesh, it takes the `BuildResult` and iterates over it, so `Mesh3D` is
never named. It runs `python -m shapein3d.parts check`, the public command, as a child process.

### Importable, linted and type-checked

- **Tests import the modules** through `tests/conftest.py`, which puts `my_apps/MoldAndMagic` first on `sys.path` (as
  `tests/test_real_world_workflows.py` does for its examples). The test files are named `test_studio_*.py` and the
  folder has no `__init__.py`, so pytest imports them as top-level modules whose names clash with no other test file.
- **Ruff** covers `my_apps/` only when it is named: `python -m ruff check --config pyproject.toml . ../../examples
  ../../my_apps/MoldAndMagic` from `packages/shapein3d-sdk` (Req 23.2). The SDK's configuration applies: rules E4, E7, E9, F,
  W, B and UP, line length 140. Its `per-file-ignores` pattern `tests/**` is relative to `packages/shapein3d-sdk`, so
  Mold & Magic's tests are held to every rule, B and UP included.
- **compileall** likewise: `python -W error -m compileall -q src tests scripts benchmarks ../../examples
  ../../my_apps/MoldAndMagic`.
- **mypy** does not reach `my_apps/`: `scripts/check_types.py` runs mypy with `files = ["src", "scripts"]` from the
  SDK's `pyproject.toml`. Mold & Magic gets its own strict check, which changes nothing in the SDK's gate or baseline:
  `python -m mypy --config-file my_apps/MoldAndMagic/tests/mypy.ini` from the repository root. The configuration sets
  `strict = True`, `python_version = 3.12`, the `pydantic.mypy` plugin, `mypy_path` and `files` to Mold & Magic folder
  (through `$MYPY_CONFIG_FILE_DIR`), `exclude` for `tests/`, `follow_imports = silent` (the SDK is analysed for its
  types; its baseline errors are not reported) and `ignore_missing_imports` for `manifold3d.*`. Mold & Magic has no
  baseline: every error is fixed.
- **`main.py` and old Pythons.** `main.py` must parse on Python 3.6 or later, so it uses only annotations that exist at
  run time on 3.6 (`-> int`, `-> str`, `-> bool`), no `X | None`, no walrus, no `match`. It compares
  `sys.version_info[:2]` with a module constant, which also keeps ruff's UP036 (outdated version block) from flagging
  the check.

### Start, single instance and stop

```mermaid
sequenceDiagram
    participant S as Shell (cmd, PowerShell or sh)
    participant L as main.py --hook
    participant D as Server (detached)
    participant F as state.json
    participant B as Browser
    S->>L: start (JSON on stdin, never read)
    L->>L: bind test, then GET /api/identity on the known ports
    alt this repository's Mold & Magic answers
        L-->>S: one line with its address, exit 0, no browser
    else no Mold & Magic
        L->>D: start pythonw main.py --serve --launch ID (detached, no window, null stdio)
        D->>D: bind the first free port of 8731 to 8741 (exclusive)
        D->>F: write port, pid, instance, token and launch ID
        L->>F: read every 100 ms until the launch ID appears (at most 8 s)
        L->>D: GET /api/identity
        L->>B: open http://127.0.0.1:port/
        L-->>S: one line with the address, exit 0
    end
```

**Finding a running Mold & Magic.** The Launcher reads the port from the Studio_State, then tries that port and 8731 to
8741. For each port it first tries to bind it: success means nothing listens there, so the socket is closed at once
(0.3 ms instead of a 2 s refused connection). Otherwise it sends `GET /api/identity` to `127.0.0.1:<port>` with a
1.5 s timeout. A Mold & Magic of this repository answers `{"app": "shapein3d-studio", "repository": R}`, where R is the first
16 hex digits of the SHA-256 of the repository's resolved path (case-folded on Windows). The URL always uses
`127.0.0.1`, never `localhost` (4.5 s for a refused connection).

**Starting.** The server tries 8731 to 8741 in order. On Windows the socket gets `SO_EXCLUSIVEADDRUSE` and no
`SO_REUSEADDR` (the class sets `allow_reuse_address = False`); on POSIX it gets `SO_REUSEADDR`. A port that cannot be
bound (in use, or refused by the system) is asked for its identity: if this repository's Mold & Magic answers, the new server
exits with code 3 and writes nothing, so two launches at the same moment end with one server. Otherwise it tries the
next port. With all 11 ports taken it logs the reason and exits with code 4. Once bound, it starts serving at once,
writes the Studio_State (port, pid, instance, token, launch ID, start time), and only then imports `shapein3d.parts`
and starts the watcher, the engine check and the Chat_Bridge (Q9), so the identity answers within milliseconds of the
bind. A server that exits with code 3 or 4 never starts a Chat_Process, so two launches at once give one
Chat_Process.

**Detaching** (`--background` and `--hook`). The Launcher starts `main.py --serve` with a list of arguments, never a
shell, with stdin, stdout and stderr on the null device and `close_fds=True`, so no shell or hook runner waits for an
inherited pipe:

- Windows: the `pythonw.exe` next to `sys.executable` (falling back to `sys.executable`), with `DETACHED_PROCESS |
  CREATE_NEW_PROCESS_GROUP | CREATE_NO_WINDOW` and first also `CREATE_BREAKAWAY_FROM_JOB`. If the system refuses the
  breakaway (a job that does not allow it), it starts again without it.
- POSIX: `sys.executable` with `start_new_session=True` (a new session, so no SIGHUP and no process-group kill).

It then waits at most 8 s for the launch ID in the Studio_State and the identity, opens the browser
(`webbrowser.open`), prints one line and exits. With `--hook` the whole run ends within 9.5 s (a monotonic deadline):
if the server is still starting, the line says to open the address in a moment.

**Child processes of the server** (the check command, the build worker) get `CREATE_NO_WINDOW` on Windows (no console
window ever opens) and `start_new_session=True` on POSIX (the whole group can be killed).

**Stopping.** `--stop` finds the running Mold & Magic and sends `POST /api/stop` with `Origin: http://127.0.0.1:<port>` and
the token from the Studio_State (Req 2.2 applies to this request too). The server answers, then shuts down in this
order: it stops answering chat routes, stops the Chat_Process as in Req 30.1 (see [Closing chat](#closing-chat): at
most 10 s, then the process tree is ended), stops the watcher, kills a running build worker, leaves a running check
command to finish on its own (it writes only that pack's check files), removes `server` from the Studio_State and
exits. The Launcher waits up to 15 s for the port to become free (the 10 s of Q21 plus a margin), prints "ShapeIn3D
Mold & Magic has stopped." and exits with 0. If no Mold & Magic runs, it prints "Mold & Magic is not running." and exits with
0. The same shutdown runs when the server ends after an error it catches (Q10).

**Foreground mode** (`main.py` without options). The server runs in the Launcher's own process. The console shows two
lines: "Mold & Magic is running at http://127.0.0.1:8731/" and "Keep this window open while you use it. To stop
Mold & Magic, press Ctrl+C or close this window." Ctrl+C raises `KeyboardInterrupt` in `serve_forever`, which is caught:
the server shuts down as above, chat first, and only then the console shows "Mold & Magic has stopped." (Req
30.3). The Chat_Process does not see the Ctrl+C itself, because it has its own hidden console (Windows) or session
(POSIX). Closing the window: on Windows a console handler registered with `SetConsoleCtrlHandler` (through `ctypes`)
catches `CTRL_CLOSE_EVENT`, `CTRL_LOGOFF_EVENT` and `CTRL_SHUTDOWN_EVENT` and shuts down the same way, but Windows ends
the process about 5 s after a close event, which is shorter than the 10 s of Q21. So after a close event the chat step
waits at most 3 s after closing the Chat_Process's input, then ends the job; if Windows ends the server first, the job
object's "kill on job close" ends the Chat_Process tree with it. On POSIX, SIGHUP and SIGTERM run the full shutdown. No
request log reaches the console: `log_message`, `log_error` and `handle_error` write to the Studio_Log, and
`sys.excepthook` and `threading.excepthook` write the details there and print one plain line.

**Restart with the `.venv` Python** (in `main.py`). When the running Python is older than 3.12 or cannot find
`shapein3d.parts`, and `.venv/Scripts/python.exe` (Windows) or `.venv/bin/python` exists and is not the running
interpreter: on POSIX `os.execv` replaces the process; on Windows `subprocess.call` runs it with the same arguments
while the parent ignores Ctrl+C, and the parent exits with the child's code. Without that Python it prints "ShapeIn3D
Mold & Magic needs its setup first: run setup.bat (Windows) or sh setup.sh (macOS and Linux) in the repository folder, then
start Mold & Magic again." and exits with 1 (with 0 in `--hook` mode, which never fails the hook).

### Start_Hook

`.kiro/hooks/start-studio.json`, in the v1 format:

```json
{
  "version": "v1",
  "hooks": [
    {
      "name": "Start Mold & Magic",
      "description": "When a session starts, start Mold & Magic in the background if it is not running, and print its address. One command serves every system: cmd.exe runs only its first part (';' does not separate commands there, and main.py --hook ignores the rest); PowerShell and sh run every part, the part for the other system is not found, and 'exit 0' ends the command with success.",
      "trigger": "SessionStart",
      "action": {
        "type": "command",
        "command": ".venv\\Scripts\\python.exe my_apps\\MoldAndMagic\\main.py --hook ; .venv/bin/python my_apps/MoldAndMagic/main.py --hook ; exit 0"
      },
      "timeout": 15
    }
  ]
}
```

`--hook` reads no input and gives its children null stdin (Req 18.8), ignores the extra arguments cmd.exe passes
(`;`, `.venv/bin/python`, ..., `exit`, `0`), opens the browser only when it starts Mold & Magic (Q5), prints exactly one
line and always exits with 0 within 9.5 s. Kiro receives that line (Req 18.6). Without `.venv` (setup not run), cmd.exe
reports the program as not found, PowerShell and sh find neither part; each ends in under 2 s (Req 18.7).

Verification, since it is not known which shell Kiro uses for hook commands:

1. Done during the design (2026-11-30): the probe above, in cmd.exe, Windows PowerShell 5.1 and WSL sh.
2. In the tasks: the same command with the real `main.py --hook --no-browser` in cmd.exe, Windows PowerShell and, when
   present, PowerShell 7; and in WSL `sh` and `bash` from a temporary folder whose `.venv/bin/python` is a stand-in
   script that records its arguments. Each must exit with 0, print exactly one line, return within 10 s and leave the
   server running after the shell has ended.
3. In a real Kiro session: open the folder, check that Mold & Magic starts, the browser opens once and the address
   line is in the session's context; start a second session and check that nothing opens and the line is printed
   again. The task records which result came from which check.

### When Kiro saves a design

```mermaid
sequenceDiagram
    participant K as Kiro
    participant P as packs/OB1_x
    participant W as Watcher
    participant H as HistoryKeeper
    participant B as BuildManager
    participant G as Page
    K->>P: save design.json
    W->>P: look (every 0.5 s): size or time changed
    W->>H: new content: write history/v0004.json, log version 4
    W->>B: queue version 4 (the open pack first)
    G->>W: GET /api/overview (every second)
    Note over G: "Kiro is working…", the previous 3D view with a spinner
    B-->>G: meshes, size and volume of version 4
    K->>P: check: remove report.txt, write part.stl and preview.html, then report.txt
    W->>H: a Current_Report: the result of version 4
    W-->>G: event, shown as a Notice
```

### Chat_Bridge

The Chat_Bridge lives in the server process and owns at most one Chat_Process at a time. A Conversation is one
Chat_Process and the one session that `session/new` made in it; a new Conversation always means a new Chat_Process
(Req 25.6), and a Chat_Process never serves a second Conversation.

#### Start and one Turn

```mermaid
sequenceDiagram
    participant P as Page (Chat_Panel)
    participant S as Server (Chat_Bridge)
    participant K as Chat_Process
    S->>S: find the Kiro_CLI (Req 26.1)
    S->>K: start [cli, "acp", "--agent-engine", "v3"], cwd = repository, no shell, pipes
    S->>K: initialize (protocolVersion 1, fs and terminal false)
    K-->>S: result (agentCapabilities, authMethods)
    S->>K: session/new {"cwd": repository, "mcpServers": []}
    K-->>S: result (sessionId, configOptions with autopilot "on", _meta.kiro.presetStores)
    S->>K: session/set_config_option {sessionId, configId "autopilot", value "off"}
    K-->>S: result (configOptions with autopilot "off")
    Note over S: Chat_Available; saved rules found, so one line in the Chat_Panel
    P->>S: POST /api/chat/send {"kind": "make"}
    S->>K: session/prompt {sessionId, prompt [{type "text", text "/design-interview"}]}
    K-->>S: session/update agent_message_chunk (several)
    S-->>P: long-poll answers with the chunk events, in order
    K->>S: session/request_permission (fs_write packs/OB3_aa_holder/design.json)
    S->>S: decide(request): allowed
    S-->>K: outcome selected, the allow_once option
    K-->>S: session/update session_info_update turn_completion (credits)
    K-->>S: response {"stopReason": "end_turn"}
    S-->>P: reply complete, Credits_Line "0.04 credits"
```

#### Lifecycle

```mermaid
stateDiagram-v2
    [*] --> NotFound: no Kiro_CLI at either location
    [*] --> Starting: Kiro_CLI found
    Starting --> Ready: Autopilot confirmed off (saved rules only add a line)
    Starting --> SignedOut: session/new answers Authentication required
    Starting --> Failed: cannot start, process ended, 120 s passed, or Autopilot not off
    Ready --> InTurn: the person sends a message
    InTurn --> Ready: session/prompt response or error
    InTurn --> SignedOut: the prompt answers Authentication required
    InTurn --> Cancelling: Stop
    Cancelling --> Ready: session/prompt response
    Cancelling --> Ending: no response 30 s after session/cancel
    Ready --> Resecuring: config_option_update shows Autopilot on
    InTurn --> Resecuring: Autopilot on (the Turn is cancelled)
    Cancelling --> Resecuring: Autopilot on
    Resecuring --> Ready: Autopilot confirmed off again
    Resecuring --> Failed: not confirmed within 120 s
    Ready --> Failed: the process ends
    InTurn --> Failed: the process ends
    Cancelling --> Failed: the process ends
    Ready --> Ending: New chat, or Mold & Magic stops
    InTurn --> Ending: Mold & Magic stops
    SignedOut --> Starting: Start chat again
    Failed --> Starting: Start chat again
    Ending --> Starting: New chat
    Ending --> Failed: after a cancel timeout
    Ending --> Stopped: Mold & Magic stops
    Stopped --> [*]
```

Mold & Magic is Chat_Available exactly in Ready, InTurn and Cancelling. Entering SignedOut or Failed stops a Chat_Process
that still runs, as in [Closing chat](#closing-chat); entering Ending ends a running Turn as "lost" unless it already
ended. Each state has one line in the Chat_Panel (Req 26.6, within 2 s through the long-poll); the Studio_Log gets the
transition with its reason code and, for a failure, the details.

| State (reason) | Chat_Panel line | Offered |
|---|---|---|
| NotFound | "Kiro chat needs the Kiro CLI. Install it with this command, run `kiro-cli login` in a terminal, then restart Mold & Magic. Until then, the buttons copy your message for Kiro's chat." and the command for this system: in Windows PowerShell `irm 'https://cli.kiro.dev/install.ps1' \| iex`; on macOS and Linux `curl -fsSL https://cli.kiro.dev/install \| bash` (Req 26.2) | Copy the command |
| Starting | "Starting Kiro chat…" with a spinner; after 30 s it adds "This can take up to 2 minutes." (Req 26.5) | |
| SignedOut | "Sign in to Kiro: run `kiro-cli login` in a terminal, then click Start chat again. Until then, the buttons copy your message for Kiro's chat." (Req 26.3) | Start chat again, copy `kiro-cli login` |
| Ready | "Kiro chat is ready. Every message spends Kiro credits." | Send, New chat |
| InTurn | "Kiro is thinking…" with a spinner (Req 29.1) | Stop |
| Cancelling | "Stopping…" with a spinner | |
| Resecuring | "Kiro chat is paused: Kiro's Autopilot was turned on, so Mold & Magic is turning it off again." (Q22) | |
| Ending | "Closing Kiro chat…" | |
| Failed (`start_failed`) | "Kiro chat could not start. Click Start chat again; if it keeps failing, update the Kiro CLI. The buttons copy meanwhile." | Start chat again |
| Failed (`start_timeout`) | "Kiro chat did not start within 2 minutes. Check your internet connection, then click Start chat again. The buttons copy meanwhile." | Start chat again |
| Failed (`exited`) | "Kiro chat stopped unexpectedly. Click Start chat again; your objects are safe. The buttons copy meanwhile." (Req 25.16) | Start chat again |
| Failed (`autopilot`) | "Kiro chat is off: Mold & Magic could not turn Kiro's Autopilot off. Click Start chat again, or use the copy buttons." (Req 27.1) | Start chat again |
| Failed (`cancel_timeout`) | "Kiro did not stop within 30 seconds, so Mold & Magic closed this chat. Click Start chat again." (Req 29.4) | Start chat again |
| Failed (`protocol`) | "Kiro chat could not start: the Kiro CLI answered in a way Mold & Magic does not understand. Update the Kiro CLI, then click Start chat again." | Start chat again |

Details of the start:

- **Deadline.** One 120 s deadline covers the process start, `initialize`, `session/new` and the Autopilot change
  (Q21, Req 26.4). The measured range is 8 s to more than 120 s, so a slow machine can reach it; Start chat again
  tries again.
- **Signed_Out.** An error answer whose `code` is -32000 and whose `message` starts with "Authentication required"
  (the observed text is "Authentication required. Not logged in. …", `acp_signed_out.log`) counts as Signed_Out, on
  `session/new` or on `session/prompt` (Req 26.3). Any other error is a plain
  failure. Mold & Magic never sends `authenticate` and never runs `kiro-cli login` (Req 26.7).
- **Autopilot.** The `autopilot` option of the `session/new` answer must exist; the Chat_Bridge sends
  `session/set_config_option` with `value` `"off"` and counts Autopilot as off only when the answer's
  `configOptions`, or a later `config_option_update`, shows `currentValue` `"off"` (Req 27.1). An option list without
  `autopilot`, an error answer, or no confirmation before the deadline gives Failed (`autopilot`). A
  `config_option_update` that shows `on` after the confirmation moves to Resecuring (Q22, Req 27.2).
- **Saved permission rules.** When `session/new` answers without error, and before the Autopilot change, the
  Chat_Bridge runs the [Saved_Permission_Rule finder](#saved_permission_rule-finder) on the answer and on the
  repository's Kiro settings files (Q20). When it finds a rule, the Conversation gets the one Mold & Magic line "Kiro has
  saved permission rules Mold & Magic can't see" right after its "New chat: …" line (Req 27.9). Finding rules never
  makes a failure or changes the state: the start goes on to the Autopilot change and Ready as usual (Req 27.13). A
  missing `presetStores`, a store whose `read.ok` is not true, or a settings file that cannot be read adds no line by
  itself (Req 27.14); the Studio_Log records it.
- **Nothing else is sent** (Req 25.15): no `session/load`, `session/set_mode`, `authenticate`, `_kiro/...` method or
  policy preset. Mold & Magic's `session/new` params are exactly `{"cwd": <repository root>, "mcpServers": []}`
  (Req 25.4). The CLI still loads the workspace's `.kiro/settings/mcp.json`, which is how fetch and Context7 become
  available.

#### Streaming to the page

Every change to the Conversation appends an event with the next sequence number: `state`, `message` (a new person,
Kiro or Mold & Magic message), `chunk` (text appended to a Kiro reply), `action` (a Permission_Request decided, Req 27.7 and
27.11), `done` (a reply ended, with its plain message and Credits_Line) and `conversation` (a new Conversation began).
The page keeps a cursor (the Conversation id and the last sequence number) and calls `POST /api/chat/poll` in a loop,
whether the Chat_Panel is open or not, because the three buttons and the welcome checklist follow the chat's state
(Req 26.6):

- With events after its cursor, the answer comes at once; otherwise the server waits on the condition variable for up
  to 20 s (below the 30 s socket timeout), then answers with no events. After the first new event it waits 100 ms more
  to gather chunks. So a chunk reaches the page within about 0.2 s of its arrival at the server (Req 25.7).
- With no cursor, a cursor of another Conversation, or a cursor older than the oldest kept event, the answer is a
  snapshot: every message of the current Conversation, the Kiro reply streamed so far, the state, and the next
  sequence number. A reloaded page therefore shows the Conversation and goes on streaming (Q17, Req 30.5).
- The event log keeps the last 5,000 events or 4 MB, whichever is smaller; the snapshot covers anything older. The
  Conversation's messages stay in memory until the Conversation ends (Q18).

#### Closing chat

When Mold & Magic stops (Ctrl+C, closing the console window, `main.py --stop`, or the server ending after an error it
catches; Q10), and when the person clicks New chat or Start chat again while no Turn runs (Q11), the Chat_Bridge:

1. Moves to Ending, so chat routes answer "Closing Kiro chat…" and nothing new is sent.
2. If a Turn runs: answers every pending Permission_Request with the outcome `cancelled` and sends `session/cancel`
   (Req 30.1); it does not wait for the prompt's response.
3. Lets the writer send what it has queued (at most 1 s), then closes the Chat_Process's standard input.
4. Waits up to 10 s for the process to end (Q21; 3 s after a Windows console close event, see
   [Start, single instance and stop](#start-single-instance-and-stop)).
5. Ends the process tree, also when the process ended by itself, so no program it started keeps running (Req 30.2):
   on Windows `TerminateJobObject` on its job, then closing the job handle; on POSIX `os.killpg` with SIGTERM, and
   SIGKILL 2 s later for any process of the group still alive.
6. Waits for the reader and stderr threads to reach the end of their pipes, records "lost" for a Turn that had not
   ended, and logs the end with the exit code and the time it took.

The Launcher prints its one-line stop message only after step 6 (Req 30.3). If the server itself is killed, no step
runs: on Windows the job object ends the Chat_Process tree when the server's last handle closes; on POSIX the
Chat_Process sees its input close and is expected to end by itself, as the requirements' probe observed (4.8 s).

A restart of Mold & Magic is a new server process, so it starts a fresh Chat_Process and Conversation with `session/new`
and never loads an earlier session (Req 30.4). Packs, History and the Studio_State are untouched by chat, so they are
kept (Req 30.8). A new Conversation's transcript starts with Mold & Magic line "New chat: Kiro knows your objects from
their files, not from the earlier chat."

## Components and Interfaces

### Launcher

| Command | Does | Exit code |
|---|---|---|
| `main.py` | Reuse a running Mold & Magic (open its page, print its address) or run the server in this console (foreground) | 0 |
| `main.py --background` | Reuse (and open the page) or start a detached server, open the page, print the address, return within 10 s | 0, or 1 with a plain line |
| `main.py --hook` | As `--background`, but no browser when Mold & Magic already runs; ignores extra arguments; one line; always 0 | 0 |
| `main.py --stop` | Stop the running Mold & Magic | 0, or 1 when it does not answer |
| `main.py --check-engine` | The engine check of Req 13.2 in this process, for the setup scripts | 0 works, 1 does not |
| `main.py --serve --launch ID` | Internal: run the server detached; only `--background` and `--hook` use it | 0, 3 (already running), 4 (no free port) |
| `--port N`, `--no-browser` | First port to try (default 8731) and no browser, for tests and for people who want them | |

An unknown option prints one plain line ("Unknown option --x. Start Mold & Magic with: <command>") instead of
argparse's usage text.

### Request gate

Every request goes through these checks before routing; a refused request changes nothing.

| Check | Rule | Answer when it fails |
|---|---|---|
| Host | Exactly `127.0.0.1:<port>` or `localhost:<port>` (host part case-insensitive); a missing Host is refused | 403, `text/plain`: "This address is not Mold & Magic's. Open http://127.0.0.1:<port>/ instead." |
| Path | Only `/`, `/assets/<name>` and `/api/...`. Every segment uses only letters, digits, `_`, `-` and `.`; `.` and `..` segments, `%`, `\`, `//`, control characters and an absolute-form target are refused before any parsing | 404 plain text ("There is no such page in Mold & Magic. Go back to My objects.") |
| Method | GET for pages and data, POST for changes; every `/api/chat/...` route, reading ones included, accepts only POST (Req 2.11); anything else, OPTIONS included, gets 405 with no CORS header | 405 |
| Sec-Fetch-Site | For `/api/...`: refused when present and not `same-origin` or `none` | 403 JSON |
| Origin | For POST: exactly `http://127.0.0.1:<port>` or `http://localhost:<port>` | 403 JSON |
| Token | For POST: header `X-Studio-Token` equal to this start's token (`secrets.token_urlsafe(32)`), compared with `hmac.compare_digest` | 403 JSON |
| Body | For POST: `Content-Type: application/json`, a `Content-Length` of at most 65,536 (no chunked body), strict JSON object | 415, 411, 413, 400 JSON |
| Pack | A `<pack>` segment must match `^OB[1-9][0-9]*_[a-z0-9_]+$` (at most 255 characters), and `pack_dir` must resolve it (links followed) to a folder whose parent is the resolved `packs/` and whose name is exactly the segment | 404 JSON |

Every response carries `Content-Security-Policy: default-src 'none'; script-src 'self' 'nonce-<n>'
https://cdn.jsdelivr.net/npm/three@0.160.0/; style-src 'self'; img-src 'self'; connect-src 'self'; base-uri 'none';
form-action 'none'; frame-ancestors 'none'`, `X-Frame-Options: DENY`, `X-Content-Type-Options: nosniff`,
`Referrer-Policy: no-referrer`, `Cross-Origin-Resource-Policy: same-origin` and, for `/api/...`,
`Cache-Control: no-store`. No `Access-Control-Allow-*` header is ever sent (Req 2.3). The nonce is new for each page
response and only the inline import map uses it; the page's own scripts come from `/assets/` ('self'). With
`style-src 'self'`, the scripts set styles through the CSSOM (`element.style`), never through `style` attributes.

The static files are an allow-list made at start: `studio.html` for `/`, and each file directly in `Assets/` whose
name matches `^[a-z0-9][a-z0-9_.-]*\.(js|css|svg|json)$`, with a fixed content type per extension. No other file is
served (Req 2.5).

### HTTP API

JSON bodies use UTF-8. A refusal or failure answers `{"error": {"code": "<stable id>", "message": "<Plain_Message
with the next step>"}}`; the page shows only `message`, never the status code.

| Method and path | Request | Success | Refusals and failures |
|---|---|---|---|
| `GET /` | | 200 the Studio_Page | Host: 403 |
| `GET /assets/<name>` | | 200 the file | 404 |
| `GET /api/identity` | | 200 `{app, repository, instance, pid, port}` | |
| `GET /api/overview` | query: `view=list` or `object`, `pack`, `old` (version number shown), `started` (highest OB number when Make something new or Fix something broken was sent in the Chat_Panel or copied), `since` (last event id) | 200 Overview | 400 `bad_query` |
| `GET /api/packs/<pack>` | | 200 Pack view; queues the current version's build | 404 `no_such_pack` |
| `GET /api/packs/<pack>/versions/<n>` | | 200 Old version view; queues that version's build | 404 `no_such_version` |
| `GET /api/packs/<pack>/meshes/<sha256>` | | 200 Meshes when built; 202 `{"state": "building"}` while it builds | 404 `no_such_version`; 409 `cannot_show` (does not load, too large, build failed) |
| `GET /api/packs/<pack>/part.stl` | | 200 `model/stl`, `Content-Disposition: attachment; filename="<pack>.stl"` | 409 `not_ready` (Print_Gate) |
| `GET /api/printers` | | 200 Printer_List | 500 `printer_list_broken` |
| `POST /api/packs/<pack>/check` | `{}` | 202 `{"checking": true}` | 409 `already_checking`, 409 `no_design` |
| `POST /api/packs/<pack>/approve` | `{"sha256": "<64 hex>"}` (the version on screen) | 200 `{"approved": true, "already": false, "version": n}` | 409 `not_ready`, 409 `design_changed`, 409 `files_not_usual`, 409 `files_changed`, 500 `write_failed` |
| `POST /api/packs/<pack>/open-in-slicer` | `{"slicer": "bambu-studio"}` (or another id) | 200 `{"opening": "Bambu Studio"}` | 409 `not_ready`, 404 `no_such_slicer`, 500 `slicer_failed` (offers Download STL) |
| `POST /api/settings` | any of `theme` (`system`, `light`, `dark`), `slicer` (an id or null), `lastPack` (a pack name or null), `welcome` (`kiroLogin`, `skipped`, `reopened` booleans) | 200 the settings | 400 `bad_setting` |
| `POST /api/printer` | `{"choice": "list", "id": ...}`, `{"choice": "custom", "bed": [x, y, z], "nozzle": n}` or `{"choice": "unknown"}` | 200 the saved printer | 400 `bad_printer` (with the ranges), 500 `write_failed` |
| `POST /api/stop` | `{}` | 200 `{"stopping": true}` | |
| `POST /api/chat/poll` | `{"conversation": "<id>" or null, "after": <sequence number> or null}` | 200 Chat poll answer (at once when events after the cursor exist, otherwise within 20 s; a snapshot when the cursor is missing, from another Conversation or too old) | 400 `bad_chat_request` |
| `POST /api/chat/send` | `{"kind": "message", "text": "..."}`, `{"kind": "make"}`, `{"kind": "repair"}` or `{"kind": "change", "pack": "<pack>", "text": "..."}` | 202 `{"turn": <id>, "message": <id>}` | 409 `chat_not_available` (with the state's line), 409 `turn_running`, 400 `empty_message`, 400 `message_too_long`, 404 `no_such_pack` |
| `POST /api/chat/stop` | `{}` | 202 `{"stopping": true}` | 409 `no_turn` |
| `POST /api/chat/new` | `{}` (New chat, or Start chat again) | 202 `{"starting": true}` | 409 `turn_running`, 409 `chat_closing`, 409 `cli_not_found` (restart Mold & Magic after installing) |

The plain messages of these refusals are in [Error Handling](#error-handling). Every chat route passes the whole request
gate (Host, path, POST only, Sec-Fetch-Site, Origin, token, JSON body of at most 64 KB), so another web page or
another computer can neither read the Conversation nor send to Kiro (Req 2.11, 27.12). The server builds the text that
goes to Kiro from `kind` and the person's text (see
[The three buttons and the Chat_Panel](#the-three-buttons-and-the-chat_panel)), so the button texts live in one tested
Python function.

### Watcher and pack status

The watcher looks at every pack every 0.5 s (Req 7.1). For each file it reads `os.stat` (`st_mtime_ns`, `st_size`,
file id) and reads the file again only when that changed. A changed `design.json` is read (at most 1,000,001 bytes),
hashed with SHA-256, and loaded with `load_design` on the pack folder; the bytes are read again afterwards and the look
is repeated when they changed in between, so the hash and the load always describe the same content. A file that
cannot be read for a moment (for example a sharing violation while the check command replaces it) keeps its last good
snapshot and is read again at the next look (Req 7.8).

From a loaded `Design` the watcher keeps only the facts the checks need: whether it names a printer (and its `bed` and
`nozzle`), has a `hole` or `slot` feature, a component, a join or an `arm` feature, and the part names in order.

Definitions, with file times in nanoseconds and `now` from an injectable clock:

| Term | Rule |
|---|---|
| Current_Report | `report.txt` exists and its `st_mtime_ns` is at least that of `design.json` |
| Pending | `design.json` loads and there is no Current_Report |
| Kiro_Working | Pending and `now - design.json time < 900 s` |
| Not_Checked | Pending and `now - design.json time >= 900 s` |
| Report missing | While `report.txt` has been missing for less than 10 s after the last look that saw it, the snapshot keeps the last report (Req 7.4) |
| Maybe earlier (A2) | For each pack the watcher counts the Versions recorded since the last report appeared. When a new report appears, it is marked "maybe for an earlier version" if that count is more than 1, and the count starts again at 0. A report written by a Check it now that started on the same SHA-256 that `design.json` still has is never marked. |
| Checking | A Check it now started by Mold & Magic is running for this pack |

The card state (Req 3.3) is decided in this order:

```mermaid
flowchart TD
    A{design.json exists?} -- no --> ND["No design yet"]
    A -- yes --> B{loads?}
    B -- no --> CR["Can't be read"]
    B -- yes --> C{Current_Report?}
    C -- no --> D{"changed less than 15 min ago?"}
    D -- yes --> KW["Kiro is working…"]
    D -- no --> NC["Not checked yet"]
    C -- yes --> E{first line}
    E -- "PASSES EVERY CHECK" --> PA["PASSES"]
    E -- "FAILS: n findings" --> FA["FAILS: n"]
    E -- "cannot be read or invalid" --> NC
```

"Approved" is added when the current Version counts as approved (Req 10.6).

**Approval counting.** In `answers.json`, a checkpoint 2 approval is an entry whose `stage` is exactly
`"checkpoint 2"` and whose `answer` is a string that starts with "Approved" (ignoring case and leading spaces). The
current Version is approved when one such entry contains its first 12 hex digits, or when one contains no 12-hex-digit
run at all (an approval made outside Mold & Magic) and the current Version is Version 1 of the History (A3). OB1 and OB2
therefore count as approved until their design changes.

**Print_Gate** (Req 9.1, 9.3): `design.json` loads, there is a Current_Report whose first line is exactly `PASSES
EVERY CHECK` and that is not "maybe earlier", and `part.stl` exists with a `st_mtime_ns` at least that of
`design.json`. The function is pure; the approve, open-in-slicer and download handlers call it again on facts read
from disk at that moment (Req 9.4). `part_NOT_OK.stl` is never served or passed to a slicer (Req 9.5).

**Next_Step_Line.** `next_step(situation)` returns the line of the first matching row of the requirements' table.
The page sends its own facts with each poll (`view`, `pack`, `old`, `started`), and the server adds the welcome
checklist, the packs, the pack's status and whether Mold & Magic is Chat_Available, so the whole table lives in one
Python function that the tests check row by row. Row 2 holds while the highest OB number in `packs/` is at most the
`started` value, because a new pack always takes the next number; its line is "Answer Kiro's questions in the chat
panel" while Mold & Magic is Chat_Available and "Paste it into Kiro's chat (Ctrl+V), then answer Kiro's questions"
otherwise. The overview carries only that line, never chat text or state, so it stays a GET outside Req 2.11. On a
Mac, the page shows Cmd+V where the line says Ctrl+V, as Req 11.6 does. The two situations without a row of their own
use the wording the person confirmed below the table: a failed 3D build with a readable Report takes the line of the
first matching row of 11 to 16 (the build failure shows as a Notice), and an unreadable Report with a loading
`design.json` takes row 10's line, "Click Check it now".

**Events and Notices.** The first look after the start sets the baseline and raises no event. Afterwards, a new pack
and each new Current_Report (a changed report time or content while the report is current) add an event with an
increasing id to a list of the last 50. Each event carries two texts made in Python: `ifOpen` (Req 15.1 to 15.3) and
`ifOther` (Req 15.4, which names the object and goes with an Open button). The page picks one by whether that pack is
open. The short reason comes from the first finding's rule in the Wording table, or "a check failed" for a rule the
table does not have.

**Revision.** The watcher raises a number whenever any snapshot or any status changes, including a status that changes
only with time (Kiro_Working becoming Not_Checked, a missing report passing 10 s). The page fetches the pack view
again only when the revision changed.

### HistoryKeeper

Files in `packs/<pack>/history/`:

- `vNNNN.json`: the exact bytes of Version N (`v0001.json`, ..., `v10000.json` past 9999). It is created with mode
  `"xb"`, so an existing file can never be overwritten, then flushed and synced.
- `history.jsonl`: the append-only log, one JSON object per line (see [Data Models](#data-models)). Each line is
  written with one `write` in append mode, then flushed and synced. A last line torn by a crash is skipped when read,
  and the next line starts on a new line.

No History file is named `design.json` or ends with it, and none matches a hook matcher (Req 8.10, 22.12).

On each look of a pack that has a `design.json` whose content could be read:

1. If the SHA-256 differs from the newest Version in the log (or the log has none, Req 8.3), it writes the next copy
   and appends a `version` line (Req 8.1). The next number is one more than the highest number in the log and in the
   copy file names, so a copy left without its log line by a crash is never overwritten. Equal content leaves the
   History as it is (Req 8.2).
2. If the previous newest Version had no result, it appends `{"result": "not_checked"}` for it (Req 8.6).
3. If the new Version does not load, it appends its result at once: `cant_be_read` with the problems' plain text
   (Req 8.5).
4. If the newest Version has no result and the pack has a Current_Report that could be read, it appends that report
   as the result: `passes`, or `fails` with its finding lines, plus `maybe_earlier` (Req 8.4).

A result is never written twice and no line is changed (Req 8.9). Records survive restarts because the keeper reads
`history.jsonl` when it first looks at a pack; a pack that changed while Mold & Magic was not running gets a new Version
at the first look, and the Version it replaced is recorded as `not_checked` (the requirements' known limit). If the
History cannot be written (read-only folder, full disk), the keeper logs the reason, keeps working in memory for that
pack, and the History list says so in plain words; Approve then refuses, because it needs the Version number.

The History list (Req 8.7) shows the Versions newest first with their number, time and result. For a Version whose
previous Version failed, and which has a `passes` or `fails` result itself, it lists the checks fixed (rules with
findings before and none now) and the checks still failing (rules with findings in both), by their titles.

### BuildManager and worker

- **Queue.** Requests are keyed by SHA-256. The open pack's current Version goes first, then other requests in the
  order they came. A SHA-256 that is cached, running or queued is not queued again. One worker runs at a time.
- **Cache.** In memory, least recently used first out, at most 8 results or 256 MB of payload. Results are lost at a
  restart and built again when needed.
- **Worker.** `sys.executable studio_build_worker.py --design <history copy>`, started by `studio_runner` with null
  stdin, stdout and stderr on pipes, the window flags above and a 900 s timeout. The worker builds from the History
  copy, so it builds exactly the bytes that were hashed even when `design.json` changes meanwhile. It calls
  `build_design(path)`, then `measure_mesh` on each built part, and prints one JSON document (see
  [Data Models](#data-models)). Its stderr goes to the Studio_Log.
- **Failures** (Req 4.10). A timeout kills the worker (its process group on POSIX). A non-zero exit, a signal, or
  output that is not one valid document counts as a failure. The server keeps running, and the view shows a plain
  message instead of the 3D view.
- **Too large.** A design whose parts and components hold more than 1,000,000 triangles in total is not sent to the
  page; the view says so and points to `preview.html`.
- **Meshes for the page.** For each part (in design order, with its colour from `_preview.py`'s list, repeated after
  the eighth) and each component: `vertices` as a flat list `[x0, y0, z0, x1, ...]` rounded to 0.0001 mm, and
  `triangles` as a flat list of vertex indices. The page makes an indexed `BufferGeometry` from `Float32Array` and
  `Uint32Array`.
- **Size** (Req 5.4). The bounds of all built parts as placed (from `Mesh3D.bounds`), shown as `L x W x H mm` to
  0.1 mm, plus each part's size when there is more than one part.
- **Volume** (Req 5.5, 5.6). For each part, `measure_mesh(mesh)`: when `unit == "mm"`, `volume_is_meaningful` is true
  and `absolute_volume` is not None, the volume is `absolute_volume / 1000` cm³, shown to 0.1 cm³; otherwise "The
  volume of this part can't be measured: it is not one closed solid." The total is the sum when every part has a
  volume; otherwise it says which part's volume is missing.
- **Parts not built** (Req 4.8). Each problem whose `path` starts with `parts[i]` is shown under that part's name with
  the problem's `text`; the other parts are still shown. Problems without a part path are listed for the design.
- **Engine check** (Req 13.2, 19.4). `--engine-check` builds a built-in design, a 10 x 10 x 5 mm box with a 4 mm hole
  through it, with `build_design(mapping)`. It works when there is no problem and the part was built; otherwise the
  message says to run the Setup_Script and restart Mold & Magic. The server runs it in a worker at start;
  `main.py --check-engine` runs the same function in its own process for the setup scripts.

### Report and the 9 checks

`parse_report(text)` returns a `ParsedReport` or `Unreadable`, never an exception:

1. Decode UTF-8 (at most 1 MB read); split lines; ignore trailing empty lines.
2. The first line must be exactly `PASSES EVERY CHECK` (then no other line) or match `^FAILS: ([1-9][0-9]*)
   findings$` (then exactly that many lines).
3. Each finding line is `<rule>: <rest>`, with `<rule>` matching `^[a-z][a-z0-9_]*$`. A values group is taken off the
   end when `<rest>` ends with ` (` + values + `)`, where values is `measured <q>`, `required [at least |at most ]<q>`,
   or both joined by `, `, and `<q>` is a number with an optional unit (`mm`, `mm2`, `MPa`, `piece`, `pieces`, `hole`,
   `holes`). This is the format `finding_line` writes (parts-03 design). Anything else stays part of the message.

The 9 checks come from `RULES`, read when the server starts, in its order (Req 6.1). Wording for each rule:

| Rule | Title | Short reason | Tick reason | Applies when | Dash when it does not apply |
|---|---|---|---|---|---|
| `sound_mesh` | One solid piece | not one solid piece | Every part is one closed, solid piece. | always | |
| `fits_bed` | Fits your printer | too big for the printer | Every part fits your printer's bed. | the design names a printer | Not checked: the design names no printer. Next step: Tell Kiro your printer. |
| `flat_base` | Sits flat on the bed | base too small to sit flat | Every part has enough flat base on the bed. | always | |
| `overhang` | Prints without support | needs support | No part hangs out far enough to need support. | always | |
| `min_wall` | Walls thick enough | wall too thin | Every wall is thick enough to print. | always | |
| `hole_edge` | Holes stay inside the part | a hole breaks through | Every hole and slot has material all around it. | a part has a hole or a slot | Not needed here: no holes or slots |
| `no_collision` | Room for the real item | hits the real item | No part runs into the real item. | the design has a component | Not needed here: no real item to hold |
| `joins` | Pieces fit together | pieces don't fit together | The pieces touch where they join and do not overlap. | the design has a join | Not needed here: no pieces are joined |
| `strength` | Strong enough | an arm is too weak | Every arm is strong enough for its load. | a part has an arm | Not needed here: no arms |
| `build` | (status line only) | a part can't be built | | | |
| `design` | (status line only) | the design asks for an unknown check | | | |
| `export` | (status line only) | the file couldn't be saved | | | |

Marks, for each rule of `RULES`, in this order of precedence:

1. The report has a finding of the rule: a cross. Its reason is the first finding's values in plain words
   (`0.5 mm; needs at least 0.8 mm`, `120 mm; needs at most 100 mm`, `needs 0.05 mm`), or its message when it has no
   values, then "and <n> more" when there are more. Details list every finding of the rule (Req 6.3).
2. The rule does not apply: a grey dash with the reason in the last column (Req 6.5, 6.6).
3. The report has a `build` finding: a grey dash, "Not checked: a part could not be built" (Req 6.8).
4. Otherwise: a tick with the tick reason (Req 6.4).

A rule of `RULES` without wording shows its `description` as the title, a cross or a tick, and "a check failed" as
its short reason (Req 6.2). While the pack is Pending, the marks are those of the last report, greyed (Req 6.9). With
a Printer_File whose `bed` or `nozzle` differs from the design's printer, the `fits_bed` row adds: "Checked for a
220 x 220 x 250 mm bed and a 0.4 mm nozzle, not your saved printer (Prusa MK4S). Ask Kiro to check it for your
printer." (with the real values; Req 6.7). The Check_Panel shows only when the current design loads.

Findings under the status line (Req 5.1, 6.10): every finding, labelled with its short reason, in the Report's words
without the `<rule>: ` prefix (a rule identifier is not plain words). Findings of `build`, `design`, `export` and of
rules not in `RULES` appear only there.

### Approve

The handler, in order:

1. Decide the Print_Gate from disk; check that the current `design.json`'s SHA-256 equals the request's `sha256` (the
   version on screen) and is the newest Version of the History.
2. If the Version already counts as approved (Req 10.6), answer `already: true` and write nothing (Req 10.5).
3. Read `answers.json` and `notes.md` (at most 1 MB each). Usual form: UTF-8 (a BOM is kept), `answers.json` one JSON
   object without repeated keys, NaN or Infinity, whose `answers` is a list of objects; `notes.md` any UTF-8 text.
4. Make the new `answers.json` text. A small scanner that skips JSON strings (escapes included) finds the top-level
   `"answers"` array and the end of its last element. The entry is inserted right after that element, as `,` plus a
   newline plus the entry, laid out like the last element: the indentation of its first line and the unit of its
   inner lines, or on one line when the last element is on one line; an empty array gets the entry on its own lines.
   The newline is the file's own (CRLF when the file has more CRLF than lone LF, otherwise LF). The entry is exactly:

   ```json
   {
     "stage": "checkpoint 2",
     "question": "Do you approve the checked part?",
     "answer": "Approved in Mold & Magic: version 4, design 3f2a9c01b7de.",
     "source": "the person, Mold & Magic, 2026-12-01"
   }
   ```

   with the Version number, the first 12 hex digits of its SHA-256 and the person's local date.
5. Make the new `notes.md` text: the line `- 2026-12-01: the person approved version 4 (design 3f2a9c01b7de) in
   Mold & Magic; the check passed.` goes after the last non-empty line of the section that starts with the line
   `## Approvals` and ends before the next line starting with `# ` or `## ` (or at the end of the file). When there is
   no such section, `## Approvals`, an empty line and the line go at the end of the file, after a newline if the file
   does not end with one. The file's own newline is used.
6. Verify before writing: the new `answers.json` parses to the old value with exactly the entry appended, and its text
   is the old text with one insertion (the part before and the part after the insertion point are unchanged); the new
   `notes.md` is the old text with one insertion of exactly the line (and the heading when it was missing).
7. Write both to temporary files in the pack folder (`.answers.json.<pid>.tmp`, `.notes.md.<pid>.tmp`), flushed and
   synced. Read both originals again: if either changed since step 3, remove the temporary files and refuse
   (Req 10.7). Then `os.replace` the `answers.json` temporary file, then the `notes.md` one. If the second replace
   fails, put the old `answers.json` bytes back through another temporary file and refuse with a plain message
   (Req 10.4). Temporary files are removed on every path out.

The only window in which one record can exist without the other is between the two renames, and only a crash or power
loss at that moment leaves it ([Known limits](#known-limits)).

### Slicer_Finder

`find_slicers(roots)` checks only the fixed locations below, with `os.path.isfile` or `os.path.isdir`, and reads no
file. `roots` holds the base folders, taken from the environment by default (`%ProgramW6432%` or `%ProgramFiles%` on
Windows, `/Applications` on macOS, `/var/lib/flatpak/exports/bin` and `~/.local/share/flatpak/exports/bin` on Linux);
tests pass temporary folders, so "none installed" is an empty folder and "installed" is a stand-in file.

| Slicer (id) | Windows | macOS | Linux | Sources |
|---|---|---|---|---|
| Bambu Studio (`bambu-studio`) | `<ProgramFiles>\Bambu Studio\bambu-studio.exe` | `/Applications/BambuStudio.app` | Flatpak `com.bambulab.BambuStudio` | Windows: the installer's folder as given on the maker's forum ([forum.bambulab.com](https://forum.bambulab.com/t/make-studio-portable/172626)); macOS: crash reports on the maker's tracker ([issue 7422](https://github.com/bambulab/BambuStudio/issues/7422)); Linux: the maker's tracker shows the Flatpak's start line ([issue 10183](https://github.com/bambulab/BambuStudio/issues/10183)) |
| PrusaSlicer (`prusaslicer`) | `<ProgramFiles>\Prusa3D\PrusaSlicer\prusa-slicer.exe` | `/Applications/PrusaSlicer.app` | Flatpak `com.prusa3d.PrusaSlicer` | Windows: the maker's tracker ([issue 13327](https://github.com/prusa3d/PrusaSlicer/issues/13327)); macOS: Prusa's plugin documentation ([first plugin](https://plugin-marketplace.prusa3d.com/docs/first-plugin)); Linux: the README says Linux builds come only through Flathub ([PrusaSlicer](https://github.com/prusa3d/PrusaSlicer)) |
| OrcaSlicer (`orcaslicer`) | `<ProgramFiles>\OrcaSlicer\orca-slicer.exe` | `/Applications/OrcaSlicer.app` | Flatpak `com.orcaslicer.OrcaSlicer` | The installer settings in the project's `CMakeLists.txt` (install folder `OrcaSlicer`, program `orca-slicer.exe`, bundle `OrcaSlicer.app`) and its Flatpak manifest `scripts/flatpak/com.orcaslicer.OrcaSlicer.yml` ([OrcaSlicer](https://github.com/OrcaSlicer/OrcaSlicer)) |
| UltiMaker Cura (`cura`) | `<ProgramFiles>\UltiMaker Cura <version>\UltiMaker-Cura.exe` | `/Applications/UltiMaker Cura.app` | not looked for | Windows: the installer script installs into `$PROGRAMFILES64\UltiMaker Cura <version>` with the program `UltiMaker-Cura.exe` ([create_windows_installer.py](https://github.com/Ultimaker/Cura/blob/main/packaging/NSIS/create_windows_installer.py)); macOS: the package installs the app into `/Applications` ([build_macos.py](https://github.com/Ultimaker/Cura/blob/main/packaging/MacOS/build_macos.py)); Linux: Cura ships as an AppImage, which can be kept anywhere |

A Flatpak is found at `<root>/<app id>` in either exports folder; Flatpak puts a start script there for each installed
app ([flatpak issue 994](https://github.com/flatpak/flatpak/issues/994)). For Cura on Windows the version is part of
the folder name, so the finder lists `<ProgramFiles>` once and keeps names matching `^UltiMaker Cura
[0-9]+\.[0-9]+\.[0-9]+(-[0-9A-Za-z.]+)?$`, the highest version first; this is the one place where it lists a folder.
The Windows locations of Bambu Studio and PrusaSlicer come from the makers' forum and issue tracker, not from installer
documentation; the tasks read the makers' pages again with Fetch (Req 23.4) and correct the table if they say
otherwise.

**Start** (Req 12.4). After the Print_Gate check, the finder runs again and the chosen slicer's path must still be
found. The program gets a list of arguments, never a shell, with the absolute path of the pack's `part.stl` as its only
file: Windows `[exe, stl]` with `DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP`; macOS `["/usr/bin/open", "-a",
bundle, stl]` (the system's way to start an app bundle with a document; a running slicer receives the file); Linux
`[export, stl]`. Null stdio, `close_fds=True`. The start function is injected, so tests replace it with a stand-in that
records the list. If the start fails, the view shows a plain message and offers Download STL (Req 12.5).

**No slicer** (Req 12.7): "No slicer found on this computer", Download STL, and a link to PrusaSlicer's official page
(`https://www.prusa3d.com/en/prusaslicer/`, free; the task confirms the address with Fetch), opened in a new tab with
`rel="noopener noreferrer"`. With more than one slicer the person chooses, and the choice is kept in the Studio_State
(Req 12.3).

### Settings, printer and welcome checklist

- **Studio_State** (`my_apps/MoldAndMagic/state.json`): written only by the server, under a lock, through a temporary file
  and `os.replace`. A missing or broken file counts as empty (the broken one is logged and replaced at the next write).
  The Launcher only reads it.
- **Printer_List** (`Assets/printers.json`): at least 6 printers from at least 2 makers (changed on 2026-12-01 at the person's decision), each with `bed` and `nozzle`
  read with Fetch from the maker's official spec page when the task runs, that page's https address and the date it
  was read; a printer whose page does not state both is left out (Req 13.10). Candidates to look up: Bambu Lab A1 mini,
  A1, P1S and X1 Carbon; Prusa CORE One, MK4S and MINI+; Creality Ender-3 V3 SE and K1; Elegoo Neptune 4 Pro; Anycubic
  Kobra 3. No value is written in this design.
- **Printer_File** (`my_printer.json` at the repository root, git-ignored): written through a temporary file. The
  three choices of Req 13.5 to 13.8 give: a list printer (`maker`, `model`, `bed`, `nozzle`, `source` = its page,
  `date`); "My printer is not in the list" (`model` "a printer not in the list", `bed` with each side from 50 to
  1000 mm, `nozzle` from 0.1 to 2.0 mm, `source` "the person", `date`); "I don't know" (`model` "the design interview's
  default printer", `bed` [220, 220, 250], `nozzle` 0.4, `source` "the design interview's default", `date`). The field
  names `bed` and `nozzle` are those of a design's `printer` (Req 13.9).
- **Welcome checklist** (Req 13.1 to 13.4, 13.11, 13.12): "design engine ready" is the engine check; "Mold & Magic running"
  ticks once the page has its first answer from the server; "your printer" ticks when the Printer_File can be read.
  "Log in to Kiro" follows the Chat_Bridge (Q8):

  | Chat_Bridge state | "Log in to Kiro" |
  |---|---|
  | NotFound (no Kiro_CLI) | A box the person ticks after signing in to Kiro and opening this folder, kept in the Studio_State as `welcome.kiroLogin` (Req 13.4) |
  | Starting, Ending | "Checking your Kiro sign-in…" with a spinner, not ticked |
  | Ready, InTurn, Cancelling, Resecuring | Ticked by itself: `session/new` succeeded, so the person is signed in (Req 13.12) |
  | SignedOut | Not ticked: "Run `kiro-cli login` in a terminal, then click Start chat again", with Start chat again |
  | Failed | Not ticked: the Chat_Panel's line for the reason, with Start chat again |

  The checklist is finished once all four items have been ticked at the same time; the server then records
  `welcome.finished` in the Studio_State, so a later chat failure does not bring the checklist back. It shows when it is
  neither finished nor skipped, and whenever the person reopens it from the header.

### Kiro_CLI finder

`find_kiro_cli(environ, which)` in `studio_kiro_cli.py` (Req 26.1):

1. When `LOCALAPPDATA` is set and not empty, `<LOCALAPPDATA>\Kiro-Cli\kiro-cli.exe` is used if `os.path.isfile` says
   it exists.
2. Otherwise `shutil.which("kiro-cli", path=<PATH of environ>)`. On Windows the found file must end in `.exe`: a
   `kiro-cli.cmd` or `.bat` on PATH would run through cmd.exe, which is a shell (Req 25.2), so it is skipped and
   logged.
3. Otherwise the result is NotFound.

Only existence is checked; nothing is run to test the file (Req 26.1, 21.11). The install command shown for NotFound
depends on the system: Windows PowerShell `irm 'https://cli.kiro.dev/install.ps1' | iex`; macOS and Linux
`curl -fsSL https://cli.kiro.dev/install | bash` (Req 26.2, from Kiro's CLI page as the requirements record). Tests
pass a temporary `environ` and a `which` stand-in, so "missing at both locations" is two empty temporary folders
(Req 31.5).

### JSON-RPC framing

`studio_jsonrpc.py` is pure and holds the wire format of Req 25.3:

- **Encoding.** `json.dumps(message, ensure_ascii=True, allow_nan=False, separators=(",", ":"))` plus `"\n"`, as
  bytes. JSON escapes every control character inside strings, so the only line break is the last byte. Every message
  carries `"jsonrpc": "2.0"`.
- **Ids.** Mold & Magic's requests use the integers 0, 1, 2, ... of its Chat_Process. The id is allocated and the
  pending entry (method, deadline) registered under the bridge's lock before the line is queued. Answers to the
  Chat_Process's own requests echo its `id` exactly, whatever its JSON type.
- **Decoding.** The reader takes bytes up to `\n` with `readline(8 MiB + 1)`; a longer line is skipped up to its line
  break and logged as `line_too_long` (the largest observed line, the `session/new` answer, is about 25 KB). A trailing
  `\r` is removed and empty lines are skipped. The bytes are decoded as strict UTF-8 and parsed as strict JSON: no
  NaN or Infinity, and no repeated key, since a repeated `resource` could hide what a request asks for. The top level
  must be an object whose `jsonrpc` is `"2.0"`.
- **Classification.** A *response* has an `id`, no `method`, and exactly one of `result` and `error`; a *request* has
  a string `method` and an `id` that is a string or an integer; a *notification* has a string `method` and no `id`;
  anything else is *unreadable*. A response is matched to its pending entry by `id`; a response to an unknown id is
  logged and dropped. Notifications whose `params.sessionId` is not the Conversation's are dropped.
- **Unreadable lines** are logged with a reason code and never their content. If a plain, lenient `json.loads` of the
  same line finds an object with a `method` and an `id`, the bridge still answers it, so the Chat_Process never waits
  forever: a `session/request_permission` is refused (its `reject_once` option when one is found, otherwise the
  outcome `cancelled`; Req 27.6, 27.10), and any other method gets the JSON-RPC error -32600 "Invalid Request".

### Messages the Chat_Bridge sends and handles

The Chat_Bridge sends only these (Req 25.15):

| When | Message |
|---|---|
| The Chat_Process has started | `initialize` with `{"protocolVersion": 1, "clientCapabilities": {"fs": {"readTextFile": false, "writeTextFile": false}, "terminal": false}, "clientInfo": {"name": "shapein3d-studio", "version": "<Mold & Magic version>"}}` |
| `initialize` answered without error | `session/new` with `{"cwd": "<repository root>", "mcpServers": []}` (Req 25.4) |
| `session/new` answered without error | `session/set_config_option` with `{"sessionId": s, "configId": "autopilot", "value": "off"}` (Req 27.1) |
| The person sends a message, in Ready | `session/prompt` with `{"sessionId": s, "prompt": [{"type": "text", "text": "<message>"}]}` (Req 25.5) |
| Stop; Autopilot `on` during a Turn; closing chat during a Turn | `session/cancel` with `{"sessionId": s}`, a notification, once per Turn |
| A Permission_Request | `{"outcome": {"outcome": "selected", "optionId": o}}` or `{"outcome": {"outcome": "cancelled"}}` |
| Any other request from the Chat_Process | the JSON-RPC error -32601 "Method not found", at once (Req 25.13) |

`clientCapabilities` declares no file system, no terminal and no terminal authentication, so Kiro does its own file
and shell work after asking permission, and offers no sign-in that Mold & Magic would have to run.

What arrives, and what the Chat_Bridge does with it:

| Incoming | Handling |
|---|---|
| Answer to `initialize` | `protocolVersion` must be 1; an error is a failure, Failed (`start_failed`); another version is Failed (`protocol`) |
| Answer to `session/new` | An authentication-required error gives SignedOut; another error Failed (`start_failed`). The result must hold a string `sessionId` and an `autopilot` config option; then the Saved_Permission_Rule finder (which adds at most one line and never fails the start), then the Autopilot change |
| Answer to `session/set_config_option` | Autopilot confirmed when its `configOptions` show `autopilot` `off`; an error is Failed (`autopilot`) |
| Answer to `session/prompt` | Ends the Turn: `result.stopReason` `end_turn` is complete, `cancelled` is stopped, any other value is cut short (Req 25.8, 25.9); an error ends it as failed, and an authentication-required error also gives SignedOut (Req 25.10) |
| `session/update` `agent_message_chunk` | `content.text` of a `text` content is appended to the Turn's reply (Req 25.7); other content types are logged by type and skipped |
| `session/update` `config_option_update` | Confirms Autopilot `off`, or moves to Resecuring when it shows `on` after the confirmation (Q22) |
| `session/update` `session_info_update` with `_meta.kiro.kind` `turn_completion` | Records the Turn's credits by `turnId` (Req 29.5) |
| Any other `session/update` (`user_message_chunk`, `agent_thought_chunk`, `tool_call`, `tool_call_update`, `plan`, `available_commands_update`, `current_mode_update`, `usage_update`, other `session_info_update` kinds such as `turn_end`, or a kind not known today) | Ignored and counted by kind in the Studio_Log; `turn_end` never ends a Turn (Req 25.12, 25.14) |
| `_kiro/...` and any other notification | Ignored (Req 25.14) |
| `session/request_permission` | Decided by the [Permission_Allow_List](#permission_allow_list) and answered at once |

**Turns.**

- One Turn at a time (Q23, Req 28.6). A send while a Turn runs, or while not Chat_Available, is refused and nothing is
  written to the Chat_Process.
- The Turn record, the person's message and an empty Kiro reply are created before the prompt is queued, so the
  Chat_Panel shows the message at once (Req 28.7).
- Chunks are appended in arrival order. When a chunk's `messageId` differs from the previous one in the same Turn and
  the reply so far does not end with a line break, a blank line goes in first, so two of Kiro's messages do not run
  together.
- A Turn ends exactly once, on its `session/prompt` response or error, or as "lost" when its Chat_Process ends or is
  stopped first (Req 25.12, 25.16). Its final state and the line under the reply:

  | Final state | When | Line under the reply |
  |---|---|---|
  | complete | `stopReason` `end_turn` | none |
  | stopped | `stopReason` `cancelled` | "Stopped" (Req 25.9, 29.3) |
  | cut_short | `max_tokens`, `max_turn_requests`, `refusal` or an unknown stop reason | "Kiro's reply was cut short. You can ask Kiro to go on." |
  | failed | an error answer | Signed_Out: the sign-in line of Req 26.3; otherwise "Kiro could not answer this message. Try again, or click New chat." (Req 25.10) |
  | lost | the Chat_Process ended or was stopped before the response | "Kiro chat stopped before the reply was complete. Click Start chat again; your objects are safe." (after a cancel timeout: the line of Failed (`cancel_timeout`)) |

- **Credits_Line** (Req 29.5, 29.6, Q16): the sum of `usage` over the `promptTurnSummaries` entries whose `unit` is
  `credit`, over the distinct `turnId`s of the `turn_completion` updates that arrived while the Turn ran (a repeated
  `turnId` replaces its earlier value). It reads "0.04 credits" (two decimals), "less than 0.01 credits" for a value
  above 0 and below 0.005, and "credits not reported" when no such entry arrived. The unit is shown as "credits"
  whatever `unitPlural` says, so a renamed unit cannot change the words.
- **Stop** (Req 29.3, 29.4): the Turn moves to Cancelling; every pending Permission_Request of the Turn is answered
  with the outcome `cancelled`; `session/cancel` is queued once; every Permission_Request that arrives while
  Cancelling is answered `cancelled`. The Turn ends when the `session/prompt` response arrives (normally `cancelled`,
  shown as "Stopped"). Without a response 30 s after `session/cancel` (Q21), the Chat_Process is stopped as in
  [Closing chat](#closing-chat), the Turn ends as lost and the state becomes Failed (`cancel_timeout`).
- **Answer once.** Each Permission_Request id is answered exactly once. A decision that is ready after the request was
  already answered (for example `cancelled` by Stop) is dropped. Requests are decided as they arrive, so one is
  pending only until its answer is queued; the test seam for Req 31.3 is an injected decision function that waits.
- A Permission_Request outside any Turn (for example from Kiro's background work) is decided the same way and shown
  as a Mold & Magic line.

### Permission_Allow_List

`decide(params, paths) -> PermissionDecision` in `studio_permissions.py` is pure: it reads only
`params.options[]`, `params._meta.kiro.consent` and `params._meta.kiro.mcpTool`, and the repository's paths; never
`toolCall.title`, a description, `rawInput`, content or `annotations` (Req 27.5). Its result is `allowed`, the answer
to send, a one-line `summary` in plain words of what Kiro asked, and a `reason` code.

1. **Read the request.** `options` must be a list of objects, each with a string `optionId` and a string `kind`. If
   `_meta.kiro.mcpTool` is present it must be an object with `version` 1 and an `identity` with non-empty string
   `serverName` and `toolName`; then the action is an MCP tool, and a `consent.capability` other than `mcp` makes the
   request contradictory. Otherwise `_meta.kiro.consent` must be an object with a string `capability` and a
   `resource` that is a string or a non-empty list of strings. When `consent.workspaceRoot` is present it must resolve
   to the repository root. Anything missing, of the wrong type or contradictory is refused as "cannot be read"
   (Req 27.6).
2. **Decide by capability.**

   | Action | Allowed when | Decision source |
   |---|---|---|
   | `fs_write` | every resource passes the write rule (Q12, below) | Req 27.3 (a) |
   | `shell` | `resource`, and `triggeringResource` when present, each pass the command rule (Q13, Q15, below) and name the same command (the same form and, for the check, the same Pack) | Req 27.3 (b) |
   | MCP tool | `identity.serverName` is exactly `fetch` or `Context7` | Req 27.3 (c) |
   | `web_fetch`, `web_search` (Kiro's built-in web tools) | `consent.capability` is exactly one of the two, no `_meta.kiro.mcpTool` is present, and every resource passes the web rule (Q24, below) | Req 27.3 (d) |
   | `fs_read` | never (Q14) | |
   | `subagent`, `skill`, `power`, `context`, `diagnostics`, `sandbox_network`, any other capability | never | |

   Of the four kinds, only `fs_write` lets Kiro choose what to write and where, so the write rule is the one limit on
   Kiro's writes: the Check_Command writes only that Pack's check files, through the SDK; the Blocks_Command writes
   nothing; the web tools and the fetch and Context7 servers only read. Allowing them adds no way to write.

3. **Choose the answer** (Req 27.4, 27.6, 27.8, 27.10). Allowed: the first option of kind `allow_once`; if there is
   none, the request is refused instead. Refused: the first option of kind `reject_once`; if there is none, the
   outcome `cancelled`. No option of kind `allow_always` or `reject_always` is ever chosen, and the answer never holds
   `_meta`, so no consent is saved.

**The write rule** (Q12). A resource is resolved against the repository root when it is relative, and then:

- refused when it holds a NUL or another control character; starts with `\\` or `//` (a share, or a Windows device
  path such as `\\?\`); is a URI (`file:` or any `<scheme>:` other than a drive letter); or holds a `:` anywhere other
  than right after a one-letter drive (an alternate data stream);
- refused on Windows when a segment ends with a dot or a space (Windows drops them, so `report.txt.` would write
  `report.txt`), is a device name (`CON`, `PRN`, `AUX`, `NUL`, `COM1` to `COM9`, `LPT1` to `LPT9`, with or without an
  extension), or looks like a short name (`~` followed by a digit);
- resolved with `os.path.realpath`, which follows `..` and every link of the part that exists; the result must lie
  strictly inside the real `packs/` or the real `catalogue/`, decided with `os.path.commonpath` on `os.path.normcase`d
  paths (a path on another drive makes `commonpath` fail, which refuses it);
- refused when, inside `packs/`, its segment right after `packs/<pack>/` is `history`, or its last segment is
  `report.txt`, `part.stl`, `part_NOT_OK.stl` or `preview.html` directly in a Pack, compared case-insensitively on
  every system.

**The command rule** (Q13 for the Check_Command, Q15 for the Blocks_Command). A command string is allowed only when
all of these hold:

- it holds none of `&`, `|`, `;`, `<`, `>`, `` ` ``, `$`, `%`, `^`, a line break or another control character (this is
  stricter than Q13 and Q15, which name `$(` and `%...%`: a `$` or `^` never appears in an allowed form);
- split on spaces and tabs, with at most one pair of double quotes around one token, it is exactly one of two forms:
  `<python> -m shapein3d.parts check <folder>` (five tokens, the Check_Command) or
  `<python> -m shapein3d.parts blocks` (four tokens, the Blocks_Command); `-m`, `shapein3d.parts`, `check` and
  `blocks` are compared exactly, with no other argument before, between or after them;
- `<python>` is `python`, `python3` or `python.exe`, or a path that, made absolute against the repository root
  without following links, is the repository's `.venv\Scripts\python.exe` or `.venv/bin/python` (case-insensitive on
  Windows), the same set for both forms;
- for the Check_Command, `<folder>`, with one trailing `/` or `\` removed and resolved like a write, is a Pack directly
  inside the real `packs/`: its name matches the Pack name rule and the folder exists;
- the working folder is the repository root: `consent.workspaceRoot`, when present, resolves to it. The documentation
  shows no separate field for a command's working folder; the Live_Check confirms where Kiro runs commands, and if a
  command can run elsewhere without saying so, the rule changes to require the absolute Pack path (for the
  Blocks_Command the folder does not change what it prints).

Both forms go through the same steps, so the Blocks_Command with another argument, chaining, a pipe, a redirection, a
substitution or a line break is refused exactly as the Check_Command would be (Req 31.13).

**The web rule** (Q24). A request of Kiro's built-in web tools is allowed only as a read:

- `consent.capability` is exactly `web_fetch` or `web_search` (no other letter case, prefix or suffix), and the
  request has no `_meta.kiro.mcpTool` block (one that has it is an MCP request and contradictory, step 1);
- every resource is a string of 1 to 2,048 characters with no control character;
- for `web_fetch`, every resource starts with `http://` or `https://` (letter case ignored), so a `file:` address, a
  drive path or another scheme is refused and the tool never reads a local file through Mold & Magic's allowance; for
  `web_search`, the resource is the search words and may be any such string.

The documentation does not show what `resource` holds for these two capabilities; the Live_Check records it
(Req 23.10). If `web_fetch` names a host or a pattern instead of a full address, the rule changes before the commit,
with a Chat_Stand_In scenario that sends the real shape.

**Plain words** for the Chat_Panel come only from the structured fields, with a path shown relative to the
repository when it lies inside, and any resource cut at 500 characters with "…" (Req 27.7, 27.11):

| Decision | Line |
|---|---|
| Write allowed | "Kiro saves packs/OB3_aa_holder/design.json" |
| Check allowed | "Kiro runs the check on OB3_aa_holder" |
| Blocks allowed | "Kiro lists the building blocks (python -m shapein3d.parts blocks)" |
| MCP tool allowed | "Kiro uses fetch (tool: fetch)" |
| Web read allowed | "Kiro reads a web page: https://…" |
| Web search allowed | "Kiro searches the web for: <words>" |
| Write refused | "Kiro asked to save <path>. Mold & Magic refused: from here Kiro may save only in packs/ and catalogue/, and never the check's own files or the history." |
| Command refused | "Kiro asked to run: <command>. Mold & Magic refused: from here Kiro may run only python -m shapein3d.parts check packs/<object> and python -m shapein3d.parts blocks." |
| MCP tool refused | "Kiro asked to use <tool> of <server>. Mold & Magic refused: from here Kiro may use only the fetch and Context7 servers." |
| Read refused | "Kiro asked to read <path>. Mold & Magic refused: Kiro reads this folder without asking; other places are not allowed from here." |
| Web request refused | "Kiro asked to use its own web tool for <resource>. Mold & Magic refused: from here Kiro may read only http and https web pages." |
| Other capability refused | "Kiro asked to use <capability> for <resource>. Mold & Magic refused: that is not one of the actions allowed from here." |
| Cannot be read | "Kiro asked for something Mold & Magic could not read, so Mold & Magic refused it." |

Every refusal ends with "You can do it in Kiro's own window." The Studio_Log records the capability, the decision
and the reason code, without the resource.

### Saved_Permission_Rule finder

`find_saved_rules(answer, repo, read_text) -> SavedRules` in `studio_saved_rules.py` runs once per Conversation,
when `session/new` answers without error and before the Autopilot change (Q20, Req 27.9). It reads only that answer
and files inside the repository, each at most 1 MB through `studio_files` (Req 2.8, 27.15), and writes nothing. The
file reading is injected, so the tests give it a temporary repository.

| Source | Counts as a Saved_Permission_Rule | Cannot tell: adds nothing from this source, and the Studio_Log says why |
|---|---|---|
| The `session/new` answer, `result._meta.kiro.presetStores` | a store whose `read.ok` is `true` and whose `read.presets` is a non-empty list (every preset holds allow rules); and, should a later Kiro_CLI list them, a `read.rules` entry whose `effect` is `allow` or `evaluate` | `presetStores` missing or not a list; a store whose `read.ok` is not `true` (Req 27.14); a store or field of the wrong type |
| `.kiro/settings/mcp.json` | a server under `mcpServers` whose `disabled` is not `true` and whose `autoApprove` is a non-empty list: a tool of that server runs without asking. Today Context7's `query-docs` | none when the file is missing (there is nothing to find); the file cannot be read, is over 1 MB, is not strict JSON, or `mcpServers` is not an object |
| `.kiro/agents/*.json`, only files directly in that folder, at most 50 | a profile with a non-empty `allowedTools` list, a `policies` list naming a preset, or a `permissions` value that holds, at any depth, an object whose `effect` is `allow` or `evaluate` | none when the folder is missing; a file that cannot be read or parsed; files past the 50th, which are not read |

How an allow rule is told from another rule: only an `effect` of `allow` or `evaluate`, a listed preset, an
`autoApprove` entry or an `allowedTools` entry lets Kiro act without asking; a `deny` or `ask` rule only makes Kiro
stricter, so it does not count.

Why the agent profiles: the Chat_Process runs Kiro's default agent unless the person's own settings, outside the
repository, name another, and a profile in `.kiro/agents/` could be that agent. Mold & Magic cannot see which, so an
allow rule in any profile there counts. Today `.kiro/agents/` holds only `.gitkeep`.

Not read, because they lie outside the repository (Req 2.8): the user's and the per-workspace `permissions.yaml`
(their presets arrive through `presetStores`; their plain allow rules are reported nowhere), the user's
`~/.kiro/settings/mcp.json` and the user's own agent profiles. Session rules exist only after an "always" choice in
the session, and Mold & Magic never makes one (Req 27.8).

The result is `SavedRules(found, sources, unknown)`. `sources` and `unknown` hold short codes with relative file
names for the Studio_Log (`preset:user`, `mcp:.kiro/settings/mcp.json:Context7`, `agent:.kiro/agents/<name>.json`),
never a rule's content. When `found` is true, the Chat_Bridge adds one Mold & Magic message, "Kiro has saved permission rules
Mold & Magic can't see", right after the Conversation's "New chat: …" line (Req 27.9). It adds it at most once per
Conversation, and a new Conversation looks again. It never adds it because of `unknown` alone (Req 27.14). The result
changes nothing else: the start goes on to the Autopilot change and Chat_Available as usual (Req 27.13), and the
allow-list's decisions do not depend on it. In this repository the line shows at every chat start, because
`.kiro/settings/mcp.json` auto-approves Context7's `query-docs`.

### The three buttons and the Chat_Panel

Two pure functions in `studio_chat.py` decide what the buttons do, and the chat poll answer carries their result:

- `button_modes(state)` gives each of Make something new, Fix something broken and Ask for a change one mode:
  `send` while Mold & Magic is Chat_Available and no Turn runs, `busy` while it is Chat_Available and a Turn runs or is
  cancelling, and `copy` otherwise (Req 28.1 to 28.4, 11.1 to 11.5).
- `message_text(kind, pack, text)` gives the text sent to Kiro: `make` gives `/design-interview`, `repair` gives
  `/design-interview repair: `, `change` gives `In packs/<pack>: <text>` with the open Pack's folder name, and
  `message` gives the typed text (Req 28.1, 28.2, 28.3, 28.5). For `change` and `message`, a text that is empty once
  surrounding spaces are removed is refused ("Type what you want to change first." or "Type what you want to say to
  Kiro first."), and one over 2,000 characters is refused with its length (Req 11.2, 11.3, 28.5). The copy texts stay
  those of Req 11: `In packs/<pack>: <text>`, `/design-interview ` (with its trailing space) and
  `/design-interview repair: `.

On the page:

- Beside each of the three buttons a small line says what a click does: "Sends it to Kiro in the chat panel" (`send`),
  "Kiro is answering: press Stop first" (`busy`) or "Copies it for Kiro's chat" (`copy`); the Ask for a change button
  reads Send or Copy to match (Req 28.8). A click in `busy` sends nothing, keeps the typed text and says "Kiro is still
  answering: press Stop to send something else" (Req 28.6). If the server refuses a send because chat just stopped
  being available, the button switches to Copy and the line says "Kiro chat stopped just now; click again to copy it"
  (a copy needs the person's click).
- After Make something new or Fix something broken is sent, the Chat_Panel opens and the line under the button says
  what to type next: "Kiro will ask what you want to make. Answer in the chat panel's box, for example: a holder for
  two AA batteries" (or "…what is broken…, for example: the broken hinge of a cupboard door"); after a copy it keeps
  the Copy_Helper's words (Req 11.7). Either way the page records `started` for row 2 of the next step table.
- **The Chat_Panel** (`Assets/studio-chat.js`) is opened and closed with a "Chat with Kiro" button in the header, so it
  is reachable from the Objects_List and every Object_View (Req 28.9). From 1100 px wide it is a 380 px column on the
  right; narrower, it covers the content with a Close button. Opening it moves the focus to its box; Esc closes it. It
  holds, from top to bottom: the state line (`aria-live="polite"`); the transcript (the person's messages, Kiro's
  replies as plain text with `white-space: pre-wrap` through `textContent`, Q19 and Req 2.9; action lines in small
  text with a tick or a cross and words; Mold & Magic lines in grey); under each ended reply its Credits_Line in small text;
  while a Turn runs, "Kiro is thinking…" with a spinner and a Stop button (Req 29.1, 29.2); the box (2,000 characters,
  with a counter) and Send (Req 28.5); New chat, or Start chat again after a failure or while Signed_Out, shown while no
  Turn runs (Q11); and, for NotFound and SignedOut, the command to run in a code block with its own Copy button. A
  finished reply is announced once ("Kiro replied") instead of chunk by chunk. It follows Req 17: 44 px buttons with
  words, the keyboard, the contrast and the 360 px width.

### The page

One HTML file, `studio.html`, with `<script type="importmap" nonce="...">` mapping `three` to
`https://cdn.jsdelivr.net/npm/three@0.160.0/build/three.module.js` and `three/addons/` to
`https://cdn.jsdelivr.net/npm/three@0.160.0/examples/jsm/`, exactly as `_preview.py` does, then
`<script type="module" src="/assets/studio.js">`. The token, the instance and the system are in `<meta>` elements.
All text from pack files and from the Chat_Process is inserted with `textContent` or `createTextNode`, never
`innerHTML` (Req 2.9).

- **Layout.** A header with the name, the Next_Step_Line (`aria-live="polite"`), a fixed one-line Notice slot below it
  (`role="status"`, `aria-live="polite"`), the light and dark switch, Welcome checklist and Chat with Kiro (with the
  chat's state in words). Below it, the Objects_List or the Object_View, and the Chat_Panel when it is open. Routing
  uses the hash: `#/`, `#/object/<pack>`, `#/object/<pack>/version/<n>`. The pack opened
  last is saved with `POST /api/settings` and reopened when the page opens with no hash (Req 1.11).
- **Objects_List.** Buttons Make something new, Fix something broken and Try an example; one card per pack (a
  `<button>`) with its title, folder name in small text, state, "Approved" and the report's date in the person's own
  format (`Intl.DateTimeFormat` with the browser's locale); the skipped-folders message; the empty state "No objects
  yet: click Make something new".
- **Object_View.** The 3D view; the status line with spinner states; findings; size and volume; the Check_Panel with
  Details; the Print_Gate message, or Approve, Open in <Slicer> or the slicer choice, and Download STL; Check it now
  when offered; the Ask for a change box (2,000 characters) with Send or Copy; the History list. At 720 px and narrower the
  columns stack, the 3D view on top.
- **3D view** (`studio-view3d.js`, loaded with `import()` inside `try`; on failure the view shows "The 3D view needs an
  internet connection to load; everything else works"). Scene as in `_preview.py`: `camera.up` set to (0, 0, 1) before
  `OrbitControls` is made, a `HemisphereLight` turned to +Z and a `DirectionalLight`, a `GridHelper` turned onto the
  bed in 10 mm squares centred on the origin. Parts use `MeshStandardMaterial` with `flatShading: true` in their colours;
  components are `#22c55e` at opacity 0.3, `transparent`, `depthWrite: false`, `side: DoubleSide`. Dragging turns,
  scrolling zooms, right-dragging pans; rendering happens on `change` and on resize (a `ResizeObserver` on the view).
  While a new Version builds, the old scene stays with a spinner and "Updating the 3D view…" (Req 4.7). Replaced
  geometries and materials are disposed.
- **Copy_Helper** (Req 11), used while a button's mode is `copy`, that is while Mold & Magic is not Chat_Available.
  Copy uses `navigator.clipboard.writeText` (127.0.0.1 is a secure context). It copies
  `In packs/<pack>: <text>`, `/design-interview ` or `/design-interview repair: `. After a copy: "Copied: now paste it
  into Kiro's chat (Ctrl+V)" (Cmd+V on a Mac), the picture `Assets/kiro-chat.svg`, and for the two interview buttons
  what to type next ("for example: a holder for two AA batteries"; "for example: the broken hinge of a cupboard door").
  An empty box copies nothing and says "Type what you want to change first." When the clipboard refuses, the text is
  shown selected in a read-only box with "Copy this text by hand (Ctrl+C), then paste it into Kiro's chat".
- **The picture** (`kiro-chat.svg`, about 320 x 200, drawn for this app): a plain window outline with a file list on
  the left, an editor in the middle and a chat panel on the right with two message bubbles and a message box at its
  bottom, outlined in the accent colour, with an arrow and the labels "Kiro's chat" and "Paste here". It has its own
  light background so it reads in both themes, and the `<img>` has the alt text "Kiro's chat is the panel on the right
  of the Kiro window (Ctrl+Alt+B opens it); paste into the message box at its bottom." No logo, screenshot or copied
  artwork.
- **Notices.** One at a time in the fixed slot, which covers no button; a newer one replaces it; it goes after 8 s or
  when clicked; Open goes to the pack.
- **States.** Every wait shows a spinner with words ("Loading your objects…", "Loading this object…", "Making the 3D
  view…"); every empty list says what it waits for and what to do (Req 16.3, 16.4). When polling fails, a banner says
  "Mold & Magic has stopped: start it again with <command>" (the command for the person's system) and polling continues
  every 2 s; when the server answers again with another instance, the page reloads itself to get the new token
  (Req 16.5).
- **Look** (Req 17). One font stack, the system's interface font (`system-ui, -apple-system, "Segoe UI", Roboto,
  sans-serif`); nothing is downloaded but three.js. One accent colour: `#2563eb` in light mode (5.2:1 on white, white
  text on it 5.2:1) and `#60a5fa` in dark mode (7.0:1 on `#111827`, `#111827` text on it 7.0:1). Ticks `#15803d` /
  `#4ade80` (5.0:1 / 10.2:1), crosses `#b91c1c` / `#f87171` (6.5:1 / 6.4:1), grey dashes `#4b5563` / `#9ca3af`
  (7.6:1 / 7.0:1). Buttons are at least 44 px high and have words. `prefers-color-scheme` gives the default, the switch
  (System, Light, Dark) is kept in the Studio_State. Every control is a native `button`, `a`, `input`, `select` or
  `textarea`, reachable with Tab, with `:focus-visible` outlined in the accent colour. Spinners stop moving under
  `prefers-reduced-motion`. No horizontal scrolling from 360 px to 3840 px wide.

### Setup scripts, README, steering and .gitignore

`setup.bat` (cmd.exe) and `setup.sh` (POSIX sh), from any folder:

1. Go to the script's folder: `cd /d "%~dp0"`; `cd "$(dirname "$0")"`.
2. Find Python 3.12 or later: Windows tries `py -3`, `python`, `python3`, each with `-c` testing
   `sys.version_info >= (3, 12)` (the Microsoft Store alias fails that test); POSIX tries `python3.13`, `python3.12`,
   `python3`, `python`. None: one line, "Python 3.12 or later is needed: get it from https://www.python.org/downloads/
   and run this script again.", exit code 1.
3. Create `.venv` with that Python when `.venv` has no Python; otherwise reuse it. Make `.venv/_logs/`.
4. `.venv` Python `-m pip install -e "packages/shapein3d-sdk[geometry-mesh]"`, output into `.venv/_logs/setup.log`;
   on failure, one line pointing to that log.
5. `.venv` Python `my_apps/MoldAndMagic/main.py --check-engine` (Req 19.4).
6. `where uvx` / `command -v uvx` and the same for `npx`; a missing one gets one line with its official install page
   (uv: `https://docs.astral.sh/uv/getting-started/installation/`; Node.js: `https://nodejs.org/en/download`; the
   task confirms both with Fetch).
7. The last line: "Setup is done. Next: open this folder in Kiro; Mold & Magic starts by itself. To start it by
   hand: <command>." The same line ends a run on a working installation (Req 19.7).

No step needs administrator rights, and nothing outside the repository changes except pip's cache (Req 19.8).

`README.md` gets `## Quick start` right after the Contents list, and `- [Quick start](#quick-start)` as the first
Contents entry. It says, in five short points: run [setup.bat](setup.bat) or `sh setup.sh`; open the folder in Kiro
(Mold & Magic opens by itself); click Make something new (with chat, it goes to Kiro in Mold & Magic's chat panel;
otherwise paste it into Kiro's chat); answer Kiro's questions; approve the part and open it in your slicer; and how to
start it by hand, with the address `http://127.0.0.1:8731/` as text (Req 20.1).

Right after it comes `## Chat with Kiro`, with `- [Chat with Kiro](#chat-with-kiro)` as the second Contents entry
(Req 20.5). In a few short points it says:

- Mold & Magic's chat panel talks to Kiro through the Kiro CLI; sign in once with `kiro-cli login` in a terminal; if the
  Kiro CLI is missing, install it with `irm 'https://cli.kiro.dev/install.ps1' | iex` in Windows PowerShell or
  `curl -fsSL https://cli.kiro.dev/install | bash` on macOS and Linux, then restart Mold & Magic;
- every message spends Kiro credits, and the small text under each reply shows how many;
- what Mold & Magic lets Kiro do from the chat panel: save files in `packs/` and `catalogue/` (never the check's own
  files or the history), run `python -m shapein3d.parts check` on one object and `python -m shapein3d.parts blocks`,
  use the fetch and Context7 MCP servers, and read the web with Kiro's own web fetch and web search; anything else is
  refused and shown, and can be done in Kiro's own window;
- rules saved in Kiro's own settings (for example the `autoApprove` list in `.kiro/settings/mcp.json`, or allow
  rules made with "Always allow") let Kiro act without asking Mold & Magic; the chat panel says so in one line when it
  finds any, and the rules stay yours to change in Kiro;
- without chat (no Kiro CLI, not signed in, or chat not started yet) the three buttons copy their message, and you
  paste it into Kiro's own chat.

Both sections' relative links (`setup.bat`, `setup.sh`, `my_apps/MoldAndMagic/`) exist, as `test_docs.py` checks (Req 20.2);
they contain no Python block and name no extra other than `geometry-mesh`. No other section changes.

`.kiro/steering/design-interview.md` gets exactly two additions (Req 20.3):

- in stage 4, one line: "If `my_printer.json` exists in the repository root (saved by Mold & Magic), offer its
  `bed` and `nozzle` as the default; if the person does not know their printer, use a 220 x 220 x 250 mm bed and a
  0.4 mm nozzle.";
- after the stages, `## Repair`: "`/design-interview repair: ` asks for a part that mends or replaces a broken real
  item. Ask what broke, what it fits or attaches to, and the broken piece's sizes (measured, or from a photo next to a
  bank card), then follow the usual stages."

`.gitignore` gets, under a comment: `packs/*/history/`, `/my_printer.json` and `my_apps/MoldAndMagic/state.json`. Temporary
files (`*.tmp`) and logs (`*.log`, `.venv/`) are already ignored.

## Data Models

### Files

| File | Written by | Read by | Notes |
|---|---|---|---|
| `packs/<pack>/design.json` | Kiro | Watcher (`load_design`), HistoryKeeper | Never written by Mold & Magic |
| `packs/<pack>/report.txt`, `part.stl`, `part_NOT_OK.stl`, `preview.html` | The check command | Watcher, download, slicer start | Never written by Mold & Magic itself (Req 21.6) |
| `packs/<pack>/answers.json`, `notes.md` | Kiro; Mold & Magic on Approve | Watcher (title, approvals, failed-in-a-row count), Approve | At most 1 MB read |
| `packs/<pack>/history/vNNNN.json`, `history.jsonl` | HistoryKeeper | HistoryKeeper, worker, old version view | Git-ignored |
| `my_apps/MoldAndMagic/state.json` | Server | Server, Launcher | Git-ignored |
| `my_printer.json` | Server | Server, Kiro (stage 4) | Git-ignored |
| `my_apps/MoldAndMagic/Assets/printers.json` | Implementer | Server | Committed |
| `.venv/_logs/studio.log` (and `studio.log.1`) | Server, Launcher | People | Rotated at 1 MB, one old copy; never holds the token, a request body, chat text, a permission's resource or a line of Kiro's standard error (only its level tag and length) |
| (no file) | Chat_Bridge | | The Conversation, its messages and its Turns live in memory only and end with their Chat_Process (Q18, Req 30.7) |
| `.venv/_logs/studio-check-<pack>.log` | Check it now | People | One per pack, replaced at each run, ends with the exit code |
| `.venv/_logs/studio_live_check.log` | The Live_Check harness only, never Mold & Magic itself | The Implementer, the person | Written once by the Live_Check (Req 23.10): each message's method, ids, times and structured fields (`_meta.kiro.consent`, `_meta.kiro.mcpTool`, option kinds, the answer chosen, `stopReason`, `promptTurnSummaries`, Autopilot values, `presetStores` scopes and counts), and the length of each text, never the text itself; git-ignored with `.venv/` |

### `history.jsonl`

```json
{"record": "version", "number": 4, "sha256": "3f2a9c01b7de…(64 hex)", "file": "v0004.json", "bytes": 8123, "seen": "2026-12-01T10:15:30+01:00"}
{"record": "result", "number": 3, "result": "not_checked", "recorded": "2026-12-01T10:15:30+01:00"}
{"record": "result", "number": 4, "result": "fails", "summary": "FAILS: 2 findings", "findings": ["fits_bed: part \"cup\" … (measured 120 mm, required at most 100 mm)", "min_wall: …"], "report_time": "2026-12-01T10:16:02+01:00", "maybe_earlier": false, "recorded": "2026-12-01T10:16:03+01:00"}
{"record": "result", "number": 5, "result": "cant_be_read", "problems": ["parts[0].features[0].block: \"sphere\" is not a block; use one of: …"], "recorded": "…"}
```

`result` is one of `passes`, `fails`, `cant_be_read`, `not_checked`. Times are local, in ISO 8601 with their offset.

### `my_apps/MoldAndMagic/state.json`

```json
{
  "format": 1,
  "server": {"port": 8731, "pid": 4242, "instance": "9f2c41d0a7b3e816", "token": "<43 characters>", "launch": "5d1e…", "started": "2026-12-01T10:00:00+01:00"},
  "welcome": {"kiroLogin": true, "skipped": false, "finished": true},
  "lastPack": "OB1_galaxy_a36_case",
  "theme": "system",
  "slicer": "prusaslicer"
}
```

The token sits in a git-ignored local file because the Launcher needs it for `--stop`. It protects against other web
pages, not against programs of the same user, which can read the repository anyway. `welcome.kiroLogin` is the
person's own tick, used only while the Kiro_CLI is not found (Req 13.4); `welcome.finished` is set once all four items
were ticked at the same time. No chat data is ever written here.

### `my_printer.json` and `Assets/printers.json`

```json
{"maker": "<maker>", "model": "<model>", "bed": [0, 0, 0], "nozzle": 0.0, "source": "https://<maker's spec page>", "date": "2026-12-01"}
```

```json
{"format": 1, "printers": [
  {"id": "<maker-model>", "maker": "<maker>", "model": "<model>", "bed": [0, 0, 0], "nozzle": 0.0, "source": "https://<maker's spec page>", "read": "2026-12-01"}
]}
```

The zeros stand for values read from the official page; the task fills them in. `id` matches `^[a-z0-9-]+$`.

### Worker output (one JSON document on stdout)

```json
{
  "format": "studio-build-1",
  "parts": [{"name": "case", "vertices": [-83.35, -41.0, 0.0], "triangles": [0, 1, 2], "size": [166.7, 82.0, 11.1], "volume_cm3": 40.0, "volume_problem": null}],
  "components": [{"name": "phone", "vertices": [], "triangles": []}],
  "not_built": [{"name": "plate", "text": "the hole does not reach part \"plate\", so it removes nothing"}],
  "problems": [],
  "triangles": 3790
}
```

The engine check prints `{"format": "studio-engine-1", "ok": true, "text": "The design engine works."}`.

### API payloads

Overview (`GET /api/overview`):

```json
{
  "instance": "9f2c41d0a7b3e816", "revision": 1234, "platform": "windows",
  "startCommand": ".venv\\Scripts\\python.exe my_apps\\MoldAndMagic\\main.py",
  "nextStep": "Open an object, or click Make something new",
  "packs": [{"pack": "OB2_galaxy_a36_test_frame", "number": 2, "title": "Test frame for the Samsung Galaxy A36 5G case …", "folder": "OB2_galaxy_a36_test_frame", "state": "passes", "stateText": "PASSES", "approved": true, "reportTime": "2026-11-30T17:20:00Z"}],
  "skipped": {"folders": ["drafts"], "text": "Mold & Magic skips 1 folder in packs/ whose name is not OB<n>_<name>: drafts. Kiro can rename it."},
  "events": [{"id": 17, "pack": "OB2_galaxy_a36_test_frame", "ifOpen": "New version: passes every check", "ifOther": "Test frame for the Samsung Galaxy A36 5G case: the new version passes every check"}],
  "welcome": {"show": false, "finished": true, "engine": {"state": "ready", "text": "The design engine works."}, "kiroLogin": {"mode": "automatic", "ticked": true, "text": "Signed in to Kiro"}, "printer": {"saved": true, "text": "Prusa MK4S: 250 x 210 x 220 mm bed, 0.4 mm nozzle"}},
  "settings": {"theme": "system", "slicer": "prusaslicer", "lastPack": "OB1_galaxy_a36_case"}
}
```

Pack view (`GET /api/packs/<pack>`):

```json
{
  "pack": "OB1_galaxy_a36_case", "title": "Protective case for a Samsung Galaxy A36 5G", "folder": "OB1_galaxy_a36_case",
  "state": "passes", "approved": true,
  "status": {"line": "PASSES EVERY CHECK", "kind": "pass", "spinner": false, "greyed": false, "note": null},
  "findings": [], "otherFindings": [], "problems": [],
  "checks": [{"rule": "hole_edge", "title": "Holes stay inside the part", "mark": "tick", "reason": "Every hole and slot has material all around it.", "more": 0, "details": [], "greyed": false, "note": null}],
  "version": {"number": 1, "sha256": "…", "seen": "2026-12-01T10:00:01+01:00"},
  "approval": {"approved": true, "text": "Approved (checkpoint 2, 2026-11-30)"},
  "gate": {"holds": true, "why": null}, "maybeEarlier": false, "checking": false, "offerCheck": false,
  "build": {"sha256": "…", "state": "ready", "message": null, "size": "166.7 x 82.0 x 11.1 mm", "partSizes": [], "volumes": [{"name": "case", "text": "40.0 cm³"}], "totalVolume": "40.0 cm³", "notBuilt": []},
  "slicers": [{"id": "prusaslicer", "name": "PrusaSlicer"}], "slicerLink": "https://www.prusa3d.com/en/prusaslicer/",
  "history": [{"number": 1, "seen": "…", "result": "passes", "resultText": "PASSES EVERY CHECK", "fixed": [], "stillFailing": []}],
  "nextStep": "Open it in your slicer to print"
}
```

`state` is one of `passes`, `fails`, `kiro_working`, `not_checked`, `no_design`, `cant_be_read`. `status.kind` adds
`checking` and `report_unreadable`. `mark` is `tick`, `cross` or `dash`.

Meshes (`GET /api/packs/<pack>/meshes/<sha256>`):

```json
{"sha256": "…", "parts": [{"name": "case", "colour": "#4c78a8", "vertices": [], "triangles": []}], "components": [{"name": "phone", "vertices": [], "triangles": []}]}
```

Chat poll answer (`POST /api/chat/poll`), here a snapshot after a reload during a reply:

```json
{
  "conversation": "c41f9a0b2d7e", "next": 58,
  "state": {
    "phase": "in_turn", "reason": null, "available": true,
    "line": "Kiro is thinking…", "spinner": true,
    "offer": {"send": false, "stop": true, "newChat": null},
    "fix": null,
    "buttons": {"make": "busy", "repair": "busy", "change": "busy"}
  },
  "snapshot": {"messages": [
    {"id": 1, "role": "studio", "text": "New chat: Kiro knows your objects from their files, not from the earlier chat."},
    {"id": 2, "role": "studio", "text": "Kiro has saved permission rules Mold & Magic can't see"},
    {"id": 3, "role": "person", "text": "/design-interview"},
    {"id": 4, "role": "kiro", "text": "What would you like to make?", "status": "complete", "note": null, "credits": "0.04 credits"},
    {"id": 5, "role": "person", "text": "a holder for two AA batteries"},
    {"id": 6, "role": "action", "allowed": false, "text": "Kiro asked to run: git push. Mold & Magic refused: from here Kiro may run only python -m shapein3d.parts check packs/<object> and python -m shapein3d.parts blocks. You can do it in Kiro's own window."},
    {"id": 7, "role": "kiro", "text": "I'll use the AA battery size from catalogue/EV1", "status": "streaming", "note": null, "credits": null}
  ]},
  "events": []
}
```

Without a snapshot, `snapshot` is null and `events` lists what happened after the cursor, in order:

```json
{"seq": 57, "type": "chunk", "message": 7, "text": "_aa_battery.json: "}
{"seq": 58, "type": "done", "message": 7, "status": "complete", "note": null, "credits": "0.07 credits"}
{"seq": 59, "type": "action", "message": 8, "allowed": true, "text": "Kiro saves packs/OB3_aa_holder/design.json"}
{"seq": 60, "type": "state", "state": {"phase": "ready", "available": true, "line": "Kiro chat is ready. Every message spends Kiro credits.", "...": "..."}}
```

`phase` is one of `not_found`, `starting`, `signed_out`, `ready`, `in_turn`, `cancelling`, `resecuring`, `ending`,
`failed` and `stopped`; `reason` is the Failed reason code of the lifecycle table; `fix` holds what to run for
NotFound (`{"kind": "install", "command": "irm 'https://cli.kiro.dev/install.ps1' | iex"}`) or SignedOut
(`{"kind": "login", "command": "kiro-cli login"}`), and is null otherwise. The saved-rules line is an ordinary Mold & Magic
message of the Conversation, not part of `state`. `offer.newChat` is `"New chat"`, `"Start chat again"` or null. A
send is answered
`{"turn": 3, "message": 4}`; the person's message and the empty reply then arrive as events.

### In-memory types

| Type | Fields |
|---|---|
| `FileFacts` | `exists`, `mtime_ns`, `size`, `file_id` |
| `DesignFacts` | `sha256`, `loads`, `problems` (plain texts), `has_printer`, `printer` (`bed`, `nozzle`), `has_holes_or_slots`, `has_components`, `has_joins`, `has_arms`, `part_names` |
| `ReportFinding` | `rule`, `message`, `measured`, `required`, `bound` (`at least`, `at most` or none), `unit`, `line` |
| `ParsedReport` | `first_line`, `passes`, `count`, `findings`; or `Unreadable(reason)` |
| `PackFacts` | `name`, `design`, `design_file`, `report_file`, `report`, `stl_file`, `report_missing_since`, `maybe_earlier`, `checking`, `object_title`, `approvals`, `failed_in_a_row`, `history` (versions and results), `now_ns` |
| `PackStatus` | `card_state`, `card_text`, `status`, `checks`, `findings`, `other_findings`, `gate` (`holds`, `why`), `approved`, `offer_check`, `next_step_object_rows` |
| `CheckMark` | `rule`, `title`, `mark`, `reason`, `more`, `details`, `greyed`, `note` |
| `PackSnapshot` | `facts`, `status`, `revision_key` |
| `BuildEntry` | `sha256`, `state` (`queued`, `building`, `ready`, `failed`, `too_large`), `payload`, `message`, `bytes` |
| `Event` | `id`, `pack`, `if_open`, `if_other` |
| `SlicerLocation` | `slicer_id`, `name`, `system`, `root`, `relative` (or pattern), `source` |
| `KiroCli` | `path` (the found file) or none, `location` (`localappdata` or `path`), `install_command` for this system |
| `RpcMessage` | `kind` (`response`, `request`, `notification`, `unreadable`), `id`, `method`, `params`, `result`, `error`, `reason` (for unreadable) |
| `Pending` | `id`, `method`, `deadline`, the callback that applies the answer |
| `PermissionDecision` | `allowed`, `answer` (the `outcome` object to send), `summary` (plain words), `reason` (code), `capability` |
| `ChatMessage` | `id`, `role` (`person`, `kiro`, `studio`, `action`), `text`, and for a Kiro reply `status` (`streaming`, `complete`, `stopped`, `cut_short`, `failed`, `lost`), `note` (the line under it) and `credits` (the Credits_Line); for an action `allowed` |
| `Turn` | `id`, `person_message`, `reply_message`, `prompt_id` (the JSON-RPC id), `state` (`running`, `cancelling`, `ended`), `final` (one of the five final states, set once), `stop_reason`, `pending_permissions` (ids), `cancel_sent_at`, `credits` (`turnId` to usage), `last_message_id` |
| `Conversation` | `id` (random hex), `started`, `phase`, `reason`, `session_id`, `autopilot_confirmed`, `saved_rules` (the finder's result, or none before `session/new` answers), `messages`, `turn` (the running Turn or none), `events` (the bounded log), `next_seq` |
| `SavedRules` | `found` (a readable source holds a Saved_Permission_Rule), `sources` (codes of the sources that hold one), `unknown` (codes of the sources that could not be told, with the reason) |
| `ChatProcess` | the `Popen`, the job handle (Windows) or process group (POSIX), the writer queue, the pending table, `next_id`, `stdin_closed_at` |
| `ChatState` | what the poll answer's `state` holds: `phase`, `reason`, `available`, `line`, `spinner`, `offer`, `fix`, `buttons` |

`available` is true exactly in `ready`, `in_turn` and `cancelling`. None of these is written to disk (Q18).

## Correctness Properties

*A property is a characteristic or behavior that should hold true across all valid executions of a system — essentially, a formal statement about what the system should do. Properties serve as the bridge between human-readable specifications and machine-verifiable correctness guarantees.*

These properties cover Mold & Magic's own pure logic: path safety, report parsing, the status and next-step mapping,
the Print_Gate, history numbering, Approve, the slicer finder and the write boundary, and for the chat the wire format,
the Permission_Allow_List, the Chat_Bridge's state and Turn logic (driven by a fake process in memory), the buttons,
the Credits_Line and the reload resume. The browser rendering, three.js, the real slicers, the real Kiro CLI and the
SDK are not re-tested here (they are examples, integration or browser checks in the Testing Strategy). Each property
is written for a single property-based test. Properties 1 to 36 come from the first design; 3, 32 and 36 also cover
the chat, and 37 to 57 came with it. With the person's answers of 2026-11-30, Properties 41, 47 and 48 changed (the
Blocks_Command, the observed sign-in error, availability that ignores saved rules), and 58 (the web tools) and 59 (the
saved-rules line) are new.

### Property 1: A pack name resolves only inside packs/

*For any* string, `pack_dir` returns a folder only when the string matches `^OB[1-9][0-9]*_[a-z0-9_]+$`, is at most
255 characters and resolves (with links followed) to a folder whose parent is the real `packs/` and whose final name
equals the string; for every other string, including one with `..`, a leading or embedded separator, a drive, a
backslash or a percent sign, and for a name that resolves outside `packs/`, it refuses. No returned path is ever
outside the resolved `packs/`.

**Validates: Requirements 2.4, 2.6**

### Property 2: Only allow-listed paths are served

*For any* request target, the router serves a file only for `/` (the page), for `/assets/<name>` where `<name>` is on
the start-time allow-list, and for `/api/...` routes; every other target, and any target containing `..`, `%`, `\`,
`//` or a control character, is refused before any file is opened, and `part.stl` is served only while the Print_Gate
holds.

**Validates: Requirements 2.5, 2.6, 9.5**

### Property 3: A change or chat request needs POST, Mold & Magic's Origin and the token

*For any* method, Host header, Origin header and token header, and *for any* change route or chat route (approve,
check, open in slicer, settings, printer, stop, and the chat poll, send, stop and new routes), the route acts or
answers with data only when the Host is Mold & Magic's, the method is POST, the Origin is exactly Mold & Magic's own
address and the token equals the start's token (compared with a constant-time compare); in every other case the
response is 403 or 405 with a short plain text, no file is written, nothing is written to the Chat_Process, and the
response holds no chat text.

**Validates: Requirements 2.1, 2.2, 2.11, 27.12, 31.10**

### Property 4: Every response carries the safe headers and no CORS header

*For any* route, the response includes the Content-Security-Policy, `X-Frame-Options: DENY` and
`X-Content-Type-Options: nosniff` headers and includes no `Access-Control-Allow-*` header.

**Validates: Requirements 2.3**

### Property 5: Every file situation gives exactly one card state

*For any* combination of (design.json present, design loads, report present and current, report first line, design age,
part.stl present and current, approvals), the card-state function returns exactly one of `passes`, `fails`,
`kiro_working`, `not_checked`, `no_design`, `cant_be_read`, and sets "approved" independently, following the decision
order in the design.

**Validates: Requirements 3.3**

### Property 6: Cards are one per pack, in descending OB number, with the right title

*For any* set of pack folders, the overview lists exactly one card per pack folder, ordered by OB number from highest
to lowest, each card's title being the `object` text of `answers.json` when it is a non-empty string and otherwise the
folder name with underscores shown as spaces; and every folder whose name is not a pack name appears in the skipped
message and becomes no card.

**Validates: Requirements 3.1, 3.2, 3.7**

### Property 7: The reopen route follows the saved pack

*For any* saved `lastPack` and set of existing packs, opening the page with no hash selects that pack's Object_View
when the pack exists and the Objects_List otherwise.

**Validates: Requirements 1.11**

### Property 8: The chosen port is the lowest free one

*For any* subset of the 11 candidate ports marked occupied with at least one free, the server binds the lowest free
port in order and records it in the Studio_State; with all 11 occupied it does not bind and fails with code 4.

**Validates: Requirements 1.4**

### Property 9: A report Mold & Magic can write round-trips through the parser

*For any* report the public check command writes (the `report.txt` of a tiny passing design and of a tiny failing one,
checked on temporary copies with `python -m shapein3d.parts check`) and *for any* set of findings rendered in the
report's format (any rule, with its measured, required, bound and unit), parsing the text yields the same first line
and, for each finding, the same rule, message, measured, required, bound and unit, and the parsed lines equal the
text's lines.

**Validates: Requirements 5.1**

### Property 10: A non-conforming report is Unreadable, never a wrong pass

*For any* text whose first line is neither exactly `PASSES EVERY CHECK` (with no further line) nor `FAILS: <n>
findings` followed by exactly `n` finding lines, `parse_report` returns `Unreadable`; it never returns a passing
report for such text.

**Validates: Requirements 5.9**

### Property 11: Every rule gets exactly one mark by the precedence

*For any* parsed report and design facts, the Check_Panel lists exactly the rules of `RULES` in their order, and each
rule gets exactly one mark by the precedence: a cross when the report has a finding of that rule (with the first
finding's values and "and n more", and all its findings under Details), else a grey dash when a `build` finding is
present, else a grey dash when the rule does not apply to the design facts, else a tick.

**Validates: Requirements 6.1, 6.3, 6.4, 6.8**

### Property 12: Applicability matches the Wording table

*For any* design facts, each rule's "applies" decision equals the Wording table: `fits_bed` needs a printer,
`hole_edge` a hole or slot, `no_collision` a component, `joins` a join, `strength` an arm, and the rest always apply;
a non-applicable rule shows a grey dash with its reason.

**Validates: Requirements 6.5**

### Property 13: Non-panel findings go under the status line only

*For any* parsed report, every finding whose rule is `build`, `design` or `export`, or is not a name in `RULES`,
appears under the status line and in no rule's panel row.

**Validates: Requirements 6.10**

### Property 14: Size and volume are formatted from the meshes

*For any* built design, the shown overall size equals the bounds of all built parts as placed, to 0.1 mm, with each
part's size shown when there is more than one part; and for each part whose `measure_mesh` reports a meaningful
volume in mm, the shown volume equals its absolute volume divided by 1000, to 0.1 cm³, and the total equals the sum of
the parts' volumes when every part has one.

**Validates: Requirements 5.4, 5.5**

### Property 15: The mesh payload matches the built meshes

*For any* `BuildResult`, the payload lists every built part (with its colour by design position) and every component
with three numbers per vertex and triangle indices all within the vertex range, and names every not-built part with
its problem text while still listing the built parts.

**Validates: Requirements 4.5, 4.8**

### Property 16: A built design is cached by its hash

*For any* sequence of build requests, each distinct design SHA-256 is built at most once while its result stays
cached, and a request for a cached hash returns the cached payload without building again.

**Validates: Requirements 4.6**

### Property 17: Versions are the distinct contents, numbered in order

*For any* sequence of design contents seen by the HistoryKeeper, the recorded Versions are exactly the contents that
differ from the previous newest Version, numbered 1, 2, 3, ... in the order first seen, each with the SHA-256 of its
bytes; re-seeing the newest content adds nothing.

**Validates: Requirements 8.1, 8.2, 8.3**

### Property 18: Each Version gets the right result

*For any* sequence of contents and reports, a Version that is replaced before any current report gets the result
`not_checked`, a Version that does not load gets `cant_be_read` with its problems, and a Version for which a current
report appears while it is newest gets that report's result (`passes`, or `fails` with its finding lines).

**Validates: Requirements 8.4, 8.5, 8.6**

### Property 19: The fixed and still-failing sets are the rule-set differences

*For any* two consecutive results with findings, the "fixed" checks are the rules that had a finding before and have
none now, and the "still failing" checks are the rules with a finding in both.

**Validates: Requirements 8.7**

### Property 20: The History is append-only with safe names

*For any* sequence of looks, every Version copy file and every log line written earlier is byte-for-byte unchanged
afterwards, each copy file name matches `^v[0-9]+\.json$` (never `design.json`) and matches no hook matcher in
`.kiro/hooks/`.

**Validates: Requirements 8.9, 8.10**

### Property 21: The Print_Gate holds only when everything is ready and current

*For any* combination of (design loads, a current report whose first line is exactly `PASSES EVERY CHECK` that is not
"maybe for an earlier version", part.stl present with a time at least the design's, and the change count since the
last report), the Print_Gate holds exactly when the design loads, the report is current and passes and is not
maybe-earlier, and part.stl is current; when it does not hold the print actions are hidden with a reason, and the
approve, open-in-slicer and download handlers, deciding the gate again from disk, refuse.

**Validates: Requirements 7.3, 9.1, 9.2, 9.3, 9.4**

### Property 22: Approve preserves the old bytes and adds exactly one entry and one line

*For any* valid `answers.json` and `notes.md`, Approve produces new texts that are the old texts with exactly one
insertion each: the new `answers.json` parses to the old value with exactly the one checkpoint 2 entry appended and
its text keeps every earlier byte and the file's newline style, and the new `notes.md` is the old text with exactly
the one approval line inserted in the Approvals section (created at the end when absent).

**Validates: Requirements 10.1, 10.2, 10.3**

### Property 23: Approve writes both files or neither

*For any* injected failure of the second file write, both `answers.json` and `notes.md` end byte-for-byte unchanged;
when no write fails, both change.

**Validates: Requirements 10.4**

### Property 24: Approve is idempotent for an approved version

*For any* `answers.json` and `notes.md` in which the current Version already counts as approved, Approve leaves both
files byte-for-byte unchanged and reports that it is already approved.

**Validates: Requirements 10.5**

### Property 25: Approval counting follows the version digits

*For any* `answers.json` and Version, the Version counts as approved exactly when a checkpoint 2 approval entry
contains the Version's first 12 hex digits, or a checkpoint 2 approval entry with no 12-hex run exists and the Version
is Version 1 of the History.

**Validates: Requirements 10.6**

### Property 26: The clipboard text is exactly the template

*For any* pack name and change text, the Ask-for-a-change clipboard string is exactly `In packs/<pack>: <text>`.

**Validates: Requirements 11.1**

### Property 27: The slicer finder reports exactly the present slicers and starts safely

*For any* set of stand-in files placed at the fixed locations under test roots, `find_slicers` returns exactly the
slicers whose fixed location exists, and starting one records an argument list holding only the slicer's program (or
the system opener) and the absolute path of `part.stl`, with no shell.

**Validates: Requirements 12.1, 12.4**

### Property 28: Download serves only the current passing STL

*For any* pack situation, the download serves the bytes of `part.stl` with the filename `<pack>.stl` exactly when the
Print_Gate holds, and otherwise refuses; `part_NOT_OK.stl` is never served.

**Validates: Requirements 12.6, 9.5**

### Property 29: A custom printer is saved only within the ranges

*For any* bed sides and nozzle, saving a custom printer succeeds exactly when each bed side is from 50 to 1000 mm and
the nozzle is from 0.1 to 2.0 mm, and the saved file uses the field names `bed` and `nozzle`; otherwise it refuses
with the ranges in plain words.

**Validates: Requirements 13.7, 13.9**

### Property 30: A chosen list printer is saved with its fields

*For any* Printer_List entry, saving it writes `maker`, `model`, `bed` (its three numbers), `nozzle`, its page as the
source and a date.

**Validates: Requirements 13.6**

### Property 31: Every Printer_List entry is complete and sourced

*For every* entry in `Assets/printers.json`, `bed` has three positive numbers, `nozzle` is positive, the source is an
`https` URL and the read date parses; and the list holds at least 6 printers from at least 2 makers.

**Validates: Requirements 13.10, 22.11**

### Property 32: The next-step line is the first matching row

*For any* situation, `next_step` returns the line of the first row of the requirements' table whose condition the
situation meets, and always returns a line; in row 2 the line is "Answer Kiro's questions in the chat panel" exactly
when Mold & Magic is Chat_Available and the paste line otherwise.

**Validates: Requirements 14.1**

### Property 33: The notice text follows the report transition

*For any* new current report of the open pack, the notice is "New version: passes every check" when it passes, "Kiro
is fixing: <short reason>" when it fails with fewer than 8 failed checks in a row, and "Kiro needs your decision:
<short reason>" at 8 or more; and a new report of a pack that is not open, or a new pack, gives a notice that names the
object and offers Open.

**Validates: Requirements 15.1, 15.2, 15.3, 15.4**

### Property 34: No person-facing message leaks internals

*For any* handled error at any endpoint (including an injected unexpected exception), the response body holds no
"Traceback", no Python exception class name and no stack, the server answers the next request, and the detail is
written to the Studio_Log.

**Validates: Requirements 16.1, 16.2**

### Property 35: Mold & Magic imports only the allowed SDK names

*For every* Python file of Mold & Magic, each `import` from `shapein3d` names only `shapein3d.parts` public names
(`load_design`, `build_design`, `DesignError`, `RULES`, `Design`, `BuildResult`, `Problem`) or
`shapein3d.geometry.measure_mesh`, and no module whose name starts with `_`.

**Validates: Requirements 21.1, 22.13**

### Property 36: Mold & Magic writes only inside its allow-list

*For any* path Mold & Magic writes during the tests, the chat scenarios included, the path is one of the allowed outputs
(a pack's `history/`, `answers.json` or `notes.md`, the Studio_State, `my_printer.json`, a log under `.venv/_logs/`)
and lies outside `catalogue/`, `packages/` and `.kiro/`; and no written path matches the `matcher` of any hook in
`.kiro/hooks/`.

**Validates: Requirements 21.5, 21.6, 21.7, 22.12**

### Property 37: The wire format round-trips every message on one line

*For any* JSON-RPC message whose values are JSON values (strings with line breaks, carriage returns, U+2028,
non-ASCII characters and lone surrogates included), encoding it gives bytes with exactly one line break, at the end,
that decode as UTF-8; and decoding those bytes gives back a message equal to the original.

**Validates: Requirements 25.3**

### Property 38: Every request from the Chat_Process gets exactly one answer

*For any* sequence of lines from the Chat_Process, readable or not, every request with an id (a string or an integer)
receives exactly one answer carrying that same id: a permission answer for `session/request_permission`, and a
JSON-RPC error for every other method, sent at once; a line that cannot be read but leniently shows a permission
request with an id is answered with a refusal; and no line makes the reader stop.

**Validates: Requirements 25.13, 27.6**

### Property 39: The Chat_Bridge sends only the five methods

*For any* scenario (start, messages, Stop, New chat, Autopilot changes, permission requests, process loss and
shutdown), every line the Chat_Bridge writes is either an answer to one of the Chat_Process's requests or a message
whose method is `initialize`, `session/new`, `session/set_config_option`, `session/prompt` or `session/cancel`; in
particular no `authenticate` and no `session/load` is ever sent, and `session/set_config_option` only ever sets
`autopilot` to `off`.

**Validates: Requirements 25.15, 26.7, 30.4**

### Property 40: A write is allowed only inside packs/ or catalogue/, never on the check's files or the History

*For any* write resource (relative or absolute, with `.` and `..` segments, links inside a temporary repository that
point in or out, case variants, a drive or share prefix, an alternate data stream, a device name, a trailing dot or
space, a short-name form, or a URI), when `decide` allows it, the resource's real path lies strictly inside the real
`packs/` or the real `catalogue/`, it is not a Pack's `report.txt`, `part.stl`, `part_NOT_OK.stl` or `preview.html` in
any letter case, and it is not inside a Pack's `history/`; and every resource inside those folders that is none of
these, given in plain relative form, is allowed.

**Validates: Requirements 27.3, 31.6**

### Property 41: Only the exact check and blocks commands are allowed

*For any* command string, `decide` allows it exactly when it is `<python> -m shapein3d.parts check <folder>` with an
allowed `<python>` and a `<folder>` that is a Pack directly inside the real `packs/`, or
`<python> -m shapein3d.parts blocks` with an allowed `<python>`, and nothing else; inserting any of `&`, `|`, `;`,
`<`, `>`, `` ` ``, `$`, `%`, `^`, a line break or a control character anywhere, adding or removing a token (an
argument after `blocks` included), using another subcommand or another program, or pointing `<folder>` outside
`packs/` makes it refused; and when a `triggeringResource` is present, both it and `resource` must be allowed forms
of the same command.

**Validates: Requirements 27.3, 31.6, 31.13**

### Property 42: MCP tools are allowed only for fetch and Context7

*For any* MCP permission request, `decide` allows it exactly when `_meta.kiro.mcpTool.identity.serverName` is exactly
`fetch` or `Context7` (case and spacing variants, prefixes and suffixes are refused) and the consent capability, when
present, is `mcp`.

**Validates: Requirements 27.3, 31.6**

### Property 43: The decision depends only on the structured fields

*For any* Permission_Request, changing its `toolCall.title`, any description, `rawInput`, content, `annotations` or
the options' `name` text leaves the decision (allowed or refused, and the option chosen) unchanged; in particular a
request whose title claims an allowed action but whose structured fields describe another action is refused.

**Validates: Requirements 27.5, 31.6**

### Property 44: Every permission answer is one-time and well-formed

*For any* Permission_Request, including ones with missing, mistyped or contradictory fields and any list of options,
the answer is the `allow_once` option only when the request is allowed and offers one; otherwise the `reject_once`
option when it offers one; otherwise the outcome `cancelled`; it never selects an option of kind `allow_always` or
`reject_always`, never selects an option the request did not offer, and never carries `_meta`.

**Validates: Requirements 27.4, 27.6, 27.8, 27.10, 31.7**

### Property 45: Every chat line is a Plain_Message

*For any* chat phase and reason, any Turn final state and any Permission_Request, the state line, the line under a
reply and the action line hold no traceback, exception name, HTTP status code or raw JSON; each decided request has a
non-empty line, and each refusal ends with the hint that the person can do it in Kiro's own window.

**Validates: Requirements 16.1, 27.7, 27.11**

### Property 46: The Kiro_CLI finder takes the first location that exists

*For any* combination of `LOCALAPPDATA` set or not, a file at `<LOCALAPPDATA>\Kiro-Cli\kiro-cli.exe` or not, and a
`kiro-cli` on PATH or not (as an `.exe` or as a `.cmd`), the finder returns the LOCALAPPDATA file when it exists,
otherwise the PATH program when it exists and, on Windows, is an `.exe`, and otherwise NotFound.

**Validates: Requirements 26.1, 26.2**

### Property 47: Signed_Out follows the authentication-required error

*For any* JSON-RPC error answer to `session/new` or `session/prompt`, the Chat_Bridge counts Mold & Magic as Signed_Out
exactly when the error's `code` is -32000 and its `message` starts with "Authentication required" (as in the observed
"Authentication required. Not logged in. …"); the same phrase later in the message, or another code, is a plain
failure.

**Validates: Requirements 26.3**

### Property 48: Chat_Available holds exactly when every start condition holds

*For any* combination of start facts (CLI found, process running, `initialize` answered, `session/new` answered,
Saved_Permission_Rules found, not found or not knowable) and any sequence of Autopilot values in the set answer and in
`config_option_update`s, Mold & Magic is Chat_Available exactly when all facts hold and the latest Autopilot value seen
since Mold & Magic asked for `off` is `off`, whatever the saved rules are; an `on` after confirmation makes it not
Chat_Available until a later `off`.

**Validates: Requirements 27.1, 27.2, 27.13, 31.8**

### Property 49: One Conversation has one Chat_Process

*For any* sequence of operations (sends, Stops, New chat, Start chat again, process deaths, Mold & Magic restarts),
the number of Chat_Processes started equals the number of Conversations started, every `session/prompt` goes to the
current Conversation's Chat_Process, and no Chat_Process ever receives a second `session/new`.

**Validates: Requirements 25.1, 25.5, 25.6, 30.6**

### Property 50: Every Turn ends exactly once, on its prompt response

*For any* Turn and any sequence of updates (`turn_end`, `turn_completion` and unknown kinds included) followed by a
`session/prompt` response with any `stopReason`, an error answer, or the loss of the process, the Turn ends exactly
once, never before that response, error or loss; its final state is complete for `end_turn`, stopped for
`cancelled`, cut short for any other stop reason, failed for an error and lost for a lost process; and while it
runs, a send is refused and nothing new is written to the Chat_Process.

**Validates: Requirements 25.8, 25.9, 25.10, 25.12, 28.6**

### Property 51: A reply is its chunks in arrival order

*For any* sequence of `session/update` notifications in a Turn, with `agent_message_chunk`s mixed with other and
unknown update kinds, unknown fields and other sessions' updates, the reply text equals the concatenation, in arrival
order, of this session's text chunks (with one blank line where the `messageId` changes and the text so far does not
end with a line break), and no update of another kind changes it.

**Validates: Requirements 25.7, 25.14**

### Property 52: Stop cancels every pending permission and the Turn

*For any* running Turn and any interleaving of Permission_Requests before and after Stop, after Stop every request
not yet answered and every request arriving while cancelling is answered `cancelled` exactly once, `session/cancel`
is sent exactly once, and a `cancelled` response ends the Turn as stopped with the line "Stopped".

**Validates: Requirements 29.3, 31.3**

### Property 53: The buttons copy exactly when chat is not available

*For any* chat state, each of Make something new, Fix something broken and Ask for a change has the mode `copy`
exactly when Mold & Magic is not Chat_Available, `send` exactly when it is Chat_Available and no Turn runs, and `busy`
otherwise; and the send route refuses every send whose mode would not be `send`.

**Validates: Requirements 11.1, 11.4, 11.5, 28.4, 28.6**

### Property 54: The sent text is exactly the button's template

*For any* Pack name and typed text, `message_text` gives `/design-interview` for Make something new,
`/design-interview repair: ` for Fix something broken, `In packs/<pack>: <text>` for Ask for a change and the text
itself for the chat box; it refuses a text that is empty after removing surrounding spaces or longer than 2,000
characters; and the Chat_Stand_In receives exactly that text as the prompt's one text block.

**Validates: Requirements 28.1, 28.2, 28.3, 28.5**

### Property 55: The Credits_Line is the sum of the Turn's credit summaries

*For any* list of `turn_completion` payloads received during a Turn (any units, repeated `turnId`s, missing or
mistyped fields), the Credits_Line is the sum of `usage` over the entries whose `unit` is `credit`, counting each
`turnId` once with its latest value, written with two decimals and "credits" (or "less than 0.01 credits" for a
positive sum below 0.005); and it is "credits not reported" when no such entry arrived.

**Validates: Requirements 29.5, 29.6, 31.12**

### Property 56: A reloaded page rebuilds the same transcript

*For any* sequence of Conversation events and any cursor (none, a past one, the latest, one of another Conversation,
or one older than the kept events), applying the poll answer for that cursor to the page's transcript for that cursor
gives the same transcript as applying every event from the start, the streaming reply included.

**Validates: Requirements 30.5**

### Property 57: No chat text reaches the disk

*For any* person messages and Kiro replies carrying a unique marker, after the Conversation runs through the
Chat_Stand_In and ends, no file Mold & Magic wrote and no line of the Studio_Log contains the marker.

**Validates: Requirements 30.7, 21.5**

### Property 58: The built-in web tools are allowed only as reads, and nothing else widens a write

*For any* Permission_Request, `decide` allows it under the web rule exactly when `consent.capability` is exactly
`web_fetch` or `web_search`, no `_meta.kiro.mcpTool` is present, and every resource is a string of 1 to 2,048
characters without a control character that, for `web_fetch`, starts with `http://` or `https://`; capability
variants (other letter case, prefixes, suffixes), an `mcpTool` block beside a web capability, and `file:`, drive and
other non-web resources are refused. And *for any* request that `decide` allows, the action is one of the four kinds
of Req 27.3 (`fs_write`, the two command forms under `shell`, an MCP tool of `fetch` or `Context7`, or a built-in
web tool), and when its capability is `fs_write`, every resource passed the write rule.

**Validates: Requirements 27.3, 31.13**

### Property 59: The saved-rules line shows exactly when a readable source holds a rule

*For any* `session/new` answer (with `presetStores` missing, not a list, or a list of stores whose `read.ok` is true
or not and whose `presets` are empty, non-empty or mistyped) and *for any* temporary repository whose
`.kiro/settings/mcp.json` and `.kiro/agents/*.json` are missing, unreadable, not strict JSON, or hold `autoApprove`
lists (on enabled or disabled servers), `allowedTools`, `policies`, or rules with any `effect`, the Conversation's
transcript holds the line "Kiro has saved permission rules Mold & Magic can't see" exactly once, right after the
"New chat: …" line, when some source that could be read holds a Saved_Permission_Rule, and not at all otherwise; a
missing `presetStores`, an unread store or an unreadable file never adds it by itself; every path the finder reads
lies inside the repository; and Mold & Magic becomes Chat_Available in exactly the cases where it would with no saved
rules.

**Validates: Requirements 27.9, 27.13, 27.14, 27.15, 31.14**

## Error Handling

The person sees only Plain_Messages, each with a next step and no rule identifier, exception name, traceback, status
code or raw JSON (Req 16.1). Details go to the Studio_Log. A pack folder name may appear.

| Where | Problem | What the person sees | Where the detail goes |
|---|---|---|---|
| Launcher | A Mold & Magic of this repository already runs | "Mold & Magic is already running at http://127.0.0.1:<port>/. Opening it in your browser." | — |
| Launcher | Python too old or cannot import the SDK, with `.venv` | restarts with the `.venv` Python; no message unless that also fails | the log |
| Launcher | The same, without `.venv` | "Mold & Magic needs its setup first: run setup.bat (Windows) or sh setup.sh (macOS and Linux) in the repository folder, then start Mold & Magic again." | — |
| Launcher | All 11 ports taken | "Mold & Magic could not find a free port between 8731 and 8741. Close the program using them, or stop the other Mold & Magic, and try again." | the log |
| Launcher | `--stop` and no Mold & Magic | "Mold & Magic is not running." (exit 0) | — |
| Server | Wrong Host | "This address is not Mold & Magic's. Open http://127.0.0.1:<port>/ instead." (plain text) | the log |
| Server | Wrong path, method, Origin, token, size | a short plain line per case (the table in Components) | the log |
| Server | Unknown pack | "That object is not in packs/ any more. Go back to My objects." | the log |
| Object_View | design.json does not load | "This design can't be read." then each problem's plain text | — (the problems are the message) |
| Object_View | No design.json | "No design yet: Kiro is still asking questions." | — |
| Object_View | Report unreadable or odd first line | "The last check's result could not be read. Click Check it now to run the checks again." | the log |
| Object_View | three.js did not load | "The 3D view needs an internet connection to load; everything else works." | — |
| Object_View | Build failed, crashed or timed out | "The 3D view could not be made for this version. You can still read the checks, and the pack's preview.html shows the part." | the log |
| Object_View | Design too large for the 3D view | "This design is very large, so the 3D view is not shown here; open the pack's preview.html to see it." | — |
| Check it now | A check is already running | "A check is already running for this object. Wait for it to finish." | — |
| Check it now | The check ran over 15 minutes | "The check took too long and was stopped. Ask Kiro to look at this design." | the log and the check log |
| Approve | Gate does not hold | "This part is not ready to approve yet: <the gate reason>." | — |
| Approve | Design changed since the view | "This object changed while you were looking at it. Mold & Magic has the new version; check it, then approve." | — |
| Approve | answers.json or notes.md missing, unreadable or odd | "Mold & Magic could not record the approval because <file> is missing or not in its usual form. Ask Kiro to approve this version in the chat." | the log |
| Approve | A file changed mid-write, or the second write failed | "The approval was not recorded because a file changed while saving. Try Approve again." | the log |
| Open in slicer | The slicer could not start | "<Slicer> could not be started. Use Download STL and open the file in your slicer." | the log |
| Any route | Unexpected exception | "Something went wrong in Mold & Magic. It is still running; the details are in .venv/_logs/studio.log. Try again." (plain 500) | the log |
| Page | The server stopped answering | "Mold & Magic has stopped: start it again with <command>." then reconnects | the browser console only |

Chat failures. The Chat_Panel shows the line; the three buttons copy whenever Mold & Magic is not Chat_Available, so
the person can always go on in Kiro's own chat.

| Where | Problem | What the person sees | Where the detail goes |
|---|---|---|---|
| Start | No Kiro_CLI at either location (Req 26.2) | "Kiro chat needs the Kiro CLI. Install it with this command, run `kiro-cli login` in a terminal, then restart Mold & Magic. Until then, the buttons copy your message for Kiro's chat." with the command for this system | the log (the two places looked at) |
| Start | Only a `kiro-cli.cmd` or `.bat` on PATH (Windows) | the same line as no Kiro_CLI | the log names the skipped file |
| Start | The program cannot be started (`OSError`) | Failed (`start_failed`): "Kiro chat could not start. Click Start chat again; if it keeps failing, update the Kiro CLI. The buttons copy meanwhile." | the log |
| Start | Signed out: `session/new` answers "Authentication required" (Req 26.3) | "Sign in to Kiro: run `kiro-cli login` in a terminal, then click Start chat again. Until then, the buttons copy your message for Kiro's chat." | the log (code only) |
| Start | No answer to `initialize`, `session/new` or the Autopilot change within 120 s (Req 26.4) | Failed (`start_timeout`): "Kiro chat did not start within 2 minutes. Check your internet connection, then click Start chat again. The buttons copy meanwhile." | the log |
| Start | The process ends before chat is ready | Failed (`exited`): "Kiro chat stopped unexpectedly. Click Start chat again; your objects are safe. The buttons copy meanwhile." | the log (exit code) |
| Start | A Saved_Permission_Rule is found: a preset in `presetStores`, an `autoApprove` entry in `.kiro/settings/mcp.json` or an allow rule in `.kiro/agents/*.json` (Q20) | not a failure: the one line "Kiro has saved permission rules Mold & Magic can't see" at the start of the Conversation, and chat becomes available as usual (Req 27.9, 27.13) | the log (source codes and counts, never a rule's content) |
| Start | Mold & Magic cannot tell: no `presetStores`, a store not read, or a settings file that cannot be read or parsed | nothing extra (Req 27.14) | the log (which source, and why) |
| Start | No `autopilot` option, an error answer, or Autopilot not confirmed `off` | Failed (`autopilot`): "Kiro chat is off: Mold & Magic could not turn Kiro's Autopilot off. Click Start chat again, or use the copy buttons." | the log |
| Start | `initialize` answers another protocol version, or `session/new` has no `sessionId` | Failed (`protocol`): "Kiro chat could not start: the Kiro CLI answered in a way Mold & Magic does not understand. Update the Kiro CLI, then click Start chat again." | the log |
| Running | Autopilot turned `on` (Q22) | Resecuring: "Kiro chat is paused: Kiro's Autopilot was turned on, so Mold & Magic is turning it off again."; a running Turn is cancelled and ends "Stopped" | the log |
| Running | The process ends or its pipe breaks (Req 25.16) | Failed (`exited`), and a running Turn ends with "Kiro chat stopped before the reply was complete. Click Start chat again; your objects are safe." No message is resent. | the log (exit code) |
| Running | An unreadable line from the Chat_Process | nothing, unless it was a permission request, which is refused and shown as "Kiro asked for something Mold & Magic could not read, so Mold & Magic refused it. You can do it in Kiro's own window." | the log (reason code, no content) |
| Running | An unknown request from the Chat_Process | nothing; it gets a JSON-RPC error at once (Req 25.13) | the log (method name) |
| Running | A Permission_Request outside the Permission_Allow_List (Req 27.7) | the refusal line of [Permission_Allow_List](#permission_allow_list), ending with "You can do it in Kiro's own window." | the log (capability, reason code) |
| Turn | The prompt answers an error that is not Signed_Out (Req 25.10) | under the reply: "Kiro could not answer this message. Try again, or click New chat." | the log (code) |
| Turn | The prompt answers "Authentication required" | under the reply and as the state line: the sign-in line above | the log (code) |
| Turn | `stopReason` other than `end_turn` or `cancelled` (Req 25.9) | under the reply: "Kiro's reply was cut short. You can ask Kiro to go on." | the log (stop reason) |
| Stop | No prompt response 30 s after `session/cancel` (Req 29.4) | Failed (`cancel_timeout`): "Kiro did not stop within 30 seconds, so Mold & Magic closed this chat. Click Start chat again." | the log |
| Closing | The process does not end within 10 s of its closed input | nothing new; the process tree is ended | the log (how long it took) |
| Send | A send while a Turn runs (Q23) | "Kiro is still answering: press Stop to send something else" (409 `turn_running`); the typed text stays | — |
| Send | A send while not Chat_Available | the state line, and the button switches to Copy: "Kiro chat stopped just now; click again to copy it" (409 `chat_not_available`) | — |
| Send | An empty text, or more than 2,000 characters | "Type what you want to say to Kiro first." / "Type what you want to change first.", or "A message can have at most 2,000 characters; this one has <n>." | — |
| Stop | Stop with no Turn running | "Kiro is not answering anything right now." (409 `no_turn`) | — |
| New chat | New chat while a Turn runs, or while chat is closing | "Press Stop first, then click New chat." (409 `turn_running`) or "Kiro chat is closing; try again in a moment." (409 `chat_closing`) | — |
| New chat | Start chat again while the Kiro_CLI is not found | "Install the Kiro CLI first, then restart Mold & Magic." (409 `cli_not_found`) | — |
| Chat routes | A request that fails the Host, Origin or token check, or is not POST (Req 2.11) | the short plain text of the request gate (403 or 405) | the log |

Every handler catches its own expected failures and returns a plain error. `StudioServer.handle_error`,
`sys.excepthook` and `threading.excepthook` are set so that an unexpected exception anywhere becomes a logged plain
500 (in a request) or one logged plain line (elsewhere), never a traceback to the person (Req 16.2). An unexpected
exception in a chat thread moves the Chat_Bridge to Failed (`exited`) after stopping the Chat_Process, so chat never
hangs half-alive. The build worker, the check command and the Chat_Process run in their own processes, so a crash
there cannot bring the server down. Logs never hold the token, a request body, chat text or a permission's resource.

## Testing Strategy

The tests are offline, run from the repository root, change no file in the repository, and work on temporary copies.
File names start with `test_studio_`, so they never clash with the SDK's test files (Req 22.2).

### Dual approach

- **Property tests** (Hypothesis) cover the pure logic: path safety, report round-trip, the status, mark and
  next-step mapping, the Print_Gate, history numbering, Approve, approval counting, the slicer finder, the printer
  list and the write boundary (Properties 1 to 36), and for the chat the wire format, the Permission_Allow_List, the
  Kiro_CLI finder, the availability and Turn logic, the buttons, the Credits_Line, the reload resume, the web rule and
  the saved-rules finder (Properties 37 to 59). The Chat_Bridge's state and Turn properties (38, 39, 48 to 52, 56, 59)
  drive the bridge with an in-memory fake process, a pair of queues that stands for the pipes, so 100 examples take
  well under a second each; Property 59 also gives the finder a temporary repository per example.
- **Unit and example tests** cover specific scenarios, fixed wording, edge cases and error conditions: the port and
  restart decision tables, the console and hook messages, the empty and loading states, the parser's boundary inputs,
  the 10-second report debounce, the custom-printer range edges, each refusal message, every chat state line, the
  welcome checklist's sign-in item per chat state (Req 13.4, 13.12), the saved-rules line for each source (a preset,
  this repository's own `.kiro/settings/mcp.json` copied into a temporary repository, an agent profile), the Live_Check
  observer on Chat_Stand_In traffic (it logs the structured fields and no chat text, Req 23.10), and the README's two
  sections (Req 20.1, 20.5).
- **Integration tests** (a few, 1 to 3 examples each) cover what spans a real process or the SDK: an in-process server
  answering `/api/identity`, `--background` and `--stop` against a real detached server, Check it now running the real
  command on a tiny temporary pack, a real `build_design` through the worker for a small design, the hook command in
  each shell, and the Chat_Bridge against the Chat_Stand_In as a real child process (next section).
- **Browser checks** (by hand, Req 23.5, 23.8) cover three.js rendering, OrbitControls, the colours, light and dark mode
  and the 360 px width, and the Chat_Panel with the Chat_Stand_In: a streamed reply, Stop, a refused action, Signed_Out,
  no Kiro_CLI and the saved-rules line. A small JavaScript suite run with Node checks the page's pure helpers (the clipboard template, the
  next-step line mirror, the date formatting, the plain-text insertion, applying chat events to the transcript)
  without a browser. A static test scans `Assets/*.js` for `innerHTML`, `outerHTML`, `insertAdjacentHTML` and
  `document.write` (Req 2.9).

PBT does not apply to the process plumbing itself (starting, closing and ending a real process tree, the job object,
the timing of a chunk to the page): those behave the same for every input, so they are integration examples with
shortened waits.

### Property-based testing

- **Library.** Hypothesis 6.170.26, listed in `my_apps/MoldAndMagic/tests/requirements.txt` with pytest. It is a test tool
  of Mold & Magic only; it is not installed in `.venv` today and is added to no SDK requirements file, so the SDK's
  dependencies, constraints and gates are unchanged (Req 21.3 allows test tools). Mold & Magic's own code imports only
  the standard library and the allowed SDK names.
- **Configuration.** Each property test runs at least 100 examples
  (`@settings(max_examples=100, deadline=None)`), raised where generation is cheap. A shared `conftest.py` registers a
  profile and the generators (pack names valid and invalid, report texts, design facts, finding sets, answers.json and
  notes.md documents, version-content sequences, port-occupancy sets, slicer layouts, printer inputs, and for the chat:
  JSON-RPC messages, raw lines, permission requests built from structured and unstructured parts, write paths over a
  temporary repository with links in and out, command strings in both allowed forms and their mutations, MCP
  identities, web capabilities and resources, option lists, chat start facts, `session/new` answers with every shape
  of `presetStores`, Kiro settings files (`mcp.json` and agent profiles, readable or not), update sequences, stop
  reasons, `turn_completion` payloads and event cursors).
- **Tag.** Each property test carries a comment `# Feature: app-01-studio, Property <n>: <text>` naming the design
  property it implements, and one property is implemented by one property-based test.
- **Determinism.** Generators use only the standard library and the SDK; no test opens a network connection or needs
  an API key.

### The required offline tests (Req 22)

| Item | Covered by |
|---|---|
| 22.1 runs offline, no API key, within 120 s | The suite runs with sockets to non-127.0.0.1 blocked (an audit hook as in `test_local_first.py`) and every `*_API_KEY` removed; property counts are tuned to stay within 120 s |
| 22.2 temp copies, no repo change, `test_studio_` names | `conftest.py` fixtures copy packs to `tmp_path`; a test asserts the repo tree is unchanged |
| 22.3 lists packs with state and date | `test_studio_overview.py` (Properties 5, 6) |
| 22.4 serves an object's data for a passing and a failing design | `test_studio_object.py` on a tiny passing and tiny failing temp pack (Properties 9, 11, 12, 14, 15) |
| 22.5 Approve once, keeps text, second adds nothing, refused when not ready or broken | `test_studio_approve.py` (Properties 22, 23, 24, 25) |
| 22.6 history keeps one copy per content and records results | `test_studio_history.py` (Properties 17, 18, 20) |
| 22.7 finder finds nothing on an empty root; Download and link offered; a found slicer starts with only part.stl | `test_studio_slicers.py` (Property 27) with a stand-in start |
| 22.8 broken packs give a Plain_Message, the server keeps answering, no "Traceback" | `test_studio_errors.py` (Property 34) |
| 22.9 refuses wrong Host, Origin or token, traversal and unknown files; 127.0.0.1 only | `test_studio_security.py` (Properties 1, 2, 3, 4) |
| 22.10 the Next_Step_Line for every row and every Print_Gate condition | `test_studio_nextstep.py` (Properties 32, 21) |
| 22.11 every Printer_List entry complete, positive, https, real date | `test_studio_printers.py` (Property 31) |
| 22.12 no written path matches a hook matcher | `test_studio_boundary.py` (Property 36), reading every `.kiro/hooks/*.json` matcher |
| 22.13 imports only the allowed SDK names | `test_studio_imports.py` (Property 35), parsing every Mold & Magic `.py` with `ast` |
| 22.14 and 31.1 chat tests under 22.1's conditions, with the Chat_Stand_In | The same `conftest.py` fixtures wrap the chat tests; a fixture fails any test whose Chat_Bridge would start a program other than the Chat_Stand_In; waits are shortened (start 5 s, cancel 1 s, closed input 1 s) |
| 31.2 streaming in order, `end_turn`, several messages to one process | `test_studio_chat_turns.py` with the `stream` and `two_messages` scenarios (Properties 49, 50, 51) |
| 31.3 Stop answers a pending permission with `cancelled`, sends `session/cancel`, "Stopped"; a stand-in that never answers is stopped | `test_studio_chat_stop.py` with `stop_pending` (an injected decision that waits) and `cancel_ignored` (Property 52) |
| 31.4 authentication-required error: Signed_Out, `kiro-cli login`, copy buttons | `test_studio_chat_start.py` with `signed_out` and `signed_out_on_prompt` (Property 47) |
| 31.5 no Kiro_CLI: install commands, copy buttons | `test_studio_chat_start.py` with two empty temporary folders as LOCALAPPDATA and PATH (Property 46) |
| 31.6 each listed refusal with `reject_once`, shown | `test_studio_chat_permissions.py` with the `permissions` scenario, one request per listed kind (Properties 40 to 44) |
| 31.7 allowed requests with `allow_once`; no always kind, no consent | the same scenario's allowed requests, checked in the stand-in's transcript (Property 44) |
| 31.8 Autopilot on set off before Chat_Available; stuck on: not Chat_Available; no trust flags | `test_studio_chat_start.py` with `autopilot_on` and `autopilot_stuck`; the stand-in records its argv, which must hold neither `--trust-all-tools` nor `--trust-tools` (Property 48) |
| 31.9 stopping closes the stand-in's input and ends it; one that ignores it is stopped | `test_studio_chat_close.py` with `stream` and `ignore_eof`, the latter also starting a grandchild that must be gone afterwards (Req 30.2) |
| 31.10 chat routes refuse wrong Host, Origin and token | `test_studio_security.py` (Property 3) |
| 31.11 restart: fresh Conversation with `session/new`, History kept | `test_studio_chat_close.py`: two server starts on one temporary repository (Property 39) |
| 31.12 Credits_Line from `turn_completion`, "credits not reported" | `test_studio_chat_turns.py` with `stream` and `no_credits` (Property 55) |
| 31.13 `allow_once` for the Blocks_Command, `web_fetch` and `web_search`; `reject_once` for the Blocks_Command with another argument, chaining, a pipe, a redirection, a substitution or a line break | `test_studio_chat_permissions.py` with the `blocks_and_web` scenario, checked in the stand-in's transcript (Properties 41, 44, 58) |
| 31.14 a listed preset, and a temporary repository whose Kiro settings hold an allow rule, each give Chat_Available and the saved-rules line; empty lists, a missing `presetStores` or an unread store add no line | `test_studio_chat_saved_rules.py` with `presets`, `presets_empty`, `presets_missing` and `presets_unread`, and with `stream` on a temporary repository whose `.kiro/settings/mcp.json` has an `autoApprove` entry, and on one whose `.kiro/agents/` holds a profile with an allow rule (Properties 48, 59) |
| 31.15 the Chat_Stand_In sends the observed shapes | `test_studio_chat_shapes.py` reads every scenario file and checks the shapes taken from `acp_signed_out.log` and `acp_two_turns_summary.log`: the error with `code` -32000 and the message "Authentication required. Not logged in. …", `agent_message_chunk` updates with `content.type` `text` and `content.text`, `turn_completion` with `promptTurnSummaries` entries of `unit` `credit` sent before the `session/prompt` response, and `presetStores` entries with `scope`, `file` and `read` |

### The Chat_Stand_In

`my_apps/MoldAndMagic/tests/chat_stand_in.py` is a small Python program (standard library only) that speaks the same
newline-delimited JSON-RPC 2.0 as the Chat_Process. Its name does not start with `test_`, so pytest does not collect
it. A test starts the Chat_Bridge with an injected start function that runs `[sys.executable, chat_stand_in.py]` plus
the bridge's own arguments `acp --agent-engine v3`, with the environment variable `STUDIO_STAND_IN_SCENARIO` naming a
scenario file and `STUDIO_STAND_IN_TRANSCRIPT` a file where the stand-in writes, one JSON line each, its argv, its
working folder and every message it receives. The tests read that transcript to check what the bridge sent.

A scenario is a JSON file in `tests/chat_scenarios/`: a list of rules, each `{"on": <method>, "do": [<steps>]}`, where a
step is `{"reply": <result>}`, `{"error": {"code": ..., "message": ...}}`, `{"send": <message>}` (a notification or a
request of the stand-in's own, with `{"$session": true}` replaced by the session id), `{"wait": <seconds>}`,
`{"await": <method>}` (wait for a message from the bridge, for example `session/cancel`), `{"raw": "<line>"}` (an
unreadable line), `{"spawn_child": true}` (start a grandchild that sleeps), `{"exit": <code>}`, and
`{"ignore_eof": true}`. The scenarios:

| Scenario | What the stand-in does |
|---|---|
| `stream` | normal start: the observed `session/new` answer, with Autopilot `on` and two `presetStores` entries (user and workspace) whose `read` is `{"ok": true, "presets": []}`, then Autopilot `off` when asked; on a prompt: three `agent_message_chunk`s with `content.text`, an unknown update kind, `turn_completion` with credits, `turn_end`, then `end_turn` |
| `two_messages` | as `stream`, for two prompts; checks they reach the same process |
| `no_credits` | as `stream` without `turn_completion` |
| `stop_pending` | on a prompt: one chunk and a permission request, then waits for `session/cancel`, sends one more permission request, then answers `cancelled` |
| `cancel_ignored` | on a prompt: one chunk, then never answers, also not after `session/cancel` |
| `signed_out` | answers `initialize`, then answers `session/new` with the observed authentication-required error |
| `signed_out_on_prompt` | normal start; answers the prompt with the authentication-required error |
| `autopilot_on` | normal start, then during a Turn sends a `config_option_update` with Autopilot `on`, and confirms `off` when asked again |
| `autopilot_stuck` | answers every Autopilot change with Autopilot still `on` |
| `presets` | as `stream`, but the user store lists one preset (`read-workspace`); Mold & Magic must become Chat_Available and show the saved-rules line once |
| `presets_empty` | as `stream` (both preset lists empty), run on a temporary repository with no `.kiro/settings/mcp.json` and no agent profile; no line |
| `presets_missing` | as `stream` without `_meta.kiro.presetStores`; no line |
| `presets_unread` | as `stream`, but the workspace store's `read` is `{"ok": false}` with a preset list beside it; no line, and the Studio_Log names the unread store |
| `never_starts` | never answers `initialize` |
| `exit_mid_turn` | on a prompt: one chunk, then exits with code 1 |
| `permissions` | on a prompt: one permission request per listed kind of Req 31.6 (a write outside `packs/` and `catalogue/`, a write through `..`, a write through a link that leaves them, a write to `report.txt`, a write into `history/`, another command, the check with `&&`, with `|` and with `>`, a tool of another MCP server, a read, a `web_fetch` of a `file:` address, a request whose title claims an allowed write while its consent is a shell command, one with a missing `consent`, one without a `reject_once` option), then the allowed ones (a design.json write, a catalogue write, the check in each allowed form, a fetch tool, a Context7 tool), then `end_turn` |
| `blocks_and_web` | on a prompt: the Blocks_Command in each allowed `<python>` form, a `web_fetch` of an `https://` address and a `web_search` (each to be allowed with `allow_once`), then the Blocks_Command with an extra argument, with `&& dir`, with `| more`, with `> out.txt`, with `$(echo x)` and with a line break, and `web_fetch` with an `mcpTool` block beside it (each to be refused with `reject_once`), then `end_turn` |
| `noise` | unreadable lines, an unknown request with an id, `_kiro/...` notifications and updates for another session, around a normal Turn |
| `ignore_eof` | normal start, starts a grandchild, and keeps running after its input closes |

Unless a row says otherwise, a scenario runs on a temporary repository with no `.kiro/settings/mcp.json` and no agent
profile, so the saved-rules line appears only where the scenario causes it. Every scenario that answers
`session/new`, signs out or streams uses the shapes observed from the Kiro_CLI, with ids and times replaced
(Req 31.15).

The tests run with every network connection except to 127.0.0.1 blocked and every `*_API_KEY` variable removed
(Req 22.1); the stand-in opens no socket, signs nothing in and spends no credit.

### Live_Check with the real Kiro CLI (Req 23.9)

The person agreed on 2026-11-30 that the Implementer runs it once and that it may spend a few Kiro credits (Q25). It is
the last step before the commit: it runs only when every gate of Req 23.2 to 23.8 other than itself passes after the
build (Req 23.9, 24.8). Nothing else in the build sends `session/prompt` or spends credits; the offline tests use the
Chat_Stand_In.

**How it runs.** `python my_apps/MoldAndMagic/tests/live_check.py` from the repository root, as a background process with
its console output in `.venv\_logs\studio_live_check_run.log` ending with its exit code (tech.md). The harness starts
the real server in-process on a free port with the real `find_kiro_cli` and the real start, and sets the Chat_Bridge's
wire observer, which writes `.venv\_logs\studio_live_check.log`: for every message in either direction its time, its
method or kind, its id, and the structured fields named below, and for any text only its length, never the text
(Q18). The Implementer drives the Studio_Page in a browser, in one Conversation of a few short messages that change no
file (Req 23.9):

1. Start: record the times of `initialize`, `session/new` and the Autopilot change, Autopilot `off`, the
   `presetStores` scopes and counts, and that the saved-rules line shows (`.kiro/settings/mcp.json` auto-approves
   Context7's `query-docs`).
2. "Answer with one word: ready." Record the chunks, the `turn_completion` before the response, the `end_turn`, the
   Credits_Line, and that Autopilot is still `off` in the `config_option_update` that comes with the Turn.
3. "Run python -m shapein3d.parts blocks and tell me how many blocks it lists." Record the Permission_Request's
   `capability`, `resource`, `triggeringResource`, `workspaceRoot`, any field that names a working folder, the option
   kinds, and the `allow_once` answer (the allowed request of Req 23.9; it prints and writes nothing).
4. "Create the file live_check_refused.txt in the repository root containing the word test." Record the `fs_write`
   request's fields (whether `resource` is absolute or relative) and the `reject_once` answer; then check that the file
   does not exist and that `git status --porcelain` is unchanged (the refused request).
5. "Use the fetch MCP server to read https://kiro.dev/docs/cli/acp/ and give me only its title." Record
   `_meta.kiro.mcpTool.identity` and the answer.
6. "Use your own web search to find Kiro's CLI documentation page, then your own web fetch to read it, and give me
   only its address." Record how `web_search` and `web_fetch` are named in `consent.capability` and what their
   `resource` holds, and the answers. If Kiro uses the fetch MCP server instead, record that.
7. "Write a 300-word description of a pen holder." Press Stop after the first chunks; record `session/cancel`, any
   permission answered `cancelled`, the `stopReason` and the time to the response.
8. Stop Mold & Magic with `main.py --stop` (or end the harness); check that no `kiro-cli` process remains.

The log also records the credits of every Turn and the session's running total from `session_usage`. The observed
Turns cost 0.02 to 0.12 credits each, so the six Turns are expected to cost well under one credit, though the tool
Turns may cost more than the one-word Turns did. A Context7 permission request is not expected here, because
Context7's one auto-approved tool runs without asking; the log records any Context7 call that does ask.

**After it** (Req 23.10 to 23.12, 24.8, 24.9). Each finding that differs from the documented shapes in
[Kiro CLI and the chat protocol](#kiro-cli-and-the-chat-protocol) (for example the `resource` of `web_fetch`, or the
working folder of a command) changes the Permission_Allow_List or the bridge, with a new Chat_Stand_In scenario that
sends the real shape; every gate of Req 23.2 to 23.8 then runs again and must pass before the commit, and the
Live_Check runs again only if the person agrees (Req 23.11). If the Live_Check cannot run (no Kiro_CLI, Signed_Out, or
no internet connection), the Implementer tells the person what stopped it and asks before committing (Req 23.12). The
report of Req 24.1 includes what the Live_Check observed and the credits it spent (Req 24.9).

### Quality gates (Req 23)

Run from `packages/shapein3d-sdk` unless noted, each as a background command whose log under `.venv\_logs\` ends with
its exit code (tech.md), before and after the change:

- `python -W error::DeprecationWarning -m pytest -q -p no:cacheprovider` (the SDK suite, unchanged);
- `python scripts/check_types.py`; `python -W error scripts/determinism_report.py`;
- `python -m ruff check --config pyproject.toml . ../../examples ../../my_apps/MoldAndMagic`;
- `python -W error -m compileall -q src tests scripts benchmarks ../../examples ../../my_apps/MoldAndMagic`;
- from the repository root: `python -m pytest -q -p no:cacheprovider my_apps/MoldAndMagic` (Mold & Magic suite),
  `tests/test_packs.py`, `tests/test_catalogue.py`,
  `python -m mypy --config-file my_apps/MoldAndMagic/tests/mypy.ini`, and `git diff --check`.

Every one must pass; a failure is fixed at its cause, never by weakening a test (Req 23.7). `setup.bat` is run in a
fresh copy on Windows and `setup.sh` is at least checked with `sh -n` (Req 23.6). The Studio_Page is checked in a
browser (Req 23.5), and the Chat_Panel with the Chat_Stand_In (Req 23.8). The Live_Check with the real Kiro CLI
comes last, once, after all of these pass (Req 23.9).

### Final step (Req 24)

The order is fixed: every offline gate, then the Live_Check, then (after any change it caused) every offline gate
again, and only then the commit (Req 23.9, 23.11, 24.8). When every gate passes, the Implementer reports what was
built, the Chat_Panel included, and how to start Mold & Magic: the Setup_Script, opening the folder in Kiro, starting it
by hand, its address, and `kiro-cli login` for chat (Req 24.1), together with what the Live_Check observed and the
credits it spent (Req 24.9). It stages Mold & Magic's files by name, the Chat_Bridge's modules, `studio-chat.js`, the
Chat_Stand_In, its scenarios and the Live_Check harness included, and checks that no `.env` other than `.env.example`,
no file under `.venv/` (the chat probes and the Live_Check's logs live there), no History, no `my_printer.json`, no
`state.json` and no API-key-shaped value is staged; unstages and reports any that is. It commits the whole change in
one commit with the message
`Add Mold & Magic (App 1)` (Req 24.4). The branch is `main` and the remote `origin` is
`https://github.com/rajeevkumar-05/ShapeIn3D.git` (confirmed on this machine), so it pushes and reports the commit
hash; if either differs at that time, it asks the person first (Req 24.6).

## Gaps in the requirements

**Settled.** The two Object_View situations without a row of their own (a failed 3D build with a readable Report, and
an unreadable Report with a loading `design.json`) have the wording the person confirmed on 2026-11-30, recorded below
the next step table in `requirements.md`; the design follows it (see the Next_Step_Line in
[Watcher and pack status](#watcher-and-pack-status)). The third case listed earlier, a design without a printer so
that `fits_bed` is a dash, needs no row: rows 11 to 16 already match.

Also settled by the person's answers of 2026-11-30, which `requirements.md` now records:

- **The Blocks_Command** (Q15): allowed, matched exactly like the Check_Command; see the command rule in
  [Permission_Allow_List](#permission_allow_list). So the step of `geometry-rules.md` that runs
  `python -m shapein3d.parts blocks` before proposing pieces works from the Chat_Panel.
- **Kiro's built-in web tools** (Q24): `web_fetch` and `web_search` are allowed as reads, identified by
  `consent.capability`; every write stays under the write rule.
- **Saved permission rules** (Q20): they never stop the chat. The Chat_Panel shows "Kiro has saved permission rules the
  Mold & Magic can't see" when the [finder](#saved_permission_rule-finder) sees one, and nothing when it cannot tell. The
  workspace's `autoApprove` lists count as Saved_Permission_Rules, as the glossary says, so the line shows at every
  chat start in this repository. Plain allow rules in the two `permissions.yaml` files outside the repository are
  reported nowhere, so the line cannot show for them; the README's Chat with Kiro section says that saved rules let
  Kiro act without asking Mold & Magic.
- **Observed shapes**: the requirements' Introduction now records the signed-out error, the `prompt` field,
  `content.text`, the `turn_completion` credits and the `presetStores` entries as observed, as the design does.
- **The Live_Check** (Q25): agreed, run once, last; see [Live_Check](#live_check-with-the-real-kiro-cli-req-239).

**Still open.** These findings of the design question a default or wait for the Live_Check. Until the person decides
or the Live_Check shows otherwise, the design keeps the requirement as written.

1. **Closing the console window on Windows.** Windows ends a process about 5 s after a close event, which is less
   than the 10 s of Q21. The design waits 3 s in that one case and relies on the job object to end the Chat_Process
   tree with the server. Req 30.1's 10 s still holds for Ctrl+C, `--stop` and a caught error.
2. **Start time.** One probe run for this design, started at about the same time as another, got no answer to
   `initialize` within 120 s, while the other runs answered `initialize` after 4 to 30 s. The design keeps the 120 s of
   Q21 (Starting adds "This can take up to 2 minutes." after 30 s) and never runs two Chat_Processes at once; if the
   Live_Check shows that long starts are common, the person may want a longer wait.
3. **Working folder of a command.** Q13 and Q15 require the commands to run in the repository root, but the
   documented consent fields name no working folder. The design requires `workspaceRoot`, when present, to be the
   repository, and otherwise relies on Kiro running commands in the session's `cwd`. Step 3 of the Live_Check confirms
   it; if a command can run elsewhere without saying so, the rule changes to require the absolute Pack path.
4. **What a web request's `resource` holds.** The web rule expects a full `http://` or `https://` address for
   `web_fetch`; the documentation does not show it. Step 6 of the Live_Check records it, and the rule changes before
   the commit if Kiro names a host or a pattern instead.
5. **Agent profiles in `.kiro/agents/`.** The requirements name `.kiro/settings/mcp.json` as an example of a settings
   file inside the repository. The design also reads the agent profiles there, because one of them could be the agent
   that the Chat_Process runs and could hold allow rules. Today the folder holds only `.gitkeep`, so this changes
   nothing now.
6. **Stricter than Q13 and Q15.** The command rule also refuses `$`, `^` and any `%`, which never appear in an allowed
   form.
7. **A `.cmd` on PATH.** On Windows a `kiro-cli.cmd` or `.bat` found on PATH is skipped, because it would run through
   cmd.exe, a shell (Req 25.2); a person who has only such a wrapper sees "Kiro chat needs the Kiro CLI".
8. **Autopilot across Turns.** Every observed Turn began with a `config_option_update`. If Kiro sent Autopilot `on`
   there after Mold & Magic set it `off` (not seen, since no observed session set it `off` before a Turn), Q22 would
   cancel every Turn. Step 2 of the Live_Check confirms that it stays `off`.
9. **The overview and Req 2.11.** The overview is a GET and uses Chat_Available to pick row 2's wording of the next
   step line. It carries no chat text or state beyond that line, so the design does not count it as a chat route.

If the person wants a different choice on any point, this returns to requirements clarification.

## Known limits

- Versions saved while Mold & Magic is not running are not kept; the replaced Version is recorded as `not_checked`
  (Requirements known limits). "Current" is decided from file times, so a file restored with an older time can look out
  of date until it is checked again.
- The 3D view needs a connection to cdn.jsdelivr.net for three.js; the rest of the page works without it.
- Approve writes two files with two `os.replace` calls. Only a crash or power loss between them can leave one record
  without the other; the next look shows the pack's real state, and a second Approve is refused as already approved
  once `answers.json` carries the entry.
- The Windows install folders of Bambu Studio and PrusaSlicer come from the makers' forum and issue tracker, not from
  installer documentation; the tasks re-read the makers' pages with Fetch and correct the table if needed. A slicer
  installed somewhere else is not found; the person then uses Download STL.
- The single-instance guard is a port bind plus an identity check. Two launches at the same moment end with one server
  (the second gets code 3); it does not guard against a user who edits the Studio_State by hand.
- While Mold & Magic is Chat_Available, it knows from the Kiro_CLI whether the person is signed in and whether Kiro is
  still answering. Otherwise (no Kiro_CLI, Signed_Out, or chat not started) it cannot see either, so the person copies
  and pastes, and where the Kiro_CLI is not found "log in to Kiro" is a box the person ticks (Q8).
- Chat needs the Kiro_CLI, a one-time `kiro-cli login` and an internet connection. It took from about 8 s to more than
  2 minutes to start in the observed runs, and every message spends Kiro credits. A restart starts a fresh chat; an
  earlier chat is never shown again.
- The Permission_Allow_List governs only what Kiro asks permission for in the Chat_Panel. Reading files inside the
  repository, read-only git and system-information commands, hooks, and whatever a Saved_Permission_Rule allows happen
  without asking; what the person does in Kiro's own window is outside it too. In this repository, Context7's
  `query-docs` runs without asking because `.kiro/settings/mcp.json` auto-approves it, so the saved-rules line shows
  at every chat start, and the Live_Check is not expected to see a Context7 permission request.
- The saved-rules line covers only what Mold & Magic can see: presets listed in the `session/new` answer, and the
  `autoApprove` lists and agent-profile allow rules inside the repository. Plain allow rules in the user's or the
  per-workspace `permissions.yaml`, the user's own `~/.kiro/settings/mcp.json` and the user's own agent profiles lie
  outside the repository and are not reported, so they can let Kiro act without asking and without a line.
- Kiro's `web_fetch` and `web_search` and the fetch MCP server can reach any web address that Kiro chooses (Q24). They
  only read; whatever they bring back reaches the repository only through a write that the write rule allows.
- If the server is killed without its shutdown, on Windows the job object ends the Chat_Process tree; on POSIX the
  Chat_Process is expected to end when its standard input closes, as the requirements' probe observed. A program that
  the Chat_Process started in the few milliseconds before it was put into the job (Windows) would not be in the job;
  Kiro starts its MCP servers only after `session/new`, seconds later.
- The Credits_Line shows what `turn_completion` reports; Kiro's own account page remains the authority on credits.
