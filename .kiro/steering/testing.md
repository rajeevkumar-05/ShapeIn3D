---
inclusion: always
---

# Testing

- Run the SDK's existing tests before and after any change; they must keep passing. From `packages/shapein3d-sdk`: `python -m pytest -q` (pytest is not an SDK dependency: `pip install pytest`).
- Every new function in `shapein3d.parts` has tests that run offline with no API key.
- Every pack must pass the check. `tests/test_packs.py` re-checks all packs offline.
- Every app has at least one offline test that runs with no API key.
- Before submitting, run the unseen-request test: 10 requests for objects not in `packs/`. Record how each ended (passed, approximated, or declined with an alternative) in `tests/unseen_results.md`.
