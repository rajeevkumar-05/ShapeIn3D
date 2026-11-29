---
inclusion: manual
---

Start it by typing `/app-builder-interview` in chat.

# App-builder interview

Use this to help someone build a new app on the ShapeIn3D template, as InteractionKit's README guides new apps.

## Rules

- Ask in stages, at most 3 questions per message.
- Offer a sensible default for each question.

## Stages

1. **The idea.** The app's name, who uses it, the problem it solves.
2. **The objects.** Which existing packs it makes (list `packs/`). A missing object goes through `design-interview.md` first.
3. **Inputs.** What the app's user types or picks, taken from the parameters in each pack's `design.json` (`packs/OB<n>_<name>/`), with the questions behind them in its `answers.json`.
4. **Outputs.** 3D preview, check report in plain words, STL download.
5. **Look and feel.** Theme (Kiroween welcome), colours, assets for `my_apps/<App>/Assets/`.
6. **Read-back and confirm.** Summarise everything. The person confirms or corrects.

## After confirmation

1. Write the spec in `.kiro/specs/<app>/` (requirements, design, tasks).
2. Build the app in `my_apps/<App>/`, following `structure.md`.

Done means its offline tests pass and it works with no API key.
