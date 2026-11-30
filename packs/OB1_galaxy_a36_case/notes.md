# OB1 Galaxy A36 case: notes

## Sources of the answers

- Stage 1 (what it is, what it is for, where it is used): the person, in the design interview on 2026-11-30.
- Phone size 162.9 x 78.2 x 7.4 mm (height x width x depth): `catalogue/PH4_galaxy_a36.json`, read on 2026-11-30
  from Samsung's official Galaxy A36 5G page,
  https://www.samsung.com/ie/smartphones/galaxy-a/galaxy-a36-5g-awesome-lavender-256gb-sm-a366blvgeub/
- Samsung's page gives only the overall size. The person cannot measure the phone and prefers not to share photos
  (2026-11-30), so the camera, button, USB-C and speaker openings are adjustable parameters with extra room, checked
  with a small fit-test piece before the full case is printed (geometry rules, step 5). All microphone holes stay
  uncovered, as the person asked.
- Starting positions of the openings: the person agreed on 2026-11-30 that they come from Samsung's official product
  images and user manual, scaled to the official size. The fit-test piece confirms or corrects them. The images and
  the manual are listed here, with their links, once they are read.
- Load: the phone weighs 195 g, from the same Samsung page.
- Stage 3 (use): the person, on 2026-11-30, accepted the defaults. The case has a lip over the screen edge and is
  printed in flexible TPU. Its edge stands 1 mm above the screen. The back's thickness around the camera is
  adjustable and is checked with the fit-test piece. Nothing extra is added.
- Stage 4 (printer): the person, on 2026-11-30, accepted the defaults: a 220 x 220 x 250 mm bed, a 0.4 mm nozzle
  and TPU Shore 95A. With a 0.4 mm nozzle the check's thinnest allowed wall is 0.8 mm.
- Stage 5 (preferences): the person, on 2026-11-30, accepted the defaults. The case is one piece, and a test frame
  (the full case with most of the back left out) is printed first. The side walls are 1.6 mm. The back has one
  thickness all over, the camera bump's height plus a small margin, because a ring raised only around the camera
  cannot print back-down. The back is plain, with separate openings for the USB-C port, the speaker and each
  microphone, and lightly rounded corners as seen from the back.
- Stage 6 (read-back): the person confirmed all nine points on 2026-11-30.
- Checkpoint 1: the person agreed to the proposed pieces on 2026-11-30 and asked to leave the SIM tray covered.
- Checkpoint 2: the person approved `preview.html` of the case and of the test frame on 2026-11-30.

## Checkpoint 1: what is approximated

The outcome is an approximation agreed at checkpoint 1:

- The lip is a row of 72 teeth instead of one rim. Printed back-down, a lip's underside hangs in the air, and the
  overhang check allows no such patch over 4 mm2; each tooth's underside is 2.5 x 1.3 = 3.25 mm2.
- The button, USB-C and speaker openings run up through the edge, with no lip above them, because a window with wall
  above it would also hang in the air. The round holes keep wall above them: holes up to 10 mm across bridge.
- The pocket's inner corners are square, because Samsung does not publish the phone's corner radius.
- The edges along the front and back faces are square: no block rounds them.
- The SIM tray on the bottom edge stays covered, as the person asked.

## Design

Frame: x along the phone's length (+x is the top), y across (-y is the button side), z up (z = 0 is the bed and the
case's back). Sizes in mm.

- Phone pocket: 163.5 x 78.8 x 7.5 from z = 2.7, so 0.3 of room on each side and 0.1 above the screen.
- Body: 166.7 x 82.0 x 11.1, from two boxes and four upright cylinders 6.0 across (a 3.0 corner radius). Side walls
  1.6, back 2.7 (the camera bump's estimated 2.35 plus 0.35), edge 1.0 above the screen.
- Lip: what is left of the strip above the pocket (z 10.2 to 11.1, 1.3 in from the walls) after the gap cutouts.
  Teeth are 2.5 long and spread evenly along each stretch of edge, with a gap at each end; the gaps next to an
  opening reach 0.5 into it. There are no teeth over the middle 20 mm of the top edge (the earpiece) or over the
  button, USB-C and speaker openings.
- Openings:

| Opening | Block | Centre | Size |
|---|---|---|---|
| Camera | slot, through the back | x 52.255, y -24.0 | 48.3 x 20.0 |
| Flash | hole, through the back | x 59.26, y -9.05 | 6.0 |
| Buttons | cutout from z 2.7 up through the edge | x 33.3 | 53.7 long (x 6.45 to 60.15) |
| USB-C | cutout from z 2.7 up through the edge | y -0.7 | 13.0 wide |
| Bottom speaker | cutout from z 2.7 up through the edge | y -21.7 | 12.0 wide |
| Bottom microphone | hole along x | y 10.6, z 6.4 | 5.0 |
| Air vent | hole along x | y -11.0, z 6.4 | 5.0 |
| Top microphone | hole along x | y -19.4, z 6.4 | 5.0 |
| Top speaker | hole along x | y -11.2, z 6.4 | 5.0 |

- Check-only components: the phone (the catalogue box), the raised key strip (50.7 x 0.96 x 6.4) and the camera
  island (a 28.25 x 18.0 x 2.35 box with an 18.0 cylinder at each end), from the photo measurements above.
- Size check: the case is 3.8 longer and wider than the phone. The references' sizes could not be read, so there is
  no comparison with them.

### Adjusting after the test frame

- An opening that is off: move its centre, and for an edge cut-out the tooth gaps next to it.
- The phone rocks on the camera bump: raise the back from 2.7 (try up to 3.4). Everything above the back moves up
  by the same amount.
- Too tight or too loose: change the room around the phone from 0.3 (try 0.1 to 0.5). The pocket, the body and the
  lip cuts change with it.

## Sources of the estimated positions

Read on 2026-11-30. These are Samsung's copyrighted materials, read only to measure them; nothing from them is copied
into the repository (the downloaded copies stay in the git-ignored `.venv/_logs/`). Every value is scaled to the
official height of 162.9 mm. As a check, the photos give 78.28 mm from frame edge to frame edge, against the official
78.2 mm.

- Official gallery photos on Samsung's Galaxy A36 5G page (front `545285973`, back `545285976`, side without keys
  `545285979`, side with keys `545285980`), for example
  https://images.samsung.com/is/image/samsung/p6pim/ie/sm-a366blvgeub/gallery/ie-galaxy-a36-5g-sm-a366-sm-a366blvgeub-545285976
  - Raised key strip on the button side: 22.8 to 73.5 mm from the top, standing out 0.83 to 0.96 mm. Volume key about
    27.5 to 48.5 mm, side key about 58.5 to 69.5 mm from the top.
  - Camera island: 6.1 to 52.3 mm from the top and 6.1 to 24.1 mm from the button-side edge (46.3 x 18.0 mm, rounded
    ends). It stands 2.21 to 2.35 mm proud of the back. The side photos show the body 7.73 mm thick against the
    official 7.4 mm, so this height may be up to 4.5% high.
  - Flash: 20.3 to 24.1 mm from the top and 28.3 to 31.8 mm from the button-side edge.
- Official user manual, "Device layout and functions", pages 5 and 6 (SM-A366_A566_UG_EU_15_Eng_Rev.1.2_250602.pdf,
  linked from https://www.samsung.com/ie/support/model/SM-A366BLVGEUB/). The drawing is to scale overall, and its
  pointer dots give positions across the width, measured from the centre line as seen from the front, with + toward
  the button side:
  - bottom edge: SIM card tray -21.2 mm, microphone -10.6 mm, USB-C +0.7 mm, air vent hole +11.0 mm, speaker +21.7 mm;
  - top edge: speaker +11.2 mm, microphone +19.4 mm; the earpiece is on the front, at the top centre (+0.2 mm).
  The manual warns that covering the air vent hole can cause unwanted noise, so it gets an opening too.
- Official repair guide (SM-A366_RepairGuide_EU_Eng_Rev.1.1_250612.pdf, same support page), page 60: its photos
  confirm the SIM card tray on the bottom edge.

The pointer dots mark positions only roughly, so the top and bottom openings get the most extra room and are the
first thing to check on the test frame.

## References

Found by web search on 2026-11-30. The thingfinder server is disabled in `.kiro/settings/mcp.json`. The model pages
block automated reading (HTTP 403 from both fetch tools), so the notes below come from search snippets and the
licences are not yet recorded. Nothing from these designs is copied.

| Design | Link | Licence | What it shows |
|---|---|---|---|
| Galaxy A36 Flexy case, by Varhorn | https://www.printables.com/model/1761426-galaxy-a36-flexy-case | not read | Flexible TPU case with button and camera details; the camera part can be printed separately. |
| Samsung Galaxy A36 Hard Case, by Startedtech | https://www.printables.com/model/1465170-samsung-galaxy-a36-hard-case | not read | Rigid PLA+ case with a lip over the screen and a raised back so the phone lies flat despite the camera bump. The author's tips for printing the overhangs: set the wall order to inner then outer, and use a 5 mm brim. |
| Samsung A56 / A36 rigid PETG / PLA case, by dan_diaconescu | https://www.printables.com/model/1474414-samsung-a56-a36-rigid-petg-pla-case | not read | High walls, made to break before the phone does. The author found PLA too stiff and hard to remove; PETG, PCTG, CoPA and PA12 worked best. |
| Samsung Galaxy A36 phone case, PLA/PETG friendly with TPU option | https://makerworld.com/en/models/2951864-samsung-galaxy-a36-phone-case-pla-petg-friendly-wi | not read | The author warns that regional and 4G/5G variants of a phone can differ in size and are easy to mix up. |

None of the readable snippets gives a case's overall size or wall thickness, so the size sanity check against
references cannot be made yet.

## Check count

Failed checks in a row: 0

- 2026-11-30 PASS, 0 findings
