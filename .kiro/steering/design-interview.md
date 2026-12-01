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
4. **Printer.** Model or bed size, nozzle, material. If `my_printer.json` exists in the repository root (saved by ShapeIn3D Studio), offer its `bed` and `nozzle` as the default; if the person does not know their printer, use a 220 x 220 x 250 mm bed and a 0.4 mm nozzle.
5. **Preferences.** Separate pieces or one, wall thickness, cut-outs, style.
6. **Read-back.** Summarise everything in a short list. The person confirms or corrects. Then run the capability check and propose the pieces (checkpoint 1). Say plainly what is approximated from blocks or cannot be made, with an alternative. Wait for agreement.

## Repair

`/design-interview repair: ` asks for a part that mends or replaces a broken real item. Ask what broke, what it fits or attaches to, and the broken piece's sizes (measured, or from a photo next to a bank card), then follow the usual stages.

## After checkpoint 1

Only after checkpoint 1 is agreed, write the design and let the design-check loop run.
