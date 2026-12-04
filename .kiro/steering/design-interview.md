---
inclusion: manual
---

Start it by typing `/design-interview` in chat.

# Design interview

Use this whenever someone wants an object made. Follow `geometry-rules.md` for sizes, references and capabilities.

## Rules

- Ask in stages, at most 3 questions per message.
- Offer a sensible default for each question.
- Never invent a size.
- If a pack already exists for this kind of object (`packs/OB<n>_<name>/`), its `answers.json` gives the questions and its `design.json` the parameters. `python -m shapein3d.parts check packs/OB<n>_<name>` shows whether it still passes.
- Record every answer in `answers.json` and its source in `notes.md`.

## Stages

1. **The object.** What it is, what it is for, where it will be used. Use thingfinder to look up 2-3 existing designs of this kind of object. Share their typical sizes, common features and known problems, with links and licences.
2. **What it holds or fits.** Get each component's size in the order from `geometry-rules.md`: `catalogue/`, the official spec page via Fetch, ask the person, a photo next to an A4 sheet or bank card, or an adjustable parameter with a fit test.
3. **Use.** The load or weight it carries, heat or outdoors, opening, mounting (screws, wall, desk).
4. **Printer.** Model or bed size, nozzle, material. If `my_printer.json` exists in the repository root (saved by Mold & Magic), offer its `bed` and `nozzle` as the default; if the person does not know their printer, use a 220 x 220 x 250 mm bed and a 0.4 mm nozzle.
5. **Preferences.** Separate pieces or one, wall thickness, cut-outs, style.
6. **Read-back.** Summarise everything in a short list. The person confirms or corrects. Then run the capability check and propose the pieces (checkpoint 1). Say plainly what is approximated from blocks or cannot be made, with an alternative. Wait for agreement.

## Repair

`/design-interview repair: ` asks for a part that mends or replaces a broken real item. Ask what broke, what it fits or attaches to, and the broken piece's sizes (measured, or from a photo next to a bank card), then follow the usual stages.

## After checkpoint 1

Only after checkpoint 1 is agreed, write the design and let the design-check loop run.

## Build around my parts (Mold & Magic)

Use this when the person lists parts they own (from Mold & Magic's "Parts inside" step, or in words such as "a Pi 4B with a 3.5-inch LCD on top").

1. Map each part to `my_apps/MoldAndMagic/Assets/parts_library.json` (id, name or alias) with its count. For a part that is not there, say so and offer to add its sizes by hand: outer box, mounting holes, ports (side, position, size), keep-out clearance, wire exit side, and the source (the person's measurement). Never invent a size.
2. Ask for the body: Box, Cylinder, Sphere, Car (`"body": "car"`, for exactly two drive motors), or let Kiro choose (Box or Cylinder, the smaller). Wall thickness and fit clearance come from the printer (`my_printer.json`).
3. Checkpoint 1: say what each body gives. Box and Cylinder: base and flat lid with 4 screws, screw posts at the mounting holes, an opening for every port, vents beside warm parts, a wire path, motor shafts through the side walls. Car: a long, low box 8 mm off the ground, the motors at the back on raised cradles, two printed 42 mm wheels with a D hole for the 3 mm shaft (its flat is assumed: print one wheel first), a printed front skid, and with the jack-o'-lantern style a face cut through the lid. Sphere: only the shell (two hollow bands and two solid caps, printed flat face down, joined with 3 locating pins); the parts are not placed inside it, and it fails "Room for the real item" when their combined box does not fit the hollow.
4. Write `packs/OB<n>_<name>/parts_inside.json`, then run `python my_apps/MoldAndMagic/studio_body.py make packs/OB<n>_<name>` (writes `design.json`) and `python -m shapein3d.parts check packs/OB<n>_<name>`. Fix by changing the parts list or the body, never by weakening a check. `studio_body.py check` runs the app's own checks by dimensions (room for every part, port and shaft; screws, pins and holes).
5. Say plainly: it designs printable parts that fit the components; it does not simulate motion, balance or motor torque. Each part prints as its own job.
