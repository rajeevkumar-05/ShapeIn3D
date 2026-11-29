# Component catalogue

Checked sizes of real components that a design holds or fits: phones, boards and everyday items. A design names
the file its size came from in the component's `source`, for example `"source": "catalogue/PH1_galaxy_a51.json"`.
The catalogue is the first place to look for a size (see `.kiro/steering/geometry-rules.md`).

## Every value has a source

Every number in a file comes from the page in its `source` field: the manufacturer's official spec page, or the
official page of the standard for a standard item. When the standard's own page does not publish the values (ISO
sells ISO/IEC 7810, for example), the source may be a page that quotes them and names the standard as their source;
the label then says so. `source` is always the page that was actually read. Numbers are copied in millimetres as the
page gives them, with no rounding and no unit conversion, and `checked` is the date the page was read.

A value that no official page states is never estimated. The item stays out of the catalogue, and its size comes
from the next step of the geometry rules: a measurement, a photo next to a reference, or a parameter with a fit test.

The sizes are the maker's nominal outside sizes, without tolerance or clearance. A design adds its own clearance.

## File names

`<KIND><n>_<name>.json`, for example `PH1_galaxy_a51.json`.

| Kind | Holds |
|---|---|
| `PH` | phones |
| `BD` | boards |
| `EV` | everyday items |

`<n>` is the next free number for that kind, starting at 1. `<name>` uses lowercase letters, digits and `_`.

## Format

One JSON object per file, with exactly these fields:

| Field | Meaning |
|---|---|
| `id` | The file name without `.json`. |
| `kind` | The kind code at the start of the file name. |
| `label` | What the item is, including the model whose size was read. |
| `shape` | `"box"` or `"cylinder"`. |
| `size` | Box only: `[l, w, h]` in mm. |
| `diameter`, `height` | Cylinder only: in mm. |
| `source` | The https URL of the page the values were read from. |
| `checked` | The date the page was read, as `YYYY-MM-DD`. |

A box is measured lying flat: `l` is the longest side, `w` the other side and `h` the thickness, so
`l >= w >= h`. For a phone, that is the maker's height, width and depth. A cylinder stands on its end: `height` is
its length along the axis, for example a battery's height or a pen's length.

These fields match a component in a design file (see `shapein3d.parts`): a box component takes `size`, and a
cylinder component takes `diameter` and `height`.

Example, `PH1_galaxy_a51.json`:

```json
{
  "id": "PH1_galaxy_a51",
  "kind": "PH",
  "label": "Samsung Galaxy A51",
  "shape": "box",
  "size": [158.5, 73.6, 7.9],
  "source": "https://www.samsungmobilepress.com/press-releases/samsung-announces-new-galaxy-a71-and-galaxy-a51",
  "checked": "2026-11-29"
}
```

## Adding an item

1. Read the official spec page with the Fetch MCP server, or with another fetch tool if the site blocks it.
2. Copy every value exactly. If the page lacks one, leave the item out.
3. Name the file with the next free number of its kind and fill in every field.
4. From the repository root, run `python -m pytest -q tests/test_catalogue.py` (on Windows,
   `.venv\Scripts\python.exe -m pytest -q tests/test_catalogue.py`).

`tests/test_catalogue.py` checks offline that every file is strict JSON with exactly these fields, a positive size
in mm, an https source URL and a real date. It does not open the URLs.
