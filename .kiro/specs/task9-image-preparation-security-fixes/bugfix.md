# Bugfix Requirements Document

## Introduction

Task 9 added synchronous, optional image preparation (`shapein3d.intelligence.prepare_image`) to the SDK under "Task 005A Intelligence Architecture Revision 3". Revision 3 is not in the repository; the requirements it imposes are restated in this document. An independent audit returned "PASS WITH REQUIRED CORRECTIONS". This spec covers those corrections. The user's decisions are final for Q1 (invalid `MAX_IMAGE_PIXELS` is rejected with `image_settings_unsafe`), Q2 (missing codecs give `image_support_unavailable`, and the fixed messages are reworded without adding error codes), Q3 (strict `PreparedImage` policy validation), L3 (the runtime version gate matches `Pillow>=13.0.0,<14.0.0` under PEP 440, rejecting pre-releases and development releases of any 13.x version and of 14.0.0) and L6 (fixed `PreparedImage` validation messages without input values). The design-review decisions are also final: Decision 1 (three more tests are replaced, 3.15), Decision 2 (the decoder and zlib-encoder capability matrix, 2.13, 2.14), Decision 3 (a probe-verified tRNS allow-list, everything else rejected, 1.24, 2.29), Decision 4 (non-canonical Pillow version strings are rejected, 2.19), Decision 5 (IEND must be empty with a valid CRC, 2.20), and the documented 16-bit colour-fidelity limitation (1.25, 2.30). The scanner decisions are final as well: the SDK's input-PNG scanner is the source of truth for the tRNS decision, with `source.info` only as a cross-check; palette tRNS before PLTE or longer than the palette is rejected; the scanner is strict up to IEND and ignores bytes after it (scanner Q1 = A); it verifies the CRCs of IHDR, PLTE and tRNS only (scanner Q2 = A); and its cost is linear in `len(data)`, with no chunk-count cap (scanner Q3 = A). Two scanner corrections are also final: an input IEND with a non-zero declared length is rejected, while its CRC is still not checked; and the PLTE rules depend on the IHDR colour type, as the PNG specification defines them: a PLTE is forbidden in colour types 0 and 4 and in invalid colour types, optional with 1–256 entries in colour types 2 and 6 (a suggested palette), and required in colour type 3 (2.29). A final correction makes the PLTE optional in colour type 6, replacing an earlier decision to forbid it there. The resulting intentional compatibility changes are recorded in 1.26, 3.9 and 3.15.

The primary blocker is H1: when an application lowers `PIL.Image.MAX_IMAGE_PIXELS`, an image in Pillow's warning band is rejected or prepared depending on the process's warning filters. Revision 3 §5.4 requires `image_too_large` regardless of the filters. The remaining findings concern tests that lock in the non-compliant behaviour (M2), missing-codec reporting (Q2), the `alpha_composited` flag (L1), the Pillow version gate (L3), `PreparedImage` validation (L6), WebP adversarial coverage (L10), exception-handler scope (L5) and documentation (M1, L7, L8, L9). L2 and L4 are already correct and are recorded as regression protection.

**Files referenced** (line numbers are approximate, read from the uncommitted working tree on branch `feat/task-005a-image-preparation`):

- `images.py` = `packages/shapein3d-sdk/src/shapein3d/intelligence/images.py`
- `errors.py` = `packages/shapein3d-sdk/src/shapein3d/intelligence/errors.py`
- `operations.py` = `packages/shapein3d-sdk/src/shapein3d/contracts/operations.py`
- `test_prepare.py` = `packages/shapein3d-sdk/tests/test_intelligence_prepare_image.py`
- `test_images.py` = `packages/shapein3d-sdk/tests/test_intelligence_images.py`
- `README` = `packages/shapein3d-sdk/README.md`
- Pillow 13.0.0 sources under `.venv/Lib/site-packages/PIL/`

**Terms used below:**

- **M**: the value of `PIL.Image.MAX_IMAGE_PIXELS` at the moment `prepare_image` is called.
- **P**: an image's pixel count as Pillow computes it in `_decompression_bomb_check` (Image.py ~3577–3597): `max(1, width) * max(1, height)` of the size read from the header.
- **Warning band**: `M < P <= 2 * M`. Pillow calls `warnings.warn(DecompressionBombWarning)`.
- **Error band**: `P > 2 * M`. Pillow raises `DecompressionBombError`.
- **Valid M**: `None`, or a value whose type is exactly the built-in `int` (so `bool` and other `int` subclasses are excluded) and which is at least 1. Every other value is an **invalid M**.
- **Filter state**: the action the process's `warnings` filters apply to `DecompressionBombWarning`: `default`, `always`, `ignore` or `error`.

**Current behaviour observed** with Pillow 13.0.0 in the project venv, using a probe script run outside the repository:

| Input | Result |
|---|---|
| 40×40 PNG (P = 1,600), M = 1,000, filter `default` or `always` | Prepared 40×40; one `DecompressionBombWarning` emitted |
| Same image, filter `ignore` | Prepared 40×40; no warning |
| Same image, filter `error` | `image_too_large` |
| Same image, M = `float("nan")` or `float("inf")` | Prepared (the size check is bypassed) |
| Same image, M = `1000.0` | Prepared; warning emitted |
| Same image, M = `True`, `0` or `-5` | `image_too_large` |
| Same image, M = `"1000"` | `image_decode_failed` |
| Fully opaque RGBA PNG; palette PNG with an unused tRNS entry | `alpha_composited = True` |
| 16-bit greyscale PNG, colour key 1000 matching pixels of value 1000 | Prepared; no pixel composited; `alpha_composited = True` |
| 2- or 4-bit greyscale PNG, or 16-bit RGB PNG, with a colour key (Pillow probe; see 1.24) | Key ignored or applied to the wrong pixels |
| `Image.core.zip_encoder` hidden, any input format (Pillow pipeline probed; the SDK code is inferred from its broad handler around `save`) | `OSError` at PNG save, reported as `image_decode_failed` |
| PNG with orientation 6/1 typed RATIONAL or SRATIONAL | Orientation 1, unrotated (Pillow's `exif_transpose` would rotate to 2×3) |
| `PIL.__version__` patched to `14.0.0.dev0` or `14.0.0` | Prepared |
| `PIL.__version__` = `13.0.0rc1` or `13.1.0rc1` (read from code, not probed) | Accepted |

The suite baseline was reported as 2,035 tests. It has not been re-run for this document and must be re-verified before the fix.

**Out of scope:** Task 10, detection, resizing, colour management, worker or subprocess isolation infrastructure, committing, pushing, merging, opening a pull request, and declaring Task 9 approved.

## Bug Analysis

### Current Behavior (Defect)

**H1: Pillow's decompression-bomb warning band**

1.1 WHEN M is a positive int, an image (JPEG, PNG or WebP) is in the warning band and within `ImageLimits`, and the filter state is `default` or `always` THEN the system emits `DecompressionBombWarning` through the process's warning machinery (printed to stderr) and returns a `PreparedImage`. `_render` (images.py ~501–509) calls `Image.open`, which runs Pillow's check at Image.py ~3693. For WebP, `WebPImagePlugin._open` checks with `error_only=True` (~77), and `Image.open` then warns.

1.2 WHEN the same image is prepared with filter state `ignore` THEN the system returns a `PreparedImage` and emits nothing.

1.3 WHEN the same image is prepared with filter state `error` THEN the system returns `image_too_large`, because the warning is raised as an exception and caught by `except bomb` (images.py ~504). The outcome for the same image depends on the process's warning filters.

1.4 WHEN M is NaN or +infinity THEN the system skips Pillow's threshold, because every comparison is false, and prepares images of any pixel count within `ImageLimits`. WHEN M is a finite float (for example `1000.0`) THEN Pillow uses it as a threshold and the warning band behaves as in 1.1–1.3. WHEN M is `True`, `False`, zero, a negative number or -infinity THEN Pillow's comparisons raise `DecompressionBombError` or warn, giving `image_too_large` or filter-dependent results. WHEN M is a string THEN Pillow's comparison raises `TypeError`, which the broad handler (images.py ~507) reports as `image_decode_failed`. No case reports `image_settings_unsafe`.

1.5 WHEN a reader consults the documentation THEN the system's documentation describes the non-compliant behaviour. The module docstring (images.py ~103–123) says the warning "is emitted as the process's filters decide". The `PILLOW_DEFAULT_MAX_IMAGE_PIXELS` docstring (images.py ~135–142) says the SDK "neither reads nor sets" `MAX_IMAGE_PIXELS`. README ~427 says the SDK "never reads or changes" it. README ~474 says the warning is reported only when filters turn it into an error.

**M2: Tests that lock in the non-compliant behaviour**

1.6 WHEN the test suite runs THEN `test_a_pillow_bomb_warning_is_left_to_the_process_filters` (test_prepare.py ~559–571) asserts that a warning-band 40×40 PNG with M = 1,000 is prepared under default filters and that the warning is emitted.

1.7 WHEN the test suite runs THEN `test_bomb_handling_in_a_fresh_process` (test_prepare.py ~572–616) asserts `default-filters ok` and `warning-ignored ok`, asserts that exactly one `DecompressionBombWarning` reaches stderr, and does not exercise the `always` filter.

1.8 WHEN the test suite runs THEN `test_global_settings_and_warning_state_are_unchanged` (test_prepare.py ~666–715) runs only with the default M, so no warning-band image is prepared while global state is compared.

1.9 WHEN the test suite runs THEN the static tests forbid any reference to `MAX_IMAGE_PIXELS` in images.py, including a read: `test_the_module_never_assigns_pillow_globals` (test_prepare.py ~738–751, assertion at ~751) and `test_the_bound_does_not_read_pillows_mutable_global` (test_images.py ~145–169). They block the read that the fix for 1.1–1.4 requires.

**Q2: Missing codecs**

1.10 WHEN the installed Pillow lacks the codec for the format selected by `media_type` THEN the system reports an unrelated code instead of `image_support_unavailable`. Without libwebp, `WebPImagePlugin._accept` (~29–40) returns a "WEBP support not installed" string, `Image.open` fails to identify the data, and the SDK reports `image_decode_failed`. Without the JPEG or zlib decoder, pixel loading fails and the SDK reports `image_decode_failed`. images.py (~384–389) checks only that Pillow imports, its version and `LOAD_TRUNCATED_IMAGES`. It does not check codec availability. The PNG output also needs Pillow's zlib encoder for every input format, and this is not checked either: a probe with `zip_encoder` hidden made JPEG, PNG and WebP preparation all fail at `save` with `OSError` ("encoder zip not available"), which the SDK reports as `image_decode_failed`. Pillow's public `features.check_codec` tests only for encoders (`f"{codec}_encoder" in dir(Image.core)`, features.py ~84–99), while decoders are resolved as `Image.core.<name>_decoder` (Image.py ~504–527); Pillow 13.0.0 has no public decoder check.

**M1: Point-in-time `LOAD_TRUNCATED_IMAGES` check**

1.11 WHEN a reader consults the documentation of the `LOAD_TRUNCATED_IMAGES` check (images.py docstring step 6 ~48–52; README ~466 and ~484) THEN the documentation does not say that the check runs once per call, or that another thread can change the process-wide setting while the image is being decoded.

**L1: `alpha_composited`**

1.12 WHEN the decoded source image has an alpha channel or transparency metadata but no pixel with alpha below 255 (for example a fully opaque RGBA PNG, or a palette PNG whose tRNS entry no pixel uses) THEN the system sets `alpha_composited = True`, because it uses `bool(source.has_transparency_data)` (images.py ~525). This contradicts the contract description in operations.py (~103–108): "Whether the original image had transparency that was composited over white." The module docstring (images.py ~93–97), README ~450 and `test_an_opaque_image_with_an_alpha_channel_is_still_composited` (test_prepare.py ~1008–1013) document and assert the current behaviour.

**L2: RATIONAL EXIF orientation (regression risk only)**

1.13 WHEN the EXIF orientation is stored with type RATIONAL or SRATIONAL and value 6/1 THEN the system already returns orientation 1 with unrotated pixels, because `_orientation` requires `type(value) is int` (images.py ~555–566). No test pins this. Pillow's `IFDRational` compares and hashes equal to 6 (TiffImagePlugin.py ~418–421), and `ImageOps.exif_transpose` rotates such an image, so a change to a looser check (for example `value in range(1, 9)` or a dict lookup) would silently rotate it.

**L3: Pillow version gate**

1.14 WHEN `PIL.__version__` is `14.0.0.dev0`, `14.0.0` or any later version THEN the system prepares images. `_import_pillow` (images.py ~422–432) checks only the lower bound `_MINIMUM_PILLOW = (13, 0, 0)` (~307), although pyproject.toml declares `Pillow>=13.0.0,<14.0.0`. `test_an_old_pillow_is_treated_as_missing` (test_prepare.py ~653–665, at ~661) asserts that `14.0.0.dev0` is accepted. In addition, found by reading the code (not by a probe run): `_version_tuple` (images.py ~434–438) uses `re.match` on the leading `\d+\.\d+\.\d+` only, so `13.0.0rc1`, `13.0.0b1`, `13.0.0a1` and `13.0.0.dev0` all parse as (13, 0, 0) and are accepted, although under PEP 440 each is a pre-release or development release below 13.0.0. For the same reason, pre-releases and development releases of later 13.x versions (for example `13.1.0rc1` and `13.1.0.dev0`) parse as their final version and are accepted.

**L6: `PreparedImage` policy validation (Q3)**

1.15 WHEN a `PreparedImage` is constructed (for example by a custom `ImagePreparer`) with bytes that have a PNG signature, a first chunk of type IHDR and length 13, IHDR dimensions equal to `rendition.size`, and a SHA-256 equal to `rendition.sha256` THEN the system accepts it, even if the PNG has a bit depth other than 8, a colour type other than 2 (for example RGBA), non-zero compression or filter methods, ancillary chunks (`tEXt`, `iCCP`, `eXIf` and so on), duplicate IHDR, no IDAT, a missing or duplicated IEND, bytes after IEND, or chunks with invalid CRCs. `_check_bytes_match_rendition` (images.py ~256–273) checks only the signature, the first chunk's type and length, the dimensions and the digest. Such bytes can therefore claim `policy = "oriented-png-rgb-white-v1"`.

1.16 WHEN the PNG dimensions differ from `rendition.size` THEN the validation error message includes input values. `_check_bytes_match_rendition` (images.py ~257–274) raises `ValueError(f"the PNG is {width}x{height} but the rendition says {size.width_px}x{size.height_px}")` at ~267–271, which embeds the PNG's dimensions (read from untrusted bytes) and the rendition's dimensions in the message. `PreparedImage` sets `hide_input_in_errors=True`, which hides the rejected input value but not values interpolated into the message text, so these dimensions appear in `str(ValidationError)`.

**L7, L8, L9: Documentation**

1.17 WHEN a reader consults README ~483 THEN the memory guidance ("A 40-megapixel image needs several hundred MiB") does not say whether the figure was measured or estimated.

1.18 WHEN a reader consults the documentation THEN nothing says that Pillow may emit other decoder `UserWarning`s (for example for TIFF/EXIF metadata, MPO or APNG) under the application's filters, or that the SDK leaves warning handling to the application.

1.19 WHEN a reader consults the documentation (README ~443 and the `image_decode_failed` row at ~473; images.py docstring step 8 ~70–71) THEN it says that corrupt or truncated data is rejected, without saying that detection is best-effort for lossy JPEG and WebP, where some damaged payloads still decode.

**L10: WebP adversarial coverage**

1.20 WHEN WebP data is crafted with VP8 scale bits set, an unknown first fourcc (for example `VP8Y`), `ALPH` or `ICCP` as the first chunk, a VP8L signature byte other than 0x2F, an incorrect RIFF size, or a VP8X canvas inconsistent with its frame THEN the current code (`_webp_canvas_size`, images.py ~444–461, and the pre-check at ~377–382) handles these cases, but no test pins them.

1.21 WHEN Pillow has opened a WebP file THEN the system checks Pillow's reported size only against `ImageLimits` (`_header_problem`, images.py ~478–488). It does not check that the size equals the canvas size the SDK parsed from the header before opening.

**L5: Broad exception handlers**

1.22 WHEN SDK-owned logic raises an unexpected exception THEN the system reports `image_decode_failed`, because that logic runs inside `except Exception` blocks that also wrap Pillow calls. Examples are `_header_problem` (call at images.py ~512–517) and, in the load block (~522–552), the size comparison, the orientation-to-transpose lookup and the compositing decision. A programming error in the SDK is therefore indistinguishable from a corrupt image.

**H1 (Q1), Q2 and L3: Fixed error messages**

1.23 WHEN `image_support_unavailable` or `image_settings_unsafe` is raised for one of the new causes introduced by 2.4, 2.13 and 2.19 THEN the fixed message in errors.py does not describe that cause. The `image_support_unavailable` message (errors.py ~54–56), "Image preparation needs Pillow 13.0.0 or later; install shapein3d-sdk[images].", covers only a missing or too-old Pillow, not a missing codec for the selected format (Q2), Pillow 14.0.0 or later, or a pre-release (L3). The `image_settings_unsafe` message (errors.py ~57–59), "Image preparation refuses to run while Pillow accepts truncated images.", covers only `LOAD_TRUNCATED_IMAGES`, not an invalid M (Q1).

**L1 (Decision 3): PNG transparency that Pillow ignores or misapplies**

1.24 WHEN a PNG carries tRNS transparency in a form that Pillow 13.0.0 does not apply pixel-correctly during `convert("RGBA")` THEN the system composites the wrong pixels or none, and still reports `alpha_composited = True` (because `has_transparency_data` is true). A probe (`kiro_trns_probe.py` in `%TEMP%`, hand-built PNGs, direct `PngImageFile` construction) showed:
- Greyscale at bit depths 2 and 4: the key is never applied. Pillow stores the raw key (for example 2) but unpacks the samples to scaled values (0, 85, 170, 255), so no pixel matches (PngImagePlugin.py ~522–534).
- Greyscale at bit depth 16 (`I;16`): a key of 1000 matched no pixel, and a key of 1280 (0x0500) made the pixels of value 0 transparent instead of the pixels of value 1280. A key of 5 matched the pixels of value 5. Every observed result, here and in the next two bullets, fits one rule: Pillow compares the key's low byte with the sample after conversion to 8 bits (clipped for 16-bit greyscale, high byte for 16-bit RGB). By that rule a key of 255 would also match every 16-bit sample above 255; this was inferred, not probed.
- RGB at bit depth 16: the key is compared after each sample is reduced to its high byte. A key of (5, 6, 7) made the pixels (1280, 1536, 1792) transparent and left the pixels (5, 6, 7) opaque; a key of (1000, 2000, 3000) matched nothing.
- Keys out of range for the bit depth (spec-invalid): an 8-bit greyscale key of 261 and an 8-bit RGB key of (261, 6, 7) matched the samples equal to their low byte (5). A 1-bit greyscale key of 2 is stored by Pillow as 255, so the white pixels became transparent.
- Duplicate tRNS chunks: Pillow applies the last one.
- A tRNS chunk after IDAT is absent from `info` until `load()` and is then applied.
- tRNS on colour types 4 and 6 (forbidden by the PNG specification) is ignored by Pillow.

1.25 WHEN a reader consults the documentation THEN nothing says that Pillow 13.0.0 clips 16-bit greyscale samples to 255 when it converts to RGB or RGBA, instead of scaling them. Probe: samples 0, 255, 256, 1000, 32768 and 65535 became 0, 255, 255, 255, 255 and 255. 16-bit RGB samples are reduced to their high byte (probe: 1000, 2000 and 3000 became 3, 7 and 11).

**Scanner: PNG structure that Pillow tolerates**

1.26 WHEN PNG data is structurally malformed in ways that Pillow 13.0.0 tolerates THEN the system prepares it. Pillow verifies chunk CRCs and chunk-type syntax before the first IDAT, but after the image data `PngImageFile.load_end` (PngImagePlugin.py ~1047–1088) stops reading at the first `struct.error` or `SyntaxError` and never checks a CRC. Pillow's chunk-type check (`is_cid`, used at ~191–194) accepts digits and underscores, not only the ASCII letters the PNG specification requires. Three probes (`kiro_png_struct_probe.py`, `kiro_png_struct_probe3.py` and `kiro_png_struct_probe4.py` in `%TEMP%`; hand-built PNGs; direct `PngImageFile` construction, `load()` and `convert("RGB")`, and the current, unfixed `prepare_image`) showed the current SDK preparing each of the following:
- a missing IEND: the data ends right after IDAT, or a partial chunk header of 1 to 11 bytes follows the last IDAT;
- an IEND with a non-zero declared length (lengths 1 and 3 within the data, with a valid or an invalid CRC, and with or without bytes after it);
- an IEND whose declared length runs past the end of the data, whether fewer than 12 or at least 12 bytes of it are present;
- a chunk type containing a digit (`tE1t`), before or after IDAT, and a chunk type containing a NUL byte after IDAT;
- IHDR not the first chunk, a duplicate IHDR, and an IHDR of length 14;
- a duplicate PLTE, a PLTE after IDAT (palette image with a second PLTE, and RGB image with its only PLTE after IDAT), and a PLTE after tRNS (palette image, and RGB image with a suggested palette);
- a palette (colour type 3) PLTE whose length is not a multiple of 3, or is 0;
- a truecolour PLTE, in colour type 2 or 6 at bit depth 8 or 16, whose length is 0, is 7 (not a multiple of 3), or holds 257 entries;
- a palette image with more PLTE entries than its bit depth can index: 3, 5 and 17 entries at bit depths 1, 2 and 4 (2^depth + 1), and 4 entries at bit depth 1;
- a PLTE in a greyscale image (colour type 0) or a greyscale-with-alpha image (colour type 4), at bit depth 8 or 16;
- palette tRNS longer than the palette, a duplicate tRNS (the last one wins, 1.24), and a tRNS after IDAT.

The same probes showed that the current SDK already gives `image_decode_failed` for: a chunk length past the end of the data before IDAT, or after IDAT with too few bytes left; a chunk length above 2³¹−1 before or after IDAT; a chunk type with a NUL byte before IDAT; a bad CRC in IHDR, PLTE, tRNS or an ancillary chunk before IDAT; no IDAT; a palette PLTE of 257 entries at bit depth 8; a palette image without PLTE (bit depths 1, 2, 4 and 8; Pillow 13.0.0 constructs, loads and converts these files, but the current SDK already rejects them); IDAT chunks that are not consecutive; and data that ends right after the signature. An IHDR with the invalid colour type 5, with or without PLTE, is also already `image_decode_failed`, because Pillow rejects the IHDR. That case shows only that Pillow rejects invalid colour types; it is not evidence for any scanner rule. It prepares, and the fix keeps preparing: bytes after an empty IEND (garbage or a valid-looking chunk), an empty IEND with a bad CRC, a bad CRC in IDAT, a bad CRC in an ancillary chunk after IDAT, consecutive split IDAT chunks, a truecolour image (colour type 2 or 6, bit depth 8 or 16) with a suggested PLTE of 1, 2, 255 or 256 entries before IDAT, palette images with exactly 2^depth PLTE entries at bit depths 1, 2, 4 and 8, and colour types 0, 2, 4 and 6 without PLTE at bit depths 8 and 16. A two-frame APNG gives `image_multi_frame`.

### Expected Behavior (Correct)

**H1: Pillow's decompression-bomb warning band**

2.1 WHEN M is a positive int, an image (JPEG, PNG or WebP) is in the warning band, and the filter state is `default` or `always` THEN the system SHALL raise `IntelligenceError` with code `image_too_large`, even if the image is within `ImageLimits`. No `DecompressionBombWarning` SHALL be emitted: none is recorded under `always`, and nothing is written to stderr.

2.2 WHEN the same image is prepared with filter state `ignore` THEN the system SHALL raise `image_too_large`.

2.3 WHEN the same image or an error-band image is prepared with filter state `error` THEN the system SHALL raise `image_too_large`, and no `DecompressionBombWarning` or `DecompressionBombError` SHALL propagate. The result for any image with P > M SHALL be the same under all four filter states.

2.4 WHEN M is an invalid M THEN the system SHALL raise `image_settings_unsafe` before Pillow opens the data, whatever the image's size. Final decision (Q1): the system SHALL accept only `None` or a value whose type is exactly the built-in `int` and which is at least 1. It SHALL reject, each with `image_settings_unsafe`: floats, including finite floats such as `1000.0`; booleans (`True`, `False`); instances of `int` subclasses; NaN; +infinity and -infinity; zero; negative values; and values of any other unsupported type (for example a string, a list or `object()`). An invalid M SHALL never let an image bypass the size check.

2.5 WHEN M is `None` THEN the system SHALL treat Pillow's threshold as disabled, as Pillow does, and SHALL still apply every `ImageLimits` check.

2.6 WHEN M is a positive int and P <= M THEN the system SHALL NOT reject the image because of M (Pillow's strict "greater than" semantics). For a WebP image, the comparison with M SHALL happen before Pillow constructs the WebP decoder, as the existing `ImageLimits` canvas pre-check does.

2.7 WHEN `prepare_image` runs THEN the system SHALL read M at call time, and SHALL NOT assign, delete or `setattr`/`delattr` `PIL.Image.MAX_IMAGE_PIXELS`, `PIL.ImageFile.LOAD_TRUNCATED_IMAGES`, `warnings.filters` or `warnings.showwarning`. It SHALL NOT use `warnings.catch_warnings()`, `simplefilter`, `filterwarnings` or `resetwarnings`. `DecompressionBombError` and `DecompressionBombWarning` SHALL remain caught around Pillow calls as a defensive backstop that maps to `image_too_large`.

2.8 WHEN a reader consults the documentation (module docstring, `PILLOW_DEFAULT_MAX_IMAGE_PIXELS` docstring, README ~427 and ~474, the fixed messages in errors.py) THEN it SHALL state that the SDK reads M but never changes it. It SHALL state that any image above a valid positive M is `image_too_large` regardless of warning filters, that `None` disables only Pillow's threshold, and that an invalid M fails with `image_settings_unsafe`. Error messages SHALL stay fixed text without input values and SHALL accurately cover every cause of their code, as specified in 2.28.

**M2: Tests**

2.9 WHEN the test suite runs THEN a fresh-subprocess test SHALL set M = 1,000 and prepare a warning-band 40×40 PNG and an error-band 50×50 PNG under each of the filter states `default`, `always`, `ignore` and `error`. It SHALL assert `image_too_large` in every case, assert that stderr contains no `DecompressionBombWarning` (and no other output from the SDK), and assert that `warnings.filters`, M (still 1,000) and `LOAD_TRUNCATED_IMAGES` are unchanged after the calls. In-process tests SHALL also cover the warning band for JPEG and WebP inputs.

2.10 WHEN the test suite runs THEN the global-state test SHALL include warning-band images (with M lowered by the test) and SHALL assert that `MAX_IMAGE_PIXELS`, `LOAD_TRUNCATED_IMAGES`, `warnings.filters`, `warnings.showwarning`, `warnings.formatwarning` and `sys.stderr` are unchanged.

2.11 WHEN the test suite runs THEN the static tests in test_prepare.py and test_images.py SHALL forbid assignment, augmented or annotated assignment, `del`, and `setattr`/`delattr` of `MAX_IMAGE_PIXELS`, `LOAD_TRUNCATED_IMAGES` and `WARN_POSSIBLE_FORMATS`, and any use of `catch_warnings`, `simplefilter`, `filterwarnings`, `resetwarnings`, `showwarning` or `filters`. They SHALL permit reading `MAX_IMAGE_PIXELS`. The test that the `ImageLimits.max_pixels` bound uses the fixed constant `PILLOW_DEFAULT_MAX_IMAGE_PIXELS`, not the runtime global, SHALL be kept.

2.12 WHEN the test suite runs THEN tests SHALL cover each invalid M category in 2.4, each giving `image_settings_unsafe` for a 40×40 PNG that would otherwise be prepared: a finite float (`1000.0`), NaN, +infinity, -infinity, `True`, `False`, an instance of an `int` subclass, `0`, a negative int, a string, and one other unsupported type (for example `object()` or a list). The raised error SHALL carry the 2.28 message. Tests SHALL also cover `None` (SDK limits still apply) and the boundary P = M (not rejected because of M).

**Q2: Missing codecs**

2.13 WHEN the installed Pillow lacks a capability required for the format selected by `media_type` THEN the system SHALL raise `image_support_unavailable`, with the fixed message of 2.28, before any Pillow decoder is constructed. The required capabilities (Decision 2) are:

| Selected input format | Required decoder | Required encoder (PNG output) |
|---|---|---|
| JPEG | `Image.core.jpeg_decoder` present (`hasattr`) | `features.check_codec("zlib")` is `True` (`zip_encoder`) |
| PNG | `Image.core.zip_decoder` present (`hasattr`) | `features.check_codec("zlib")` is `True` |
| WebP | `features.check_module("webp")` is `True` | `features.check_codec("zlib")` is `True` |

- Only the decoder of the selected input format and the zlib encoder SHALL be checked. The zlib encoder SHALL be checked for every format, because the output is always PNG.
- Decoder presence SHALL be checked by reading attributes of `PIL.Image.core`, because Pillow 13.0.0 has no public decoder check (`features.check_codec` tests only `<codec>_encoder`, features.py ~84–99). The SDK SHALL NOT assign, delete or wrap any attribute of `Image.core` or of `PIL.features`.
- Any exception raised by these checks, including a warning raised as an exception under an `error` filter, SHALL give `image_support_unavailable` (`MemoryError` excepted, per 2.27). `features.check_module("webp")` calls `warnings.warn` when importing `PIL._webp` raises an `ImportError` that is not `ModuleNotFoundError` (features.py ~40–45). Under the application's normal filters, that Pillow `UserWarning` is left to the application, as 2.7 and 2.23 require, and the call still gives `image_support_unavailable`.
- The capability matrix was verified against Pillow 13.0.0 (probe `kiro_caps_probe.py` in `%TEMP%`) and SHALL be revalidated when the supported Pillow range changes.

Tests SHALL cover, each giving `image_support_unavailable` with exactly the 2.28 message and constructing no decoder: a missing JPEG decoder (JPEG input); a missing zlib decoder (PNG input); a missing WebP module (WebP input), both as `ModuleNotFoundError` and as another `ImportError`, under normal filters and under a warning-as-error filter; and a missing zlib encoder (JPEG, PNG and WebP inputs). Missing capabilities SHALL be simulated without modifying Pillow, for example by substituting a proxy for `Image.core` inside the test and restoring it afterwards, or by patching the import of `PIL._webp`. Filter-mutating cases SHALL run in a fresh subprocess or inside `warnings.catch_warnings()`.

2.14 WHEN a decoder that the selected input format does not need is unavailable THEN the system SHALL prepare the image normally. Tests SHALL cover: JPEG input without the zlib decoder (the PNG input decoder) and without the WebP module; PNG input without the JPEG decoder and without the WebP module; and WebP input without the JPEG decoder and without the zlib decoder. A missing JPEG encoder (`features.check_codec("jpg")` false) SHALL NOT affect any format. The zlib encoder SHALL still be required (2.13).

**M1: Point-in-time `LOAD_TRUNCATED_IMAGES` check**

2.15 WHEN a reader consults the documentation of `image_settings_unsafe` THEN it SHALL state that `LOAD_TRUNCATED_IMAGES` (and M, under 2.4) is checked once per call, that another thread can change the process-wide setting while decoding is in progress, and that the SDK provides no thread isolation.

**L1: `alpha_composited`**

2.16 WHEN at least one source pixel has alpha below 255 (an alpha channel with such a value; a palette tRNS entry below 255 that at least one pixel uses; or a transparent colour key that at least one pixel matches) THEN the system SHALL set `alpha_composited = True`. A palette tRNS entry or colour key counts only in a form accepted by 2.29; every other form is rejected by 2.29 before any pixel is decoded.

2.17 WHEN no source pixel has alpha below 255, and the image's transparency metadata, if any, is in a form accepted by 2.29 THEN the system SHALL set `alpha_composited = False`. Examples: a fully opaque RGBA or LA image; a palette image with an unused tRNS entry; an image with an accepted colour key that no pixel matches; a palette image without transparency; any JPEG. The system SHALL NEVER report `alpha_composited = False` for an image whose transparency metadata Pillow ignored or misapplied; such images are rejected (2.29). The module docstring, README ~450 and the test at test_prepare.py ~1008 SHALL be updated to match.

**L2: RATIONAL EXIF orientation**

2.18 WHEN the EXIF orientation is typed RATIONAL or SRATIONAL, including the value 6/1 THEN the system SHALL record orientation 1, leave the pixels unrotated and keep the unswapped size. Tests SHALL pin 6/1 for both types.

**L3: Pillow version gate**

2.19 WHEN `PIL.__version__` is outside the declared range `Pillow>=13.0.0,<14.0.0`, interpreted with PEP 440 semantics as pip applies them by default THEN the system SHALL raise `image_support_unavailable`. Final decision (L3): the system SHALL raise `image_support_unavailable` when `PIL.__version__` is:
- below 13.0.0;
- any pre-release or development release of 13.0.0 (including `13.0.0rc1`, `13.0.0b1`, `13.0.0a1` and `13.0.0.dev0`);
- any pre-release or development release of a later 13.x version (for example `13.1.0rc1`, `13.2.0b1` and `13.1.0.dev0`), because pip excludes pre-releases from the declared specifier unless they are explicitly requested, and rejecting them keeps the runtime check fail-closed and simple;
- 14.0.0 or later;
- any pre-release or development release of 14.0.0 (including `14.0.0.dev0` and `14.0.0rc1`), which PEP 440 excludes from `<14.0.0`;
- not a string, or unparseable.

The system SHALL prepare images for `13.0.0` and later final 13.x releases (for example `13.0.1` and `13.4.1`). Post-releases (for example `13.0.0.post1`) are accepted as final releases above 13.0.0. Version parsing SHALL NOT add a dependency (no `packaging`). Tests SHALL cover at least `12.3.0`, `13.0.0rc1`, `13.0.0.dev0`, `13.0.0` (accepted), `13.4.1` (accepted), `13.1.0rc1`, `13.1.0.dev0`, `14.0.0.dev0`, `14.0.0` and an unparseable string.

Final decision (Decision 4): version strings SHALL be matched in PEP 440 canonical form only, using ASCII digits: a release segment of dot-separated decimal numbers without leading zeros whose first number is 13, an optional `.postN`, and an optional `+local` label (lowercase letters and digits separated by dots). Non-canonical spellings that PEP 440 would normalise SHALL be rejected with `image_support_unavailable`, rather than adding a dependency to normalise them. Examples: `13.0.0-1`, `13.0.0post1`, `13.0.0-post1`, `13.0.0.post`, `13.0.0-rc1`, `13.0.0c1`, `13.0.0RC1`, `v13.0.0`, `0!13.0.0`, `1!13.0.0`, `013.0.0`, `13.00.0`, non-ASCII digits, and strings with surrounding whitespace. `13`, `13.0`, `13.1.0.1`, `13.0.0.post1` and `13.0.0+build.1` SHALL be accepted. Tests SHALL also cover `13.0.0-1`, `13.0.0post1`, `v13.0.0`, `0!13.0.0` and `" 13.0.0"` (rejected) and `13.0.0.post1` and `13.0.0+build.1` (accepted).

**L6: `PreparedImage` policy validation (Q3)**

2.20 WHEN a `PreparedImage` is constructed THEN the system SHALL accept the bytes only if all of the following hold, without decompressing any IDAT data:
- the bytes start with the PNG signature;
- the first chunk is IHDR with length 13, and there is no other IHDR;
- IHDR has bit depth 8, colour type 2, compression method 0 and filter method 0 (the interlace method is not restricted);
- there are one or more IDAT chunks (multiple IDAT chunks are allowed);
- the last chunk is IEND with a declared length of 0 and a valid CRC, there is exactly one IEND, and no bytes follow it (Decision 5);
- no chunk types other than IHDR, IDAT and IEND are present;
- every chunk's declared length fits within the data, and every chunk's CRC is valid;
- the IHDR width and height equal `rendition.size`;
- the SHA-256 of the bytes equals `rendition.sha256`.

Violations SHALL raise a Pydantic `ValidationError`. Tests SHALL include a negative case for an IEND with a non-zero length and a valid CRC, and one for an IEND with an invalid CRC.

2.21 WHEN `PreparedImage` validation fails for any reason (the new chunk, CRC, bit-depth and colour-type checks of 2.20, and the existing signature, IHDR, size and SHA-256 checks) THEN the error message SHALL be fixed text that contains no input values: no dimensions, digests, chunk type names, lengths, offsets, byte values or CRCs. Tests SHALL assert, for each failure category, that the `ValidationError` text and `errors(include_input=False)` contain none of the values involved. For example, a size mismatch between 4×3 data and a 7×9 rendition SHALL NOT show `4`, `3`, `7` or `9` as dimensions, `4x3` or `7x9`.

**L7, L8, L9: Documentation**

2.22 WHEN a reader consults the README memory guidance THEN it SHALL label each figure as either measured (stating the conditions) or a conservative estimate (stating its arithmetic, such as 40,000,000 × 3 bytes ≈ 114 MiB per RGB copy and × 4 bytes ≈ 153 MiB per RGBA copy). It SHALL NOT present any figure as measured unless it was measured.

2.23 WHEN a reader consults the documentation THEN it SHALL state that Pillow may emit other decoder `UserWarning`s (for example for TIFF/EXIF metadata, MPO or APNG) under the application's warning filters, and that the SDK does not change global warning handling.

2.24 WHEN a reader consults the documentation THEN it SHALL state that corruption detection for lossy JPEG and WebP is best-effort, and that some damaged payloads decode without error.

**L10: WebP adversarial coverage**

2.25 WHEN WebP data is crafted as in 1.20 THEN tests SHALL pin these behaviours:
- VP8 dimensions are parsed with a 14-bit mask, matching Pillow's `_get_size` (WebPImagePlugin.py ~43–57).
- An unknown first fourcc (for example `VP8Y`), `ALPH` or `ICCP` as the first chunk, and a VP8L signature byte other than 0x2F each give `image_decode_failed`, and no WebP decoder (`_webp.WebPAnimDecoder`) is constructed.
- An incorrect RIFF size, or a VP8X canvas inconsistent with its frame, never produces a result that exceeds `ImageLimits`.

The current fail-closed behaviour SHALL NOT be relaxed.

2.26 WHEN Pillow has opened a WebP file and its reported size differs from the canvas size the SDK parsed from the header THEN the system SHALL raise `image_decode_failed`.

**L5: Broad exception handlers**

2.27 WHEN `prepare_image` runs THEN SDK-owned logic that calls no Pillow API (limit and size comparisons, frame and format decisions, the orientation-to-transpose lookup, the compositing decision once its inputs are read, and result assembly) SHALL run outside `except Exception` blocks. Broad `except Exception` handlers SHALL remain only around Pillow calls, so that Pillow exception text cannot leak. `MemoryError` SHALL be re-raised before any `except Exception`, and no handler SHALL catch `BaseException` or be bare. This finding is recorded as intentionally partially unresolved: an unexpected exception from inside Pillow is still reported as `image_decode_failed`.

**H1 (Q1), Q2 and L3: Fixed error messages**

2.28 WHEN `image_support_unavailable` or `image_settings_unsafe` is raised for any of its causes THEN the system SHALL use a reworded fixed message that accurately covers every cause of that code, and SHALL include no input values (no version strings, M values, codec or feature names taken from the environment, sizes or byte values) (Q2):
- The `image_support_unavailable` message SHALL cover Pillow being missing, a Pillow version outside the supported range (including pre-releases and non-canonical version strings, per 2.19), and a missing decoder for the selected format or a missing zlib encoder (2.13). It SHALL state the supported range `>=13.0.0,<14.0.0` and SHALL mention the `shapein3d-sdk[images]` extra. The message SHALL be exactly (approved text): "Image preparation needs a final release of Pillow >=13.0.0,<14.0.0 with support for the image's format and PNG output; install shapein3d-sdk[images]."
- The `image_settings_unsafe` message SHALL cover both `LOAD_TRUNCATED_IMAGES` being true and an invalid `MAX_IMAGE_PIXELS` (2.4). The message SHALL be: "Image preparation refuses to run while Pillow accepts truncated images or MAX_IMAGE_PIXELS is invalid." The accepted values of `MAX_IMAGE_PIXELS` are `None` or a positive built-in `int` (2.4, 2.5); the message SHALL NOT imply that either accepted value is unsafe. The accepted values are documented in the module docstring and README (2.8), not in the message.

No new `IntelligenceErrorCode` value SHALL be added, and the set of nine codes SHALL stay unchanged (see 3.11). Tests SHALL assert:
- that `image_support_unavailable` is raised, with exactly the message above, for each of its causes separately: Pillow missing (in a subprocess), a version outside the range, a pre-release, a non-canonical version string, each missing decoder of 2.13 and a missing zlib encoder; and that the message contains `>=13.0.0,<14.0.0` and `shapein3d-sdk[images]`;
- that `image_settings_unsafe` is raised, with exactly the message above, for each of its two causes separately: (a) `LOAD_TRUNCATED_IMAGES` is true while M is a valid value (3.1), and (b) M is invalid while `LOAD_TRUNCATED_IMAGES` is false (each invalid M category in 2.12);
- that the same 40×40 PNG is prepared, without `image_settings_unsafe`, when `LOAD_TRUNCATED_IMAGES` is false and M is `None` or a positive built-in `int` at or above the image's pixel count (2.5, 2.6, 2.12), so neither accepted value triggers the error;
- that neither message contains any input value used in the test (for example the patched version string, or the `repr`/`str` of the invalid M such as `nan`, `inf`, `1000.0` or `True`). Exact equality with the fixed text is the primary check; substring-absence checks SHALL be used only for values that do not occur in the fixed text (for example not for `14.0.0` or `13.0.0`, which the support message contains);
- that `IntelligenceErrorCode` still has exactly the nine existing values.

**L1 (Decision 3): PNG transparency allow-list**

2.29 WHEN PNG data contains a tRNS chunk THEN the system SHALL accept it only in a form that the Pillow 13.0.0 probe (`kiro_trns_probe.py` and `kiro_caps_probe.py` in `%TEMP%`) showed Pillow applies pixel-correctly, and SHALL raise `image_decode_failed`, with its existing fixed message, for every other form, before full pixel decoding (before `load()`). The accepted forms are:

| IHDR colour type | Bit depth | tRNS accepted | Additional conditions |
|---|---|---|---|
| 0 (greyscale) | 1 | yes | tRNS length exactly 2; key 0 or 1 |
| 0 (greyscale) | 2, 4 | no | Pillow never applies the key |
| 0 (greyscale) | 8 | yes | tRNS length exactly 2; key at most 255 |
| 0 (greyscale) | 16 | no | Pillow matches the key against clipped 8-bit samples (1.24) |
| 2 (RGB) | 8 | yes | tRNS length exactly 6; each key sample at most 255 |
| 2 (RGB) | 16 | no | Pillow matches the key against each sample's high byte (1.24) |
| 3 (palette) | 1, 2, 4, 8 | yes | tRNS after PLTE; length from 1 to the number of PLTE entries; int and bytes forms both accepted |
| 4, 6 (grey or RGB with alpha) | any | no | tRNS is forbidden by the PNG specification, and Pillow ignores it |

Palette tRNS before PLTE, and palette tRNS longer than the palette, are rejected (approved), although Pillow applied both in the probe, because both are invalid under the PNG specification. An accepted form SHALL then follow 2.16 and 2.17.

**Input-PNG scanner (approved: scanner Q1 = A, Q2 = A, Q3 = A).** The tRNS decision, and the structural checks below, SHALL be made by an SDK scanner over the verified input bytes. The scanner is the source of truth. `source.info` SHALL NOT be the sole source, because Pillow maps 1-bit keys to 0 or 255, keeps only the last of duplicate tRNS chunks, and adds a tRNS chunk that follows IDAT to `info` only during `load()` (1.24). Pillow remains an independent decoder-validation layer: everything it rejects today stays rejected. The scanner SHALL:
- **Boundaries and lengths.** Start at offset 8, after the PNG signature. Before reading any field or body, verify that at least 12 bytes remain for the chunk's length, type and CRC, and that the declared length is at most 2³¹−1 and fits in the remaining data. Advance by exactly 12 + length bytes per chunk. A violation, a truncated chunk, or reaching the end of the data before IEND (a missing IEND) SHALL give `image_decode_failed`.
- **Chunk types.** Require each chunk type to be four ASCII letters (A–Z, a–z), as the PNG specification requires; otherwise `image_decode_failed`.
- **IEND.** Stop at the first IEND. The boundary check above applies to IEND first, so an IEND whose declared length runs past the data is rejected. Then an IEND whose declared length is not 0 SHALL give `image_decode_failed`. This follows from the approved strict chunk-length rule; Pillow tolerates a non-empty IEND today, so the rejection is an intentional compatibility change (1.26, 3.9). The scanner SHALL NOT check the input IEND's CRC. Bytes after an empty IEND SHALL be ignored and never parsed, which preserves current behaviour. The output rule in 2.20 (an empty IEND with a valid CRC and nothing after it) applies only to `PreparedImage` data and stays separate from this input rule.
- **CRCs.** Verify the CRC of IHDR, PLTE and tRNS only. IDAT, IEND and all other chunks are skipped by offset; their CRCs are left to Pillow, which checks them before the first IDAT and not after it.
- **No decompression or body copies.** Never decompress IDAT data. Never copy the body of IDAT or of any chunk other than IHDR, PLTE and tRNS. Fields are read at offsets within the input bytes, and CRCs are computed over views of the input bytes, not copies. The only per-chunk slice allowed is the 4-byte chunk type.
- **IHDR.** Require IHDR to be the first chunk, with length 13, exactly once. The scanner reads the width, height, bit depth and colour type from it. Validation of the IHDR field values is left to Pillow.
- **IDAT.** Require at least one IDAT before IEND. IDAT continuity is left to Pillow, which already rejects IDAT chunks that are not consecutive (1.26).
- **PLTE.** At most one PLTE. When present, it SHALL come before tRNS and before the first IDAT, and its length SHALL be a non-zero multiple of 3 and at most 768 (1–256 entries). Whether a PLTE is allowed depends on the IHDR colour type:

  | IHDR colour type | PLTE |
  |---|---|
  | 0 (greyscale) | forbidden |
  | 2 (truecolour) | optional, 1–256 entries, no bit-depth rule |
  | 3 (indexed colour) | required, 1–256 entries and at most 2^depth |
  | 4 (greyscale with alpha) | forbidden |
  | 6 (truecolour with alpha) | optional, 1–256 entries, no bit-depth rule |
  | any other value | forbidden (fail-closed; Pillow already rejects these IHDRs) |

  Any violation gives `image_decode_failed`. For colour type 3, 2^depth is 2, 4, 16 or 256 at bit depths 1, 2, 4 and 8.
  - Colour types 2 and 6 follow the PNG specification: a suggested palette of 1–256 entries is optional. The probe (`kiro_png_struct_probe4.py`) showed that Pillow 13.0.0 decodes colour type 6 files with a PLTE of 1, 2, 255 or 256 entries at bit depths 8 and 16, and that the current SDK prepares them. They keep being prepared, so they are not a compatibility change. A colour type 6 PLTE of length 0, of length 7 (not a multiple of 3) or of 257 entries is rejected by the general length rule; the current SDK prepares those files, so each of them is a compatibility change (1.26, 3.9).
  - The bit-depth rule (at most 2^depth entries) applies only to colour type 3. The PNG specification allows only bit depths 8 and 16 for colour types 2 and 6, and at those depths 2^depth is at least 256, so the rule could not fire there anyway; the 256-entry cap is the binding limit. That the rule is not applied to colour types 2 and 6 is guaranteed by the scanner logic and SHALL be pinned by a unit test that calls the scanner directly for colour types 2 and 6. No Pillow probe is evidence for this point.
  - Colour type values other than 0, 2, 3, 4 and 6 are invalid. Pillow already rejects these IHDRs (probe: colour type 5, with and without PLTE, gives `SyntaxError`; this shows only that Pillow rejects them). The scanner rejects a PLTE in them; without a PLTE they are left to Pillow.
  - The scanner does not validate the IHDR bit depth itself, because IHDR field validation is left to Pillow. For colour type 3 with a bit depth outside 1, 2, 4 and 8, the 256-entry cap still applies, and Pillow rejects the IHDR (inferred, not probed).
- **tRNS.** At most one tRNS; a duplicate gives `image_decode_failed` immediately. It SHALL come before the first IDAT and after PLTE when a PLTE is present, and its length SHALL be at most 256. Its form SHALL be in the allow-list above, with the exact length and key range stated there.
- **Cross-check.** After plugin construction, and again after `load()`, the presence of `"transparency"` in `source.info` SHALL agree with the scanner's verdict (present exactly when the scanner found one accepted tRNS). For JPEG and WebP it SHALL be absent. A disagreement gives `image_decode_failed` before compositing.
- **When the verdict applies.** The scanner runs once per PNG input. Its verdict is evaluated after the existing header checks (Pillow's pixel threshold, `ImageLimits`, multi-frame, format mismatch), so images that those checks reject keep their current code, and before `load()`, so a rejected image is never fully decoded. Every scanner rejection SHALL be `image_decode_failed` with its existing fixed message (3.11).
- **Complexity and resources.** One linear pass over at most `len(data)` bytes, and `len(data)` is already bounded by `ImageLimits.max_bytes` (step 2). The iteration count uses this convention:
  - A *complete header examined* is a loop iteration that found at least 12 bytes remaining and therefore read a length field. Each one needs 12 bytes, and each one that does not end the scan advances by 12 + length ≥ 12 bytes. The number of complete headers examined is therefore at most ⌊(len(data) − 8) / 12⌋.
  - A *loop entry* is any entry into the loop. It includes the terminal check that finds fewer than 12 bytes left: either a malformed trailing partial header of 1 to 11 bytes, or exactly the end of the data with no IEND. That check reads no field and rejects. Loop entries are therefore at most ⌊(len(data) − 8) / 12⌋ + 1.
  - The extra entry occurs only on that rejection path, where loop entries = complete headers examined + 1. On every other path the two counts are equal. An accepted PNG stops at IEND and never makes the extra entry.

  Each iteration does constant work. CRC work is bounded to at most 13 + 768 + 256 = 1,037 bytes per input, because the cheap checks (position, duplicate, colour type, and the length limits of 13 for IHDR, 768 for PLTE and 256 for tRNS) run before each CRC, and duplicates are rejected. Extra memory is constant, independent of `len(data)`. There is no chunk-count cap, so valid PNGs with many IDAT chunks are never rejected for that reason. Measured with the corrected prototype (`kiro_scan_probe3.py` with `kiro_scanner_proto3.py` in `%TEMP%`, Python 3.12.10, five runs on this machine):

  | Input | Bytes | Verdict | Complete headers examined | Loop entries | ⌊(len − 8) / 12⌋ | Time (min–max) | `tracemalloc` peak extra |
  |---|---|---|---|---|---|---|---|
  | 2,184,527 empty ancillary chunks | 26,214,391 | accept | 2,184,530 | 2,184,530 | 2,184,531 | 0.772–0.814 s | 665 bytes |
  | the same, with IEND replaced by an 11-byte partial header | 26,214,390 | reject | 2,184,529 | 2,184,530 | 2,184,531 | 0.753–0.782 s | 665 bytes |
  | one IDAT of random data | 26,214,400 | accept | 3 | 3 | 2,184,532 | under 1 ms | 665 bytes |
  | 1500×1500 PNG written by Pillow | 6,760,939 | accept | 106 | 106 | 563,410 | under 1 ms | 674 bytes |

  For comparison, an earlier probe (`kiro_scan_probe.py`) measured 3.5–4.2 s for Pillow's own construction and `load()` of a many-chunk file of the first kind. The figures are from one machine and are not a performance guarantee; the cost scales linearly with `ImageLimits.max_bytes`. `kiro_png_struct_probe3.py` also checked the convention on every truncation of two small PNGs and on 5,000 seeded random inputs, with no violation, and `kiro_png_struct_probe4.py` repeated those checks on the final prototype (`kiro_scanner_proto4.py`, PLTE optional in colour type 6), also with no violation. The cost figures above were measured with `kiro_scanner_proto3.py` and were not re-measured; the final prototype differs from it only in the set of colour types where a PLTE is optional, which adds no work per chunk.

The system SHALL NEVER silently discard or misapply transparency metadata and report `alpha_composited = False`. The allow-list is verified against Pillow 13.0.0 only, and SHALL be revalidated, by re-running the probe cases as tests, whenever the supported Pillow range changes.

Tests SHALL cover, with hand-built PNGs and checks of the decoded alpha of every pixel:
- each accepted combination (grey 1 and 8, RGB 8, palette 1, 2, 4 and 8) with a matched key or used tRNS entry (`alpha_composited = True`, the transparent pixels composited to white, opaque pixels unchanged) and with an unmatched key or unused entry (`alpha_composited = False`);
- palette tRNS in int form (one fully transparent entry) and bytes form (partial alpha, for example 64);
- each rejected combination: grey 2, 4 and 16 (including the 16-bit case with key 1000 and with key 1280), RGB 16, and colour types 4 and 6 with tRNS;
- each rejected condition: an out-of-range key (grey 1 key 2, grey 8 key 261, RGB 8 key (261, 6, 7)), a wrong tRNS length, duplicate tRNS, tRNS after IDAT, palette tRNS before PLTE, and palette tRNS longer than PLTE;
- that every rejection gives `image_decode_failed` without calling `load()` (patch `PngImageFile.load` to raise `AssertionError`), except the backstop case;
- accepted forms in Adam7-interlaced images (the probe confirmed correct alpha for interlaced grey 1, grey 8, RGB 8 and palette 1, 2 and 8);
- one negative test for each structural rejection listed above and in 1.26 (each giving `image_decode_failed` with the fixed message, and without `load()`);
- IEND: an IEND of declared length 1 and of length 3, within the data, with a valid CRC, with an invalid CRC, and followed by other bytes, is rejected. An empty IEND is accepted, including one with an invalid CRC, because the IEND CRC is not checked. An IEND whose declared length runs past the data is rejected, both with fewer than 12 bytes present (the terminal check fires) and with 12 or more present (the length check fires);
- indexed colour at bit depths 1, 2, 4 and 8, with pixel indices inside the palette: a PLTE of exactly 2^depth entries (2, 4, 16 and 256) is accepted, and a PLTE of 2^depth + 1 entries (3, 5, 17 and 257) is rejected, as is a missing PLTE. At bit depth 8 the 257-entry PLTE fails the 256-entry cap, which is checked first; the bit-depth rule would also reject it;
- each colour type with and without a PLTE, using valid IHDRs only (bit depth 8 for colour types 0, 2, 3, 4 and 6, and bit depth 16 for colour types 0, 2, 4 and 6, with valid pixel data and palette indices inside the palette), accepted exactly where the PLTE table allows it: colour types 0 and 4 are rejected with a PLTE and accepted without one; colour types 2 and 6 are accepted with and without one; colour type 3 is accepted with a PLTE and rejected without one. A PLTE in the invalid colour type 5 is rejected; this case shows only the fail-closed rule, not Pillow behaviour;
- truecolour (colour types 2 and 6, bit depths 8 and 16): PLTEs of 1, 255 and 256 entries are accepted, and PLTEs of 257 entries, of length 0 and of length 7 are rejected. At these depths 2^depth is at least 256, so these cases cannot show that the bit-depth rule is absent. A separate unit test SHALL call the scanner directly for colour types 2 and 6 to pin that the bit-depth rule applies only to colour type 3;
- truncation and the iteration convention: IEND replaced by a partial header of 1, 4, 8 and 11 bytes; no bytes after the last IDAT; truncation at every byte offset of the last chunk; and, for a small valid PNG, truncation at every length from 8 to `len(data) − 1`. Each of these is rejected, and the untruncated PNG is accepted. For each, the test asserts that complete headers examined ≤ ⌊(len − 8) / 12⌋, that loop entries ≤ ⌊(len − 8) / 12⌋ + 1, and that loop entries = complete headers examined + 1 exactly when the rejection comes from the terminal "fewer than 12 bytes" check (equal otherwise);
- preservation tests that bytes after an empty IEND (garbage, and a valid-looking chunk), an empty input IEND with a bad CRC, a bad CRC in IDAT or in an ancillary chunk after IDAT, split consecutive IDAT chunks, a truecolour image (colour type 2 or 6) with a suggested PLTE of 1, 2, 255 or 256 entries at bit depth 8 or 16, and palette images with exactly 2^depth entries are still prepared as before, and that a two-frame APNG still gives `image_multi_frame`;
- a resource test that scanning a large single-IDAT input allocates only a small constant amount of extra memory (measured with `tracemalloc`; for example below 64 KiB), showing that no IDAT body is copied;
- a property test with seeded random truncation offsets and random chunk sequences, showing that the scanner never raises and never reads past the data, that it rejects every truncation that removes IEND, and that both iteration counts stay within the bounds above.

2.30 WHEN a reader consults the documentation (module docstring and README, updated during implementation) THEN it SHALL state that Pillow 13.0.0 clips 16-bit greyscale samples to 255 instead of scaling them and reduces 16-bit RGB samples to their high byte (1.25), so such images can lose tonal detail. This colour-fidelity limitation is documented, not fixed (colour management is out of scope). It SHALL also list the transparency allow-list of 2.29 and state that it was verified against Pillow 13.0.0 and must be revalidated when the supported Pillow range changes.

### Unchanged Behavior (Regression Prevention)

**Existing checks kept as they are (M1, L4 and the order of checks)**

3.1 WHEN `PIL.ImageFile.LOAD_TRUNCATED_IMAGES` is true THEN the system SHALL CONTINUE TO raise `image_settings_unsafe` before decoding, without changing the setting (M1, images.py ~387–389). The raised error SHALL carry the 2.28 message.

3.2 WHEN `media.image_size` is set and differs from the prepared rendition size THEN the system SHALL CONTINUE TO raise `image_integrity_mismatch` (L4, Revision 3 A10; images.py ~396–398).

3.3 WHEN an image is in the error band, or M is `None` or larger than `ImageLimits.max_pixels` THEN the system SHALL CONTINUE TO raise `image_too_large` for every image that exceeds `ImageLimits` (`max_bytes`, `max_side`, `max_pixels`). The SDK limits stay authoritative.

3.4 WHEN data is longer than `max_bytes` THEN the system SHALL CONTINUE TO raise `image_too_large` before hashing. Byte length and SHA-256 SHALL CONTINUE TO be verified before decoding (`image_unverified`, `image_integrity_mismatch`). `media_type` SHALL CONTINUE TO be required to be JPEG, PNG or WebP (`unsupported_image_format`) and to match the detected format (`image_format_mismatch`).

3.5 WHEN any data is prepared THEN the system SHALL CONTINUE TO ensure that only Pillow's JPEG, PNG and WebP decoders ever parse the data; no other Pillow decoder is constructed or offered the data.

3.6 WHEN data is multi-frame (APNG, animated WebP, MPO) THEN the system SHALL CONTINUE TO raise `image_multi_frame` without seeking to other frames.

3.7 WHEN a header exceeds `max_side` or `max_pixels` THEN the system SHALL CONTINUE TO raise `image_too_large` before full pixel decoding, and for WebP before Pillow opens the file. Malformed or short WebP headers SHALL CONTINUE TO give `image_decode_failed`.

**`ImageLimits` and the rendition**

3.8 WHEN `ImageLimits` is constructed THEN the system SHALL CONTINUE TO use the defaults of 25 MiB, 40,000,000 pixels and 12,000 pixels per side, to require positive plain ints, and to reject `max_pixels` above 89,478,485 using the fixed constant `PILLOW_DEFAULT_MAX_IMAGE_PIXELS`, never the runtime global.

3.9 WHEN a valid image within all limits is prepared with a valid M not exceeded by P THEN the system SHALL CONTINUE TO produce the same pixels, size, orientation and PNG bytes as before the fix. There is no resizing and no colour management. EXIF orientations 1–8 SHALL CONTINUE TO be applied pixel-correctly; malformed, missing or out-of-range orientations SHALL CONTINUE TO count as 1. Transparent pixels SHALL CONTINUE TO be composited over white (255, 255, 255). A fully opaque image SHALL produce the same pixels whether or not it is flagged as composited. Two groups of PNG inputs are excluded, and now give `image_decode_failed` as an intended compatibility change:
- PNGs with tRNS in a form rejected by 2.29;
- PNGs with the structural defects that the current SDK prepares, listed in 1.26.

Every intentional compatibility change, each confirmed by the probes as prepared today (16 categories):
- missing IEND (the data ends after the last IDAT);
- a truncated chunk header (1 to 11 bytes) after IDAT;
- an IEND whose length runs past the data;
- an IEND with a non-zero declared length;
- a chunk type that is not four ASCII letters, before or after IDAT;
- IHDR not first, a duplicate IHDR, or an IHDR length other than 13;
- a duplicate PLTE;
- a PLTE after IDAT;
- a PLTE after tRNS;
- a PLTE whose length is 0, not a multiple of 3, or above 768 bytes (more than 256 entries). For truecolour images (colour types 2 and 6, bit depths 8 and 16) all three forms are changes. For a palette image, length 0 and a length that is not a multiple of 3 are changes, while Pillow already rejects 257 entries;
- a palette (colour type 3) with more PLTE entries than its bit depth can index;
- a PLTE in a greyscale or greyscale-with-alpha image (colour types 0 and 4);
- palette tRNS before PLTE, or longer than the palette;
- a duplicate tRNS;
- a tRNS after IDAT;
- each tRNS form outside the 2.29 allow-list (grey 2, 4 and 16; RGB 16; out-of-range keys; wrong lengths; tRNS on colour types 4 and 6).

Bytes after an empty IEND SHALL CONTINUE TO be ignored. An empty input IEND with a bad CRC, and bad CRCs in IDAT or in ancillary chunks after IDAT, SHALL CONTINUE TO be tolerated, as today. A suggested PLTE of 1–256 entries in a truecolour image, with or without alpha (colour type 2 or 6), SHALL CONTINUE TO be accepted.

3.10 WHEN a rendition is produced THEN the system SHALL CONTINUE TO build a fresh RGB image with `frombytes` and to save a PNG containing only IHDR, IDAT and IEND. EXIF (including GPS), XMP, ICC and PNG text metadata SHALL CONTINUE TO be stripped, and output SHALL CONTINUE TO be deterministic for the same Pillow and zlib versions. Every `prepare_image` output SHALL pass the stricter `PreparedImage` validation in 2.20.

**Errors and the public API**

3.11 WHEN any `IntelligenceError` is raised THEN the system SHALL CONTINUE TO use a fixed message per code with no input values, and to raise with no `__cause__` and no `__context__`. The set of nine `IntelligenceErrorCode` values SHALL CONTINUE TO be unchanged. Wrong argument types SHALL CONTINUE TO raise `TypeError`.

3.12 WHEN `PreparedImage` is used THEN the system SHALL CONTINUE TO hide the bytes from `repr`, from validation error text and from serialized output, and to copy a `bytearray` into `bytes`. `ImagePreparer` SHALL CONTINUE TO be a synchronous protocol with a single `prepare(media, data, /)` method.

3.13 WHEN `shapein3d`, `shapein3d.intelligence` or `shapein3d.intelligence.images` is imported THEN the system SHALL CONTINUE TO not import PIL. Pillow SHALL CONTINUE TO be imported lazily, only inside functions of `images.py`. The public exports of `shapein3d.intelligence` SHALL CONTINUE TO be exactly `ImageLimits`, `ImagePreparer`, `IntelligenceError`, `IntelligenceErrorCode`, `PreparedImage` and `prepare_image`.

**Packaging, scope and the test suite**

3.14 WHEN the package is installed THEN Pillow SHALL CONTINUE TO be the optional `images` extra `Pillow>=13.0.0,<14.0.0`. No new dependency SHALL be added. The API SHALL CONTINUE TO be synchronous and provider-neutral, with no storage, network, application or provider logic.

3.15 WHEN the full test suite runs after the fix THEN every existing test SHALL CONTINUE TO pass (baseline reported as 2,035 tests, to be re-verified), except tests that deliberately encoded the non-compliant behaviour described in 1.6–1.9, 1.12 and 1.14 (including both the acceptance of 14.x versions and the acceptance of 13.x pre-releases and development releases such as `13.0.0rc1`, `13.0.0.dev0` and `13.1.0rc1`, if `test_an_old_pillow_is_treated_as_missing` needs changes for either). Those tests are replaced as specified in Section 2.

The following tests also encode replaced behaviour (Decision 1) and SHALL be replaced, keeping their behavioural coverage:
- `test_only_the_three_decoders_are_offered_the_data` (test_prepare.py ~341–351) asserts that `Image.open` is called with `formats=("JPEG", "PNG", "WEBP")`. Its replacement SHALL assert that `Image.open` and `Image.init` are never called, that preparing JPEG, PNG and WebP data constructs exactly one plugin of the detected format (JPEG, PNG or WebP), and that data in any other format reaches no Pillow decoder (3.5). The existing GIF, BMP, TIFF, JPEG 2000 and FlashPix tests SHALL be kept.
- `test_the_size_must_match_the_png_header` (test_images.py ~260–267) asserts that `4x3` appears in the message. Its replacement SHALL still reject a size mismatch between the PNG header and `rendition.size`, and SHALL assert the fixed message with no dimensions (2.21).
- `test_the_first_chunk_must_be_ihdr` (test_images.py ~298–307) asserts that `IHDR` appears in the message. Its replacement SHALL still reject data whose first chunk is not IHDR, and SHALL assert the fixed message with no chunk type names (2.21).

A search of the current tests found tRNS only in palette and 8-bit RGB PNGs written by Pillow (`TransparencyTests`, test_prepare.py ~947–993), which 2.29 accepts, so no existing test is expected to change because of 2.29. Existing tests build hand-made PNGs with the `png()` helpers and Pillow's encoder; implementation SHALL check each of them against the scanner rules and the compatibility changes listed in 3.9, including the non-empty IEND rule and the PLTE rules by colour type (for example any hand-made colour type 0 or 4 PNG with a PLTE, or any PLTE of more than 256 entries). Any existing test whose input is now rejected SHALL be changed to expect `image_decode_failed`, as an intended change, and listed in the implementation report. Whether any such test exists has not been checked: this was not searched beyond tRNS.
