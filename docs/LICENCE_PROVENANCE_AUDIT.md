# ShapeIn3D Code Ownership and Licence Provenance Audit

**Audited commit:** `1b3c320a8fd5d1830dcf1025169290d4f75931eb` on `main`
**Audit date:** November 2026
**Purpose:** establish what is known about the origin of the repository's source code and third-party dependencies before the owner chooses an open-source licence (Apache-2.0 is under consideration).

> **This is a technical audit, not legal advice.** It does not clear the repository legally, it does not choose a licence, and it does not change the empty `LICENSE` file. Questions of copyright ownership, AI-tool terms and jurisdiction need the owner's confirmation and, where the owner wishes, a lawyer.

**Evidence tags used throughout**

| Tag | Meaning |
|---|---|
| **[REPO]** | Observed directly in the repository or its Git history during this audit. |
| **[LOCAL]** | Observed on the owner's machine outside the repository (Kiro logs and settings, installed package metadata). |
| **[RES]** | Researched externally during this audit (listed in Appendix A). |
| **[SESSION]** | Taken from the development record available to the auditor in the current working session. It is not stored in the repository. |
| **[INF]** | An inference from the evidence, not an observation. |
| **[GEN]** | General knowledge that was not verified here. |
| **[OWN]** | A fact only the owner can confirm. |

---

## 1. Executive summary

**Verdict: READY WITH CONDITIONS.** No third-party source code was found copied into the repository, and no dependency licence conflicts with Apache-2.0 in a technical reading. The conditions concern facts only the owner can confirm and one small item of derived code.

Key findings:

1. **The repository holds only ShapeIn3D-authored files.** All 153 tracked files were enumerated. There are no binary files, no vendored or bundled third-party code, no lockfiles, no copyright notices and no licence headers **[REPO]**.
2. **One author identity.** All 32 commits carry one author name. Ten merge commits were made by GitHub's pull-request merge. There are no `Co-authored-by` trailers and no AI markers in commit messages **[REPO]**.
3. **The code was produced with AI assistance.** Evidence: a Kiro specification folder is committed, its documents refer to scratch scripts named `kiro_*`, and the development record of the current session shows AI agents wrote and reviewed code under the owner's direction **[REPO][SESSION]**. Tasks 1 to 8 were not visible to this audit, so their method is an inference **[INF]**. Git history cannot show how much of the code was machine-written.
4. **Kiro's Code Reference Tracker gives no assurance.** The nine `code-references.log` files on the machine are empty, but Kiro documents the feature as **disabled by default**, and no setting that enables it was found **[LOCAL][RES]**. Empty logs therefore do not show that no similar public code was suggested.
5. **A text comparison found 11 matching lines out of 15,916** between the project's Python files and seven installed libraries. Ten are import statements or documented API idioms. One function, `_webp_canvas_size` in `images.py`, closely parallels logic in Pillow's WebP plugin, using the same format-defined constants and the same structure. It is a re-expression, not a verbatim copy. Pillow's licence is permissive **[REPO]**.
6. **Dependencies are permissive.** Seven runtime packages (one optional) and six build-time packages were reviewed. Licences found are MIT, BSD-3-Clause, PSF-2.0, MIT-CMU, Apache-2.0 and, for a build-time tool, MPL-2.0. None is distributed with the SDK wheel. **[REPO][LOCAL][RES]**
7. **Ownership questions remain** (section 8): sole authorship, any employer or institution claims, which AI tools contributed and under what terms, and how much human authorship the owner can show.

---

## 2. Audit scope and methodology

### 2.1 Scope

Everything tracked by Git at the audited commit, the installed runtime dependencies, the build backend, and local Kiro records that could bear on provenance. Out of scope: legal conclusions, trademark clearance for the names ShapeIn3D, PartScout and SpaceFit, and any code not in the repository.

### 2.2 Methods actually run

| Step | What was done | Result |
|---|---|---|
| Repository identity | Remote URL, branch, working tree, fetch, SHA comparison | `main`; clean; local equals `origin/main` |
| File inventory | `git ls-files`; extension counts; binary detection (null bytes in the first 8,000 bytes of each non-empty file) | 153 files, 0 binary |
| Manifests and vendoring | Searched tracked files for Python, JavaScript, Rust, Go, Java and Ruby manifests, lockfiles and vendor-like directories | Only `packages/shapein3d-sdk/pyproject.toml` has content |
| Notices | `git grep` for copyright, "(c) year", SPDX, "licensed under", "permission is hereby granted", "all rights reserved" over every tracked file at the audited commit | No matches |
| Provenance phrases | `git grep` for "adapted from", "copied from", "taken from", "ported from", "borrowed", Stack Overflow and gist references | Seven matches, all benign: ordinary wording such as "exported from" and "taken from a published specification", and Kiro scratch scripts (section 4.4) |
| URLs | Extracted every URL from source, tests, specs and application files | Only `example.com`, W3C and XMP namespace identifiers |
| Similarity check | Normalized every line of 45 or more characters in 99 tracked Python files and compared it with every `.py` file of `pydantic`, `pydantic_core`, `idna`, `PIL`, `typing_extensions`, `annotated_types` and `typing_inspection` in the project's virtual environment | 11 matches of 15,916 lines (section 4.2) |
| Git history | Authors, committers, trailers and AI words in commit messages | One author name; no trailers |
| Dependencies | Installed package metadata (`License-Expression`, classifiers, `Requires-Dist`, bundled licence files); direct imports found by parsing every tracked Python file; PyPI JSON metadata for build tools | Section 6 |
| Kiro records | Directory listing, file names, empty-file check and a pattern search of log files, plus the user settings file for reference-tracker keys; no conversation content was opened | Section 5 |
| Visibility | One unauthenticated request to the repository's GitHub URL | HTTP 404 |
| Terms and law | Kiro documentation and licence page; US Copyright Office guidance | Section 5.4 |

### 2.3 Method limits

The similarity check is a line-level comparison against seven libraries. It cannot detect copying from other sources, paraphrased code or code that changed in whitespace only beyond normalization. No licence-scanning tool such as ScanCode or FOSSology was available, and none was installed. See section 10.

---

## 3. Repository and Git history findings

| Item | Finding | Evidence |
|---|---|---|
| Remote | `https://github.com/rajeevkumar-05/ShapeIn3D.git` (credentials removed from the URL when recorded) | **[REPO]** |
| State | Branch `main`, working tree clean, `HEAD` equals `origin/main` at `1b3c320` | **[REPO]** |
| Visibility | An unauthenticated request returned HTTP 404, so the repository is not publicly visible, which is consistent with private. Visibility was not changed. | **[REPO]** (request), **[INF]** (private) |
| Commits | 32: 22 ordinary commits and 10 merge commits. Dates 2026-11-13 to 2026-11-16. | **[REPO]** |
| Authors | One author name on all 32 commits; one distinct author email address (not reproduced here) | **[REPO]** |
| Committers | The same name on 22 commits; `GitHub` on 10 (pull-request merges) | **[REPO]** |
| Trailers | No `Co-authored-by` or `Signed-off-by` lines. The only match for an AI-word search in commit messages was a false positive (the word "main" in a merge message). | **[REPO]** |
| Tracked files | 153: 100 Python (52 SDK source, 47 SDK test, 1 other), 33 `.gitkeep`, 7 Markdown, 4 TOML, 3 JSON, and a few configuration files | **[REPO]** |
| Size | SDK source: 8,409 non-blank lines. SDK tests: 23,655 non-blank lines. | **[REPO]** |
| Empty files | `LICENSE`, root `pyproject.toml`, `docker-compose.yml`, `.env.example`, the API and CLI `pyproject.toml` files, `main.py` of the API, both application READMEs | **[REPO]** |
| Licence declared | None. `LICENSE` is empty and `packages/shapein3d-sdk/pyproject.toml` has no `license`, `authors` or licence classifier. The installed `shapein3d-sdk` metadata therefore has no licence. | **[REPO][LOCAL]** |
| Other branches | Eleven local non-`main` branches exist. All are fully merged into `main`, and no local branch holds a commit that is not on `main`, so the audited history is complete for this clone. | **[REPO]** |

**Consequence of the empty `LICENSE` [GEN]:** with no licence, the default under copyright law is that others have no right to copy, modify or redistribute the code. That is the current state of the repository.

---

## 4. Source-code provenance findings

### 4.1 Classification of tracked files

| Group | Files | Classification | Evidence and confidence |
|---|---|---|---|
| SDK source, 13 packages (`packages/shapein3d-sdk/src/shapein3d`) | 52 Python files; the six scaffold packages have empty `__init__.py` | Original ShapeIn3D implementation, produced with AI assistance (section 5) | No copied-code markers, notices or vendored files. Similarity check: section 4.2. Confidence: **high** that it is not copied wholesale from a third party; **not established** how much text each author wrote. |
| SDK tests | 47 Python files | Same as above | Same. The test helper `fake_providers.py` is project-written. |
| Fixtures | 3 JSON files under `tests/fixtures/analysis_result_v1/` | Original. They hold generated identifiers and project data. | Read: `empty_minimal.json` is 78 bytes of project data. High. |
| Documentation | Root `README.md`, SDK `README.md`, `docs/MASTER_ROADMAP.md`, this audit | Original (AI-assisted) | The roadmap and root README were written in the current session **[SESSION]**. They cite external sources by link. |
| Kiro specification folder (`.kiro/specs/task9-image-preparation-security-fixes`) | `bugfix.md`, `design.md`, `.config.kiro` | Original, generated by Kiro in specification mode **[INF]** | `.config.kiro` records a "requirements-first" bugfix workflow. The two documents cite Pillow source locations (for example a plugin file and an approximate line) in 33 lines but contain **no fenced code blocks**, so they do not reproduce Pillow code. High. |
| Placeholders | 33 `.gitkeep` files and the empty files listed in section 3 | No content | Nothing to attribute. |
| Binary files, bundled assets, images, fonts, models | None | n/a | Binary detection found none. |
| Vendored or third-party source trees | None | n/a | No `vendor`, `third_party`, `node_modules` or `site-packages` paths are tracked. |
| JavaScript and other-language manifests | None | n/a | No `package.json`, lockfile, `Cargo.toml`, `go.mod` and similar are tracked. |

### 4.2 Similarity check against installed libraries

99 tracked Python files, 15,916 comparable lines (45 or more characters), 17,599 library lines indexed.

| File | Matching line | Library source | Assessment |
|---|---|---|---|
| `intelligence/images.py` | `model_config = ConfigDict(hide_input_in_errors=True)` | `pydantic/config.py` | Documented API usage, not expressive code |
| `providers/_base.py` | the same line | `pydantic/config.py` | Same |
| `checkpoints/reviews.py` | `from pydantic import BaseModel, ValidationError` | `pydantic/config.py` | Import statement |
| `contracts/analysis.py`, `checkpoint.py`, `measurement_set.py` | `from pydantic_core import PydanticCustomError` | `pydantic/types.py` | Import statement |
| `intelligence/normalization.py` | `@dataclasses.dataclass(frozen=True, slots=True)` | `pydantic/functional_validators.py` | Standard-library decorator |
| `workflows/detection.py` | `from collections.abc import Callable, Iterable` | `pydantic/type_adapter.py` | Import statement |
| `tests/test_contracts_operations.py`, `test_contracts_reviews.py` | `from datetime import date, datetime, timedelta, timezone` | `annotated_types/test_cases.py` | Import statement |
| `intelligence/images.py` | `return (bits & 0x3FFF) + 1, ((bits >> 14) & 0x3FFF) + 1` | `PIL/WebPImagePlugin.py` | **See finding F-1** |

### 4.3 Finding F-1: `_webp_canvas_size` parallels Pillow

- **File:** `packages/shapein3d-sdk/src/shapein3d/intelligence/images.py`, function `_webp_canvas_size` (about 20 lines). **[REPO]**
- **Observation:** the function reads a WebP canvas size from the first chunk. It uses the same format-defined values as a function in Pillow's `WebPImagePlugin.py` (`b"VP8 "`, the start code `9d 01 2a`, the length thresholds 30 and 25, the `VP8L` signature byte `0x2F`, the 14-bit masks) and handles the three chunk types in the same way. The code differs from Pillow's: it uses `struct.unpack_from` instead of Pillow's helper functions and has different control flow. The only line that matches character for character is the `VP8L` size expression.
- **Context:** the same module documents that it follows Pillow's behaviour in several places (`_detected_format`: "by the same tests as Pillow's plugins"; the pixel-count rule "computed as Pillow computes it"; trailing-data behaviour "as Pillow ignores it"). The Task 9 specification documents cite Pillow source lines. This indicates the author read Pillow's source while designing the function. **[REPO]**
- **Assessment:** the constants and field layout are dictated by the WebP file format, which limits how differently the function could be written. It is most plausibly an independent implementation of a specified format that was informed by Pillow's code. Whether it counts as a derivative work is a legal question. **Confidence that no substantial Pillow code was copied: medium to high. Practical risk: low.** Pillow's licence (MIT-CMU, section 6) is permissive and requires keeping its copyright and permission notice in copies of substantial portions.
- **Action:** see section 9, action A-3. The corresponding unresolved question is Q-8.

### 4.4 Other provenance-related observations

| Observation | Evidence | Assessment |
|---|---|---|
| Source cites standards by name: RFC 3986, RFC 3987, RFC 5891, RFC 6838, RFC 8785, WHATWG URL, UTS #46, IDNA2008, ISO 8601, ISO 216, EXIF | `git grep` counts in SDK source | References to specifications, not copied text. No long verbatim passages were found: no source or test line exceeds 259 characters. |
| `A4_PAPER`, `US_LETTER_PAPER`, `ID1_CARD` constants | `contracts/references.py` | Nominal paper and card dimensions are published facts |
| XMP and SVG namespace URIs in test data (`ns.adobe.com/tiff/1.0/`, `purl.org/dc/elements/1.1/`, `www.w3.org/...`) | URL extraction | Identifiers used to build test inputs, not copied documents |
| The Kiro specification mentions scratch scripts `kiro_png_struct_probe*.py` and `kiro_scanner_proto4.py` | `.kiro/specs/.../design.md` lines 952 and 1127 | Scripts written during development in a temporary folder and not committed. They are not third-party code. |
| `pydantic_core` is imported directly (`PydanticCustomError`) but is not declared in `pyproject.toml` | Import scan and manifest | Not a licence issue. `pydantic` pins an exact `pydantic-core` version, so it is installed. |
| Placeholder README and configuration files | Section 3 | No content to attribute |

**No confirmed third-party code was found in the repository.**

---

## 5. AI-assisted code findings

### 5.1 Evidence that AI tools were used

| Evidence | Source |
|---|---|
| A Kiro specification folder with a `bugfix.md` and `design.md` (about 212 KB of text) and a `.config.kiro` that names a "requirements-first" bugfix workflow | **[REPO]** |
| Documents refer to scratch scripts named `kiro_*` | **[REPO]** |
| The current session's record shows the SDK's later tasks (image preparation fixes, media access, normalization, `detect_image`, `apply_reviews`, `DetectionWorkflow`), the roadmap and the root README were written and verified by AI agents under the owner's instructions, with the owner supplying detailed specifications, task briefs and review decisions | **[SESSION]** |
| Kiro application data exists on the machine with sessions from 2026-11-13 to 2026-11-16, matching the repository's commit dates | **[LOCAL]** |
| Configuration directories of other AI tools exist in the user profile: Codex, Claude, Copilot and Gemini. Their contents were not opened. | **[LOCAL]** |

**Not established:** which tool or model wrote any specific file, whether any other tool contributed code to the repository, and how the work of Tasks 1 to 8 was carried out. The session record available to this audit begins after those tasks, so their method is an inference from the Kiro folder and the commit history **[INF]**.

### 5.2 Kiro Code Reference Tracker

| Item | Finding |
|---|---|
| What the feature does | Kiro states that its suggestions may resemble publicly available code, and that code references record the source Kiro used for a recommendation **[RES]** |
| Default | **Disabled by default.** It is turned on in settings ("Allow Kiro to generate code with references") **[RES]** |
| Log files found | Nine `1-code-references.log` files in the Kiro application logs, one per IDE session between 2026-11-13 and 2026-11-16. **All nine are 0 bytes.** **[LOCAL]** |
| Setting found | The user settings file contains no reference-tracker key (only agent trust and notification keys). **[LOCAL]** |
| Pattern search of 365 log files | No matches for code-reference, tracker or licence-field patterns **[LOCAL]** |
| Interpretation | The tracker appears not to have been enabled **[INF]**. Empty logs are therefore **expected whether or not Kiro produced similar public code**. They are not evidence that no externally sourced code was incorporated. |
| Generated suggestions with licence information | None recorded. Because the tracker was apparently off, the audit cannot say whether such information existed. |
| Externally sourced code incorporated | None found by the checks in section 4. This is an absence of evidence, not proof. |

### 5.3 Historical records that were unavailable

- The conversations and agent sessions that produced Tasks 1 to 8 are not in the repository and were not available to this audit.
- Kiro's own session storage exists on the machine, but its conversation content was deliberately not opened. A review of it, if wanted, should be done by the owner.
- Records of any other AI tool were not examined.

### 5.4 Terms and law relevant to AI-generated output

| Topic | Finding | Source |
|---|---|---|
| Kiro licence | The Kiro IDE and CLI are licensed to the user as "AWS Content" under the AWS Customer Agreement (or another written agreement) and the AWS Intellectual Property License | **[RES]** kiro.dev/license |
| Ownership of output and indemnity | **Not verified.** The audit did not read the AWS Customer Agreement or service terms for generated output. The owner should read the terms that apply to their plan. | **[OWN]** |
| Other tools | The terms of Codex, Claude, Copilot and Gemini were not examined, because their contribution (if any) is unknown | **[OWN]** |
| Copyright in AI output | The US Copyright Office's 2025 report states that copyright protects human authorship, that output wholly generated by AI is not protected, that prompts alone do not give enough control, and that human contributions (selection, arrangement, modification, substantial creative direction) are assessed case by case. The report also states that using AI as an assistive tool does not bar copyright in a human-authored work. | **[RES]** (US Copyright Office; secondary summaries) |
| Jurisdiction | The owner's jurisdiction is not known to this audit and other countries differ | **[OWN]** |

**Implication [INF]:** a licence grants only the rights the licensor holds. Any part of the code that has no copyright holder under the owner's law cannot be licensed, but it also needs no licence. The owner's human contributions (the architecture, the specifications and task briefs, the review decisions and the accepted selection and arrangement of the code) are the likely basis of any claim. This is a question for the owner and, if wanted, a lawyer.

---

## 6. Third-party dependency inventory

Versions and licences come from the metadata of the packages installed in the project's virtual environment **[LOCAL]**, which is also what the checks in this repository run against, and from PyPI **[RES]** for build tools. The exact versions used for an earlier wheel build were not recorded.

### 6.1 Runtime dependencies

The SDK declares `pydantic>=2,<3` and `idna>=3.19,<4`, and an optional `images` extra of `Pillow>=13.0.0,<14.0.0` **[REPO]**.

| Package | Installed version | Licence | Relationship | Required? | Obligations for anyone who redistributes it |
|---|---|---|---|---|---|
| `pydantic` | 2.14.3 | MIT | Direct (declared) | Mandatory | Keep copyright and permission notice |
| `pydantic-core` | 2.50.4 | MIT | Imported directly by the SDK; also required by `pydantic` | Mandatory | As above. It is a compiled Rust extension. Its package carries only the MIT file, with no notices for the Rust crates compiled into it. |
| `annotated-types` | 0.8.0 | MIT | Transitive (through `pydantic`) | Mandatory | Keep notice |
| `typing-extensions` | 4.16.0 | PSF-2.0 | Transitive | Mandatory | Keep the Python Software Foundation licence text |
| `typing-inspection` | 0.4.5 | MIT | Transitive | Mandatory | Keep notice |
| `idna` | 3.20 | BSD-3-Clause | Direct (declared) | Mandatory | Keep the copyright notice, conditions and disclaimer; no endorsement use of the author's name |
| `Pillow` | 13.0.0 | MIT-CMU | Direct (declared extra), imported only inside functions | **Optional** (`images` extra) | Keep Pillow's licence file. The Windows wheel includes 8 native modules and a licence file that also lists the notices of 12 bundled libraries (next table). |

Optional extras of these packages (`email-validator`, `tzdata`, documentation and test extras) are not installed and not used.

**Bundled libraries inside the Pillow 13.0.0 wheel** (named in Pillow's own licence file **[LOCAL]**): brotli 1.2.0, freetype 2.14.3, harfbuzz 14.5.0, lcms2 2.19.1, libavif 1.4.2, libjpeg-turbo 3.2.0, libpng 1.6.58, libwebp 1.6.0, openjpeg 2.5.4, tiff 4.7.2, xz 5.8.4 and zlib-ng 2.3.3. Notes:

- FreeType is offered under two mutually exclusive licences (the FreeType License, which requires an acknowledgement, or GPLv2), and the file says the user must choose one **[LOCAL]**. Pillow's file also contains the full GPL text and Apache-2.0 text (inside the libavif section).
- These libraries belong to the Pillow distribution. ShapeIn3D does not copy or bundle them. Anyone who ships a Pillow wheel (for example in a container image or an installed application) must keep Pillow's licence file with it **[GEN]**.

### 6.2 Build-time dependencies

`packages/shapein3d-sdk/pyproject.toml` names `hatchling` as the build backend **[REPO]**. These packages are used only to build the wheel. The wheel's contents are the `shapein3d` package only, so none of them is distributed with it **[REPO]** (checked in an earlier task).

| Package | Version on PyPI at audit | Licence | Relationship |
|---|---|---|---|
| `hatchling` | 1.33.0 | MIT | Build backend, direct |
| `packaging` | 26.3 | Apache-2.0 OR BSD-2-Clause | Transitive of `hatchling` |
| `pathspec` | 1.1.1 | MPL-2.0 (classifier) | Transitive of `hatchling` |
| `pluggy` | 1.7.0 | MIT | Transitive of `hatchling` |
| `tomlkit` | 0.15.2 | MIT | Transitive of `hatchling` |
| `trove-classifiers` | 2026.9.21.13 | Apache-2.0 (classifier) | Transitive of `hatchling` |

### 6.3 Other inventory results

| Area | Finding |
|---|---|
| Test dependencies | The tests use only the standard library's `unittest` plus the runtime packages above. No test framework is declared. |
| JavaScript | No manifest or lockfile in the repository **[REPO]** |
| Native or vendored code in the repository | None **[REPO]** |
| Bundled assets (images, fonts, models, datasets) | None **[REPO]** |
| `pip` in the virtual environment | MIT. A tool, not a dependency. |
| Packages that were never installed or used | `pydantic` extras and Pillow extras. Not audited further. |

**Total reviewed:** 7 runtime packages (including the optional Pillow), 6 build-time packages, and the 12 libraries bundled in Pillow's wheel.

---

## 7. Apache-2.0 compatibility assessment

All statements below are general technical readings **[GEN]**, not legal advice, and rest on the licence identifiers in section 6.

| Dependency group | Licence | Compatibility with an Apache-2.0 SDK that depends on it | Concerns |
|---|---|---|---|
| `pydantic`, `pydantic-core`, `annotated-types`, `typing-inspection`, `pluggy`, `tomlkit`, `hatchling` | MIT | Permissive. Normally compatible. | Notice must be kept by whoever redistributes the package |
| `idna` | BSD-3-Clause | Permissive. Normally compatible. | As above |
| `typing-extensions` | PSF-2.0 | Permissive. Normally compatible. | As above |
| `Pillow` | MIT-CMU | Permissive. Normally compatible. Optional extra, imported only inside functions. | Bundled-library notices travel with its wheel; FreeType needs a licence choice |
| `packaging`, `trove-classifiers` | Apache-2.0 (the first also BSD-2-Clause) | Same licence family. Build-time only. | None for the SDK |
| `pathspec` | MPL-2.0 | A weak (file-level) copyleft licence. It is **build-time only** and is not distributed with the wheel. | Not distributed; no source of it is in the repository |

**Using a library is not copying it.** The SDK imports these libraries and does not contain their source. The only finding that touches third-party source is F-1 (section 4.3), and it concerns Pillow, whose licence is permissive.

**No copyleft or incompatible licence was found** in the runtime or build dependencies, and none is copied into the repository. The only copyleft text in the dependency chain is Pillow's bundled FreeType alternative (GPLv2) and a build-time MPL-2.0 tool, neither of which is distributed with ShapeIn3D.

**Forward-looking, not in the repository:** the roadmap (`docs/MASTER_ROADMAP.md`) considers geometry libraries, including the Open CASCADE kernel under LGPL 2.1 with an exception. Those would need their own licence review before adoption. It is open decision D-01 in the roadmap.

---

## 8. Unresolved ownership questions

| ID | Question | Why it matters | Who can answer |
|---|---|---|---|
| Q-1 | Is the owner the only human who contributed to the code and documentation? Git shows one author identity, but not who else may have contributed text. | Only the copyright holders can license | **[OWN]** |
| Q-2 | Does any employer, school or other party have rights in work done during this period or with this tool? | An employment or institutional claim could override the owner's right to license | **[OWN]**, possibly a lawyer |
| Q-3 | Which AI tools and models produced code or specification text? Kiro is evidenced. Codex, Claude, Copilot and Gemini configurations exist on the machine and may or may not have contributed. | Each tool has its own terms on output ownership and use | **[OWN]** |
| Q-4 | What do the applicable AI-tool terms say about ownership of output and about indemnity? | Determines what rights the owner holds in generated text | **[OWN]** (terms), lawyer |
| Q-5 | How much human authorship can the owner show (architecture, specifications, review decisions, edits)? | Under guidance such as the US Copyright Office's, protection depends on human authorship | **[OWN]**, lawyer |
| Q-6 | In which jurisdiction does the owner reside and publish? | Copyright treatment of AI output differs between countries | **[OWN]** |
| Q-7 | Where did the Task 005A Revision 3 architecture document and the other specifications that guided the code come from, and do they contain third-party text? | They shaped the implementation and may be reproduced in docstrings and READMEs | **[OWN]** |
| Q-8 | Is `_webp_canvas_size` acceptable as an independent implementation, or should it be rewritten or credited? | See F-1 | **[OWN]** |
| Q-9 | Are the names ShapeIn3D, PartScout and SpaceFit free to use? | Not assessed here | **[OWN]**, lawyer |
| Q-10 | What contribution policy will apply after the licence is chosen (contributor agreement, DCO, or none)? | A licence choice should be matched to who may contribute | **[OWN]** |

---

## 9. Recommended corrective actions

None of these actions was performed by this audit.

| ID | Action | Priority | Notes |
|---|---|---|---|
| A-1 | Answer questions Q-1 to Q-7 in writing and keep the answers with the project records | **Before choosing or publishing a licence** | Section 8 |
| A-2 | Read the terms for every AI tool that contributed (starting with Kiro and its licence agreement) and record which apply | **Before choosing a licence** | Section 5.4 |
| A-3 | Decide how to handle `_webp_canvas_size`: (a) keep it and add a comment crediting the WebP format specification and noting the comparison with Pillow's plugin; (b) rewrite it directly from the WebP specification and test it against the existing tests; or (c) keep it and add Pillow's notice to a `NOTICE` file. A rewrite preserves behaviour that the existing tests check. | Medium, before publishing | F-1 |
| A-4 | Consider enabling Kiro's Code Reference Tracker for future sessions and keeping its log with the project records | Medium | Section 5.2. It cannot recover past sessions. |
| A-5 | Before making the repository public, run a licence and similarity scan with a recognised tool (for example ScanCode Toolkit or FOSSology) in a separate environment, and review its results | Recommended before release | This audit could not run one (section 10) |
| A-6 | After the owner chooses a licence: fill in `LICENSE`, add `license` and `authors` to `packages/shapein3d-sdk/pyproject.toml`, and decide whether to add per-file notices or a `NOTICE` file. Keep the copyright line modest and accurate. | After the decision | Out of scope here |
| A-7 | Decide a contribution policy before accepting outside contributions | Before accepting contributions | Q-10 |
| A-8 | Declare `pydantic-core` as a direct dependency, or stop importing it directly | Low | Packaging hygiene, not licensing |
| A-9 | Keep third-party notices with anything that redistributes the dependencies (container images, installers), and keep Pillow's licence file with any Pillow wheel | When distributing an application | Section 6 |
| A-10 | Repeat this audit's dependency and similarity checks before adding the geometry libraries in the roadmap, and before a first public release | At each milestone | Roadmap decision D-01 |
| A-11 | Keep a dated record of tools, models and sources used for each future task (a short note in the task report is enough) | Ongoing | Closes the gap described in section 5.3 |

---

## 10. Audit limitations

1. **No legal analysis.** Licence compatibility readings are technical and general. Ownership of AI output is unsettled and depends on jurisdiction.
2. **Missing history.** The conversation record for Tasks 1 to 8 and any other AI-tool records were not available. Kiro's stored conversations were not opened.
3. **Kiro Code Reference Tracker was effectively off.** Empty logs prove nothing about similarity to public code.
4. **The similarity check is narrow.** It compared lines of at least 45 characters against seven installed libraries. It does not search the wider open-source corpus, paraphrased code or short snippets, and no professional scanning tool was available. A clean result is not a guarantee.
5. **Attribution of authorship by file or line is impossible** from the available records. Git shows one author identity and cannot distinguish human from machine-written text.
6. **Dependency data** came from installed metadata and PyPI at the audit date. The build-tool versions actually used for the Task 14 wheel were not recorded. Licence identifiers are as declared by each project and were not independently verified against their source distributions.
7. **Transitive native code.** The notices of Rust crates compiled into `pydantic-core` are not shipped in its package, so they could not be inventoried.
8. **Repository visibility** was inferred from one HTTP 404 and not confirmed with the owner.
9. **Only the audited commit's files were content-scanned.** The history was inspected for authors, trailers and messages, but earlier versions of files and files deleted in earlier commits were not individually scanned. Other clones, forks or remote branches were not examined.
10. **Trademarks, patents and export rules** were not assessed.

---

## 11. Final verdict

### **READY WITH CONDITIONS**

**Reasoning.**

- *In favour:* the repository contains no vendored or bundled third-party code, no copied licence-bearing files, no binary assets and no conflicting licence headers. Dependencies are permissive and are used, not copied. A line-level comparison against the most relevant libraries found only imports, API idioms and one small, format-defined function that parallels Pillow.
- *Conditions:* the owner has not yet confirmed sole authorship, freedom from third-party claims, or the terms and contribution of every AI tool used. The AI-reference tracker provided no assurance. One function needs a decision (A-3). Section 9 lists the actions, and A-1, A-2 and A-3 should be done before a licence is chosen or the repository is made public.
- *Not a clearance:* this audit does not establish that the code is legally free of third-party claims, and it does not recommend a specific licence.

**Apache-2.0 readiness [INF]:** technically there is no obstacle in the code or its dependencies. Readiness depends on the owner's answers to the questions in section 8.

---

## Appendix A: Sources

Repository and local evidence came from the audited commit, `git` commands on the owner's machine, installed package metadata in `.venv`, and the Kiro application logs and settings listed in section 5.

External sources **[RES]**:

- Kiro, "Code references": <https://kiro.dev/docs/privacy-and-security/code-references/> (the feature shows references to similar public code, is disabled by default, and is configured in Settings).
- Kiro, "License": <https://kiro.dev/license/> (the Kiro IDE and CLI are licensed as "AWS Content" under the AWS Customer Agreement and the AWS Intellectual Property License).
- U.S. Copyright Office, "Copyright and Artificial Intelligence, Part 2: Copyrightability": <https://www.copyright.gov/ai/Copyright-and-Artificial-Intelligence-Part-2-Copyrightability-Report.pdf> and its summary at <https://copyright.gov/newsnet/2025/1060.html>. The statements in section 5.4 summarize search-result snippets and secondary summaries; the report itself was not read in full.
- PyPI JSON metadata for `hatchling`, `packaging`, `pathspec`, `pluggy`, `tomlkit` and `trove-classifiers` (for example <https://pypi.org/pypi/hatchling/json>).

Content from these sources was summarized in the author's own words.
