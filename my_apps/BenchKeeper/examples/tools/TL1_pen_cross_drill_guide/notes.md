# TL1 pen cross drill guide: notes

Example tool of BenchKeeper (read-only). A tube of 28 mm outside diameter and 30 mm height with a bore of 10.6 mm
for a 10 mm ballpoint pen and a 3 mm horizontal hole through it at 15 mm height. The bore is a tube block, not a
hole block, because the hole_edge rule rejects a hole that another hole cuts into. Clamp the pen in the bore, put the
drill in the 3 mm hole and drill a straight cross hole through the pen.

## Sources

- Workpiece, a 10 mm diameter pen, 134 mm long: `catalogue/EV3_pen_10mm.json`, from
  https://www.diplomat-pen.com/en/product/retractable-biros-equipment/ (checked 2026-11-29).
- Clearance 0.3 mm each side (BenchKeeper default), so the bore is 10 + 2 x 0.3 = 10.6 mm (Requirement 7.6).
- The 3 mm drill hole is the example job's requirement. It is not a measured size.
- Printer bed 180 x 180 x 180 mm and nozzle 0.4 mm: `my_apps/BenchKeeper/Assets/printers.json`, Bambu Lab A1 mini,
  https://us.store.bambulab.com/products/a1-mini
- Outside diameter 28 mm and height 30 mm: chosen so the wall stays thick (8.7 mm around the bore).

## Test piece

Print this guide first with the pen: the pen should slide in and out by hand without wobbling, and the drill
should enter the 3 mm hole without catching. If the pen is tight or loose, change the Clearance and print again.

## References

The thingfinder tool was not available in this session, so no similar printable designs were looked up. No
reference was consulted and no model was copied.

## Check count

Failed checks in a row: 0

- 2026-12-02 FAIL, 1 finding (hole_edge: the 3 mm hole cut into a bore made with a hole block). Design changed to a tube.
- 2026-12-02 PASS, 0 findings
