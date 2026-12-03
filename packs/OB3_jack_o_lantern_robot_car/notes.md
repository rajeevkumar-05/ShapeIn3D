# OB3 Jack-o'-lantern robot car: notes

Made with Mold & Magic's "Build around my parts": `parts_inside.json` lists the parts, and
`python my_apps/MoldAndMagic/studio_body.py make packs/OB3_jack_o_lantern_robot_car` wrote `design.json`.
Edit the parts list and run `make` again rather than editing `design.json` by hand.

## Sources of the sizes

All from `my_apps/MoldAndMagic/Assets/parts_library.json`, which names each source:
- N20 gear motor: Pololu micro metal gearmotor drawing (12 x 10 mm body, 3 mm D shaft, two M1.6 face holes 9 mm
  apart), https://www.pololu.com/category/60/micro-metal-gearmotors. Check the motor length for your gear ratio.
- ESP32 DevKitC V4: Espressif user guide, https://docs.espressif.com/projects/esp-dev-kits/en/latest/esp32/esp32-devkitc/user_guide.html.
- 2 x 18650 holder and SS12D00 slide switch: no single maker; the common sizes. Measure yours before printing.

## Design

- Box body: base (shell, 2 mm walls and floor from the 0.4 mm nozzle) and a flat 2 mm lid, joined by 4 M2.5 screws in
  corner posts (2.2 mm pilot holes, 2.9 mm clearance holes in the lid).
- Axle row at the rear (-x): the two motors, shafts out through the -y and +y walls (3.4 mm holes), each held by
  two M1.6 screws through the wall into its gearbox face and by two cradle walls on the floor.
- Front row (-y wall): the ESP32 at the front, micro USB through the front (+x) wall, vents in the wall beside it.
- Back row (+y wall): the slide switch (lever opening in the +y wall) and the battery holder.
- A 6 mm wire path runs between the rows and between the motors; it is a check-only item, so no part blocks it.
- Every part's box is grown by its keep-out clearance for the "Room for the real item" check.
- The face is cut 0.6 mm into the lid's top: surface detail only. A stem stands on the lid.

## Limits

It designs printable parts that fit the components. It does not simulate motion, balance or motor torque.
The wheels are not part of this design.

## References

No existing model was copied. The layout follows the usual two-motor rear-drive robot car with a caster at the front.

## Check count

Failed checks in a row: 0
- 2026-12-04 PASS, 0 findings
