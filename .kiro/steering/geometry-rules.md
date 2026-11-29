---
inclusion: always
---

# Geometry rules

## Sizes

Never invent a size. Get it in this order:

1. `catalogue/`.
2. The official spec page, read with Fetch. Then save it to `catalogue/` with its source.
3. Ask the person (ruler or calipers).
4. A photo next to an A4 sheet or a bank card, with the size worked out from the reference.
5. Still unknown: make it a parameter with a range and clearance, and suggest printing a small fit test first.

## Capability

- Before proposing pieces, run `python -m shapein3d.parts blocks` and promise only shapes made from those blocks.
- A shape the blocks do not offer directly: build it from blocks (for example, rounded corners from cylinders) and say so at checkpoint 1.
- Not possible (screw threads, embossed text, spheres, organic curves): say so at checkpoint 1 and offer an alternative (a hole for a heat-set insert, a label slot).

## References

- References inform; measurements decide.
- Never copy an existing model into `packs/` or the repo.
- Record each reference's link and licence in `notes.md`.
- Sanity check: compare the part's overall size with the references' range, and ask the person if it is far outside.

## Done

Done means the check (`python -m shapein3d.parts check <folder>`) exits 0 AND the person approves `preview.html`.

- Fix every finding in the design. Never weaken or remove a rule.
- After 8 failed checks in a row, stop and explain what keeps failing.
