# OB3 Jack-o'-lantern robot car: notes

A long, low two-wheel robot car body with a front skid and a jack-o'-lantern face cut through its lid.

Made with Mold & Magic's "Build around my parts": `parts_inside.json` lists the parts (body `car`), and
`python my_apps/MoldAndMagic/studio_body.py make packs/OB3_jack_o_lantern_robot_car` wrote `design.json`.
Edit the parts list and run `make` again rather than editing `design.json` by hand.

## Sources of the sizes

All from `my_apps/MoldAndMagic/Assets/parts_library.json`, which names each source:
- N20 gear motor: Pololu micro metal gearmotor drawing (12 x 10 mm body, 3 mm D shaft, two M1.6 face holes 9 mm
  apart), https://www.pololu.com/category/60/micro-metal-gearmotors. Check the motor length for your gear ratio.
- ESP32 DevKitC V4: Espressif user guide, https://docs.espressif.com/projects/esp-dev-kits/en/latest/esp32/esp32-devkitc/user_guide.html.
- 2 x 18650 holder and SS12D00 slide switch: no single maker; the common sizes. Measure yours before printing.

The wheels and the skid are printed parts, so their sizes are this design's own (42 mm wheels, 8 mm tyre width,
16 mm skid). One size is not published: Pololu's text gives the shaft as a 3 mm D shaft but not the distance across
its flat. The hub's D hole assumes 2.5 mm across the flat (parameter `D_ACROSS_FLAT` in `studio_body.py`, measure
yours: 2.4 to 2.6 mm) with 0.1 mm clearance on every side. **Print one wheel first and try it on the shaft.**

## Design

- Body 168.9 x 64 x 25 mm (base and lid), clearly longer than wide; fits the 180 x 180 mm bed. 2 mm walls and floor
  from the 0.4 mm nozzle. Base and flat 2 mm lid joined by 4 M2.5 screws in corner posts.
- Rear: the two motors on raised cradles (6 mm blocks plus two side walls each), shafts out through the -y and +y
  walls (3.4 mm holes) at 13 mm, each held by two M1.6 screws through the wall. A 13.5 mm space behind them keeps the
  wheels clear of the rear corner posts; the slide switch sits there, its lever through the rear wall.
- Middle: the battery holder. Front: the ESP32, micro USB through the front wall, vents in the -y wall beside it.
- Wire paths (check-only items): along the -y wall from the motors to the ESP32, and between the motors.
- Two drive wheels, each its own part printed flat: 42 mm, 8 mm wide, 24 tread grooves across the tyre, 6 lightening
  holes in the web, a 10 mm hub with the D hole. 1 mm between wheel and wall; the 10 mm shaft reaches 6.5 mm into
  the hub. Mold & Magic's 3D view shows them on the shafts; `preview.html` shows them flat, as they print.
- Front skid: a 16 mm post, 8 mm tall, held by two M2.5 screws down through the floor (fit it before the ESP32).
  Wheels and skid stand on one level, so the body is 8 mm off the ground on three points. A plain skid slides
  best on smooth floors.
- The face is cut right through the front of the lid, above the ESP32, so an LED inside glows through: two triangle
  eyes and a triangle nose (squares turned 45 degrees), a 52 mm jagged grin of overlapping squares whose corners make
  the teeth. Every opening is a straight cut through the flat lid, so it prints without support, and has at least
  6 mm of lid around it. A stem stands on the lid behind the face.
- Every part's box is grown by its keep-out clearance for the "Room for the real item" check.

## Limits

It designs printable parts that fit the components. It does not simulate motion, balance or motor torque.

## References

No existing model was copied. The layout follows the usual two-motor rear-drive robot car with a skid or caster at
the front. Pololu's 3 mm D shaft wheels (https://www.pololu.com/product/1088, a product page, not a model) informed
the press-fit hub idea; no file was used.

## Check count

Failed checks in a row: 0
- 2026-12-04 PASS, 0 findings
- car redesign: FAIL, 1 finding (min_wall beside a tread groove: the groove now runs further out past the tread)
- car redesign: PASS, 0 findings
