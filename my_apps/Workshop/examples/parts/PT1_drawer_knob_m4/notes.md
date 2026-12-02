# PT1 drawer knob (M4): notes

An example spare part for the ShapeIn3D Workshop. It is not safety-critical.

## Sources

- M4 hex nut, across flats 7.0 mm and height 3.2 mm (both maximums): `catalogue/EV5_iso4032_m4_hex_nut.json`, from
  the ISO 4032 table at https://www.fasteners.eu/standards/ISO/4032/ (read 2026-12-01).
- Grip size (30 mm head, 16 mm stem): chosen for this example, not measured.
- Printer: the Bambu Lab A1 mini (bed 180 x 180 x 180 mm, nozzle 0.4 mm) from `my_apps/Workshop/Assets/printers.json`,
  so the "Fits your printer" check runs.
- Clearances (0.4 mm on the nut pocket, 0.5 mm on the screw hole): a printing allowance; print once to check the fit.

## Design

A screw thread cannot be made from the blocks, so the knob holds an M4 nut in a pocket instead. The pocket is a box
cut, 7.4 x 8.7 x 3.6 mm: the nut's flats sit against the long walls, so the nut cannot turn when the screw is
tightened. A 4.5 mm hole runs from inside the head to the pocket. Printed head down, with no supports.

## References

thingfinder was not available in this session, so no similar printable designs were looked up. No references were
consulted and nothing is copied.
