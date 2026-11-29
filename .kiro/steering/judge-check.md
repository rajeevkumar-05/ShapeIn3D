---
inclusion: manual
---

Start it by typing `/judge-check` in chat.

# Judge check

Install the project from scratch as the README says, run every offline check, and report anything that fails. Change no
tracked file in the repository.

## Steps

1. Create a fresh temporary virtual environment outside the repository with Python 3.12 or later:
   `python -m venv "$env:TEMP\shapein3d-judge"` on Windows, `python3 -m venv /tmp/shapein3d-judge` on macOS or Linux (delete
   an old one first). Below, `<py>` is its interpreter: `$env:TEMP\shapein3d-judge\Scripts\python.exe` on Windows,
   `/tmp/shapein3d-judge/bin/python` elsewhere. Do not use or change the repository's `.venv`.
2. From the repository root, install with the README's commands ("Getting started"), with `<py>` in place of the `.venv`
   interpreter: `<py> -m pip install -e "packages/shapein3d-sdk[geometry-mesh]"`, then `<py> -m pip install pytest`. If the
   SDK does not install, report the error and go to step 7.
3. From `packages/shapein3d-sdk`, run the SDK tests: `<py> -W error::DeprecationWarning -m pytest -q -p no:cacheprovider`.
   They take about ten minutes, so run them as a background process with the output in a log file under `.venv\_logs\`,
   wait until they finish, then read the log.
4. Check every pack: copy each folder `packs/OB*_*/` to a temporary directory and run `<py> -m shapein3d.parts check <copy>`,
   noting its exit code and the first line of its `report.txt`. The copy keeps the pack's own files unchanged. If `packs/`
   holds no pack, note that.
5. Run every app's offline tests: for each folder in `my_apps/`, run its `test_*.py` files with
   `<py> -m pytest -q -p no:cacheprovider <folder>`, with every environment variable whose name ends in `_API_KEY` removed
   for that run. If `my_apps/` holds no app, note that.
6. From the repository root, run `<py> -m pytest -q -p no:cacheprovider tests/test_catalogue.py`, and `tests/test_packs.py`
   as well if it exists.
7. Delete the temporary virtual environment and the pack copies.
8. Report one line per step with PASS, FAIL or "nothing to run". For each failure, give the command, its exit code and the
   first lines of its error. Do not fix anything unless the person asks.
