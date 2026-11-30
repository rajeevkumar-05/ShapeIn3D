# OB2 Galaxy A36 test frame: notes

The test frame for the Galaxy A36 case in `packs/OB1_galaxy_a36_case/`, printed first to check the fit. It comes
from the same design interview (2026-11-30); the answers are in `answers.json`. The full record of sources and
measurements is in `packs/OB1_galaxy_a36_case/notes.md`.

## Sources

- Phone size 162.9 x 78.2 x 7.4 mm: `catalogue/PH4_galaxy_a36.json`, from Samsung's official Galaxy A36 5G page,
  https://www.samsung.com/ie/smartphones/galaxy-a/galaxy-a36-5g-awesome-lavender-256gb-sm-a366blvgeub/
- Camera island, flash and raised key strip: measured on Samsung's official gallery photos of the phone (front
  `545285973`, back `545285976`, sides `545285979` and `545285980`), scaled to the official height.
- Top and bottom openings: the pointer dots on the "Device layout and functions" drawings, pages 5 and 6 of the
  official user manual (SM-A366_A566_UG_EU_15_Eng_Rev.1.2_250602.pdf, linked from
  https://www.samsung.com/ie/support/model/SM-A366BLVGEUB/).
- The person agreed to the pieces at checkpoint 1 on 2026-11-30 and asked to leave the SIM tray covered.
- The person approved `preview.html` of the test frame and of the case at checkpoint 2 on 2026-11-30.

## Design

The same as the case in `packs/OB1_galaxy_a36_case/design.json` (body, pocket, lip teeth and every opening), with
two cutouts through the back:

- 101.85 x 68.8 from x -76.75 to 25.1, the middle of the back up to the camera;
- 52.15 x 37.45 from x 24.6 to 76.75 and y -3.05 to 34.4, beside the camera and flash.

What remains of the back is a 5 mm strip inside the walls and a 3 mm ring around the camera slot and the flash hole,
all 2.7 thick like the case's back, so the phone sits exactly as high as in the case.

## What to check with the test frame

1. The phone snaps in and stays in, and the teeth hold the screen's edge without pressing on the display.
2. Every opening lines up: the camera and flash, the buttons (both press freely), the USB-C plug goes fully in,
   the bottom speaker, the two bottom holes (microphone and air vent) and the two top holes (microphone and speaker).
3. With the phone in the frame, lying back-down on a flat table, it does not rock on the camera bump.

If something is off, say which opening and roughly by how much (for example "half the hole's width toward the USB-C
port"); the case and the test frame are then adjusted together.

## References

The same designs as the case, found by web search on 2026-11-30. Their pages block automated reading, so the
licences are not recorded. Nothing from them is copied.

| Design | Link | Licence |
|---|---|---|
| Galaxy A36 Flexy case, by Varhorn | https://www.printables.com/model/1761426-galaxy-a36-flexy-case | not read |
| Samsung Galaxy A36 Hard Case, by Startedtech | https://www.printables.com/model/1465170-samsung-galaxy-a36-hard-case | not read |
| Samsung A56 / A36 rigid PETG / PLA case, by dan_diaconescu | https://www.printables.com/model/1474414-samsung-a56-a36-rigid-petg-pla-case | not read |
| Samsung Galaxy A36 phone case, PLA/PETG friendly with TPU option | https://makerworld.com/en/models/2951864-samsung-galaxy-a36-phone-case-pla-petg-friendly-wi | not read |

## Check count

Failed checks in a row: 0

- 2026-11-30 PASS, 0 findings
