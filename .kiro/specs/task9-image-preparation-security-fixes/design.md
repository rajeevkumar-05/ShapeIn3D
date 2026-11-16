# Task 9 Image Preparation Security Fixes Bugfix Design

## Overview

`shapein3d.intelligence.prepare_image` opens images with `PIL.Image.open`, so Pillow's decompression-bomb check runs inside the SDK and its warning band (`M < P <= 2 * M`) gives a result that depends on the process's warning filters (bugfix.md 1.1–1.3). Invalid values of `PIL.Image.MAX_IMAGE_PIXELS` silently bypass or distort that check (1.4). The audit also found a loose Pillow version gate (1.14), no capability check (1.10), an `alpha_composited` flag based on metadata rather than pixels (1.12), a weak `PreparedImage` PNG check with value-bearing messages (1.15, 1.16), broad exception handlers around SDK logic (1.22), stale fixed messages (1.23), and missing tests and documentation (1.5–1.9, 1.11, 1.13, 1.17–1.21). The design review added PNG transparency that Pillow 13.0.0 ignores or misapplies (1.24) and the undocumented 16-bit colour-fidelity limitation (1.25).

The fix follows the approved corrective plan and the five design-review decisions:

- **H1**: stop calling `Image.open`. Select the decoder from the magic bytes the SDK has already checked and construct Pillow's JPEG, PNG or WebP plugin directly. None of those constructors emits `DecompressionBombWarning`. The SDK reads M once per call, without writing it, and returns `image_too_large` whenever P > M, with P computed exactly as Pillow does. For WebP the comparison runs against the SDK-parsed canvas before the WebP decoder is constructed.
- **Q1**: M must be `None` or a plain `int` of at least 1; anything else is `image_settings_unsafe` before any decoder is constructed.
- **Q2 / Decision 2**: before decoding, check the selected input format's decoder and Pillow's zlib encoder (needed for the PNG output) with the capability matrix of 2.13 (`image_support_unavailable`).
- **L3 / Decision 4**: a small, dependency-free parser that accepts only canonical final (and post) releases of 13.x and rejects every non-canonical spelling.
- **L1**: derive `alpha_composited` from the minimum alpha of the RGBA image that is actually composited.
- **L1 / Decision 3**: accept PNG tRNS transparency only in the forms that a Pillow 13.0.0 probe showed are applied pixel-correctly (2.29). Every other form is `image_decode_failed` before `load()`. The decision comes from a strict, linear, offset-based SDK scanner over the input PNG, up to IEND. The scanner also rejects the structural defects that Pillow tolerates today (1.26), including an input IEND with a non-zero declared length and a PLTE that the colour type forbids (PLTE forbidden in colour types 0 and 4 and in invalid colour types, optional with 1–256 entries in colour types 2 and 6, required in colour type 3, as the PNG specification defines). It never decompresses, never copies IDAT, verifies only the CRCs of IHDR, PLTE and tRNS (not IEND), and ignores bytes after an empty IEND.
- **L6/Q3 / Decision 5**: replace the PNG header check in `PreparedImage` with a strict chunk walker that never decompresses, requires an empty IEND with a valid CRC, and uses fixed messages.
- **L5**: keep `except Exception` only around Pillow calls.
- **Messages and docs**: fix the text of the two environment messages, and update the module docstring, the constant docstring and the README, including the 16-bit fidelity limitation and the allow-list revalidation note (2.30).

No new error code, no new dependency, and no change to the public API or exports.

## Glossary

- **Bug_Condition (C)**: the predicate `isBugCondition(X)` below. It is true for every input on which the unfixed `prepare_image`, or `PreparedImage` validation, behaves against bugfix.md Section 2.
- **Property (P)**: the behaviour required for inputs where C holds (bugfix.md 2.1–2.30). It is stated in Property 1.
- **Preservation**: for inputs where C does not hold, the fixed code gives the same result as the unfixed code (bugfix.md 3.1–3.15). It is stated in Property 2.
- **F / F'**: the unfixed and fixed versions of `prepare_image` and of `PreparedImage` validation.
- **M**: the value of `PIL.Image.MAX_IMAGE_PIXELS` read by `prepare_image` at the start of the call (bugfix.md "Terms").
- **P**: `max(1, width) * max(1, height)` of a header size, as Pillow computes it in `_decompression_bomb_check` (Image.py ~3577–3597).
- **Warning band / error band**: `M < P <= 2 * M` / `P > 2 * M`.
- **Valid M**: `M is None`, or `type(M) is int and M >= 1`.
- **Filter state**: the `warnings` action that applies to `DecompressionBombWarning`: `default`, `always`, `ignore` or `error`.
- **Selected format**: the Pillow format implied by `media.media_type` (`_FORMAT_BY_MEDIA_TYPE`).
- **Detected format**: the format implied by the data's magic bytes: `FF D8 FF` is JPEG, `89 50 4E 47 0D 0A 1A 0A` is PNG, and `RIFF....WEBP` is WebP.
- **Capability matrix**: the table in bugfix.md 2.13. A capability is one of `jpeg_decoder`, `zip_decoder` (attributes of `PIL.Image.core`), `zip_encoder` (tested by `features.check_codec("zlib")`) and `webp` (tested by `features.check_module("webp")`).
- **SDK canvas**: the WebP canvas size returned by `_webp_canvas_size(data)` (images.py ~444–461).
- **Input scanner**: `_png_structure_scan(data)` (Fix Implementation item 9b). It is the SDK's strict, offset-based pass over the input PNG's chunks, up to and including the first IEND. It returns a `_PngScan` or `None`, where `None` means structurally invalid (bugfix.md 2.29 "Input-PNG scanner"). The `_PngScan` holds IHDR's width, height, bit depth and colour type, the PLTE entry count (or none), and the offset and length of the single tRNS body (or none). It never decompresses and never copies IDAT or other bodies.
- **Structurally valid PNG**: input bytes for which `_png_structure_scan` returns a `_PngScan`.
- **Accepted tRNS form**: a tRNS chunk that satisfies the allow-list of bugfix.md 2.29 (`_trns_accepted`).
- **Plugin construction**: calling `JpegImagePlugin.jpeg_factory(fp)`, `PngImagePlugin.PngImageFile(fp)` or `WebPImagePlugin.WebPImageFile(fp)` with an `io.BytesIO`. Each runs `ImageFile.__init__`, which calls the plugin's `_open` (ImageFile.py ~121–179).
- **Pillow call**: any call into Pillow or any attribute read from a Pillow object. **SDK logic**: everything else.
- **Policy PNG**: bytes that satisfy every rule of bugfix.md 2.20.
- Files: `images.py`, `errors.py`, `test_prepare.py`, `test_images.py` and `README` as defined in bugfix.md. Pillow sources are under `.venv/Lib/site-packages/PIL/`.

## Bug Details

### Bug Condition

The defects fall into two groups. **Runtime defects** have inputs on which F gives a wrong result: H1, Q1, Q2, L3, L1, the tRNS forms of 1.24, L6, the WebP size cross-check (2.26), L5 and the stale messages. **Static defects** are tests and documentation that are wrong or missing: M1, M2, L2, L7, L8, L9, L10 and 1.25. Static defects have no runtime input. They are handled in Fix Implementation and Testing Strategy, and are not part of `isBugCondition`.

A runtime input `X` has these fields:

- `X.media`, `X.data` and `X.limits`: the arguments of `prepare_image`.
- `X.env`: the environment, with fields `M`, `filter`, `truncated` (`LOAD_TRUNCATED_IMAGES`), `version` (`PIL.__version__`) and `caps` (the set of available capabilities among `jpeg_decoder`, `zip_decoder`, `zip_encoder` and `webp`).
- `X.png` and `X.rendition`: the arguments of a direct `PreparedImage(data=..., rendition=...)` construction. These fields are used only by `C_L6`.

**Formal Specification:**

```
FUNCTION isBugCondition(X)
  INPUT: X, a prepare_image call (media, data, limits, env) or a PreparedImage construction (png, rendition)
  OUTPUT: boolean

  IF X is a PreparedImage construction THEN
    RETURN C_L6(X)
  END IF
  RETURN C_H1(X) OR C_Q1(X) OR C_Q2(X) OR C_L3(X) OR C_L1(X) OR C_TRNS(X) OR C_STRUCT(X)
         OR C_WEBP_SIZE(X) OR C_L5(X) OR C_MSG(X)
END FUNCTION

// earlyChecksPass: the checks that need no Pillow all pass (types, max_bytes, verification
// metadata, integrity, media type). reachesDecoder additionally requires Pillow importable and
// LOAD_TRUNCATED_IMAGES false. The WebP canvas check against ImageLimits is image-specific: it
// runs AFTER the global safety checks (Pillow, capabilities, LOAD_TRUNCATED_IMAGES, valid M),
// and is part of neither earlyChecksPass nor reachesDecoder.
FUNCTION reachesDecoder(X)
  RETURN earlyChecksPass(X) AND pillowImportable(X.env) AND NOT X.env.truncated
END FUNCTION

FUNCTION requiredCaps(fmt)  // bugfix.md 2.13
  IF fmt = JPEG THEN RETURN {jpeg_decoder, zip_encoder}
  IF fmt = PNG  THEN RETURN {zip_decoder, zip_encoder}
  IF fmt = WEBP THEN RETURN {webp, zip_encoder}
END FUNCTION

FUNCTION C_H1(X)            // 1.1-1.3: Pillow's warning band decides the outcome
  RETURN reachesDecoder(X) AND validPositiveInt(X.env.M)
         AND versionSupported(X.env.version)
         AND requiredCaps(selectedFormat(X.media)) SUBSET OF X.env.caps
         AND headerSize(X.data) is readable AND P(headerSize(X.data)) > X.env.M
         AND P(headerSize(X.data)) <= 2 * X.env.M
         AND (withinLimits(X.data, X.limits) OR X.env.filter IN {default, always})
         // within limits: F prepares under default/always/ignore and gives image_too_large only
         // under error. Above limits: F gives image_too_large but emits the warning
         // under default/always.
END FUNCTION

FUNCTION C_Q1(X)            // 1.4: invalid M is not reported as image_settings_unsafe
  RETURN reachesDecoder(X) AND versionSupported(X.env.version)
         AND NOT (X.env.M is None OR (type(X.env.M) is int AND X.env.M >= 1))
         // Holds whatever the image is, including a WebP whose canvas exceeds ImageLimits or whose
         // header cannot be read: the WebP canvas check runs after the M check (step 10).
END FUNCTION

FUNCTION C_Q2(X)            // 1.10: a required capability is missing
  RETURN earlyChecksPass(X) AND pillowImportable(X.env) AND versionSupported(X.env.version)
         AND NOT (requiredCaps(selectedFormat(X.media)) SUBSET OF X.env.caps)
END FUNCTION

FUNCTION C_L3(X)            // 1.14: a version outside the canonical >=13.0.0,<14.0.0 policy is accepted
  RETURN earlyChecksPass(X) AND pillowImportable(X.env)
         AND NOT versionSupported(X.env.version)
         AND legacyVersionTuple(X.env.version) >= (13, 0, 0)   // F's _version_tuple accepts it
END FUNCTION

FUNCTION C_L1(X)            // 1.12: transparency metadata without any alpha below 255
  RETURN F(X) returns a PreparedImage
         AND decodedSource(X).has_transparency_data
         AND (detectedFormat(X.data) != PNG
              OR (structureScan(X.data) != None AND trnsAccepted(structureScan(X.data))))
         AND min(alphaBand(convert(orientedSource(X), "RGBA"))) = 255
END FUNCTION

FUNCTION C_TRNS(X)          // 1.24: tRNS in a form Pillow ignores or misapplies, or spec-invalid
  RETURN reachesDecoder(X) AND detectedFormat(X.data) = PNG
         AND structureScan(X.data) != None
         AND structureScan(X.data).trns is present
         AND NOT trnsAccepted(structureScan(X.data))       // bugfix.md 2.29 allow-list
         AND headerChecksPass(X)                           // bomb, ImageLimits, frames, format
END FUNCTION

FUNCTION C_STRUCT(X)        // 1.26: a structural defect that F prepares today
  RETURN reachesDecoder(X) AND detectedFormat(X.data) = PNG
         AND structureScan(X.data) = None                  // bugfix.md 2.29 scanner rules
         AND F(X) returns a PreparedImage
END FUNCTION
// Structural defects for which F already gives image_decode_failed (for example a bad IHDR CRC,
// or no IDAT) are not in C_STRUCT; F' keeps that code (Property 2).

FUNCTION C_WEBP_SIZE(X)     // 1.21: Pillow's WebP size differs from the SDK canvas
  RETURN reachesDecoder(X) AND detectedFormat(X.data) = WEBP
         AND validM(X.env.M)                                  // an invalid M is image_settings_unsafe first
         AND sdkCanvas(X.data) is readable AND within X.limits  // the step 10 canvas check passed
         AND pillowReportedSize(X.data) != sdkCanvas(X.data)
END FUNCTION

FUNCTION C_L5(X)            // 1.22: an exception from SDK logic is reported as image_decode_failed
  RETURN F(X) raises image_decode_failed
         AND the exception that F caught was raised by SDK logic, not by a Pillow call
END FUNCTION

FUNCTION C_MSG(X)           // 1.23: the fixed message does not describe the cause
  RETURN F(X) raises image_support_unavailable OR image_settings_unsafe
END FUNCTION

FUNCTION C_L6(X)            // 1.15, 1.16: non-policy PNG accepted, or values in the message
  RETURN (NOT isPolicyPng(X.png, X.rendition) AND F_validation(X) accepts)
         OR (F_validation(X) rejects AND message(F_validation(X)) contains an input value)
END FUNCTION
```

`C_L5` cannot be reached with real inputs on the current code: the SDK logic has no known bug. It is reached by fault injection, for example by patching `_header_problem` to raise `RuntimeError`. `C_MSG` holds for every input that raises either code, because both messages change (2.28). `C_L3` and `C_Q1` are reached by patching `PIL.__version__` or `Image.MAX_IMAGE_PIXELS`. `C_Q2` is reached by substituting a proxy for `PIL.Image.core` that hides chosen attributes, or by making the import of `PIL._webp` fail (technique verified by probe; see Verification Record). `C_TRNS` and `C_STRUCT` are reached with hand-built PNGs (`kiro_png_struct_probe.py` lists every `C_STRUCT` input that F prepares today). `C_WEBP_SIZE` could not be produced with real data: Pillow 13.0.0 refuses WebP files whose VP8X canvas differs from the frame size (probe result below). It is reached by patching `_webp_canvas_size`.

### Examples

These were observed on F, or on the Pillow 13.0.0 calls F makes, in the project venv (bugfix.md "Current behaviour observed", plus the probes listed under "Verification Record"):

- 40×40 PNG (P = 1,600), M = 1,000, filter `default`. Expected: `image_too_large` and no warning. Actual: prepared 40×40, and one `DecompressionBombWarning` printed to stderr.
- The same image under filter `ignore`. Expected: `image_too_large`. Actual: prepared.
- The same image under filter `error`. Expected and actual: `image_too_large`. This input satisfies C only through `C_MSG`; it is the reference outcome for the other three filter states.
- The same image with M = `float("nan")`. Expected: `image_settings_unsafe`. Actual: prepared (Pillow's comparisons are false).
- M = `"1000"`. Expected: `image_settings_unsafe`. Actual: `image_decode_failed` (Pillow raises `TypeError`).
- `PIL.__version__` = `14.0.0.dev0` or `13.0.0rc1`. Expected: `image_support_unavailable`. Actual: prepared.
- `Image.core.zip_encoder` hidden, JPEG input. Expected: `image_support_unavailable`. Actual (Pillow pipeline probe): `OSError: encoder zip not available` at PNG save, which F reports as `image_decode_failed`.
- A fully opaque RGBA PNG, or a palette PNG whose tRNS entry no pixel uses. Expected: `alpha_composited = False`. Actual: `True`.
- A 16-bit greyscale PNG with colour key 1000 on pixels of value 1000. Expected: `image_decode_failed` (2.29). Actual: prepared, no pixel composited, `alpha_composited = True`.
- A 4-bit greyscale PNG with colour key 5 on pixels of value 5. Expected: `image_decode_failed`. Actual (probe): Pillow converts with every alpha at 255, so the key is ignored.
- `PreparedImage` built from an RGBA PNG whose IHDR size and SHA-256 match the rendition. Expected: `ValidationError`. Actual: accepted.
- `PreparedImage` built from 4×3 data with a 7×9 rendition. Expected: a fixed message. Actual (probe): `Value error, the PNG is 4x3 but the rendition says 7x9`.
- An 8-bit greyscale PNG whose IEND has a declared length of 3 (valid boundaries). Expected: `image_decode_failed`. Actual (probe): prepared.
- A 16-bit greyscale PNG (colour type 0) with a 2-entry PLTE. Expected: `image_decode_failed` (a PLTE is forbidden in colour type 0, 2.29). Actual (probe): prepared.
- An RGBA PNG (colour type 6, bit depth 8 or 16) with a PLTE of 257 entries. Expected: `image_decode_failed` (256-entry cap, 2.29). Actual (probe): prepared.
- Edge case: a 40×40 PNG with M = 1,600 (P = M). Expected and actual: prepared; this is not the bug condition (2.6).
- Edge case: an 8-bit greyscale PNG with colour key 5 on some pixels of value 5. Expected and actual: those pixels composited, `alpha_composited = True`; not the bug condition.
- Edge case: an RGBA PNG (colour type 6, bit depth 8 or 16) with a suggested PLTE of 1, 2, 255 or 256 entries. Expected and actual (probe): prepared; not the bug condition (the PNG specification allows this PLTE, 2.29).

## Expected Behavior

### Preservation Requirements

**Unchanged Behaviors:**
- Codes of the checks that run before the decoder, and the order of the non-Pillow checks: first `TypeError` for wrong arguments; `image_too_large` for `max_bytes`, checked before hashing; `image_unverified`; `image_integrity_mismatch`; `unsupported_image_format`. Then the Pillow checks: `image_support_unavailable` (Pillow, version, capabilities), `image_settings_unsafe` for a true `LOAD_TRUNCATED_IMAGES`, and `image_settings_unsafe` for an invalid M. Only then the WebP canvas check against `ImageLimits` (3.1, 3.4, 3.7). The position of the WebP canvas check is an intended change from F: F ran it before importing Pillow. See Open Risks, "Behavioural differences".
- `image_integrity_mismatch` when `media.image_size` differs from the result (3.2).
- `ImageLimits` defaults, validation and the fixed bound `PILLOW_DEFAULT_MAX_IMAGE_PIXELS` (3.3, 3.8).
- Only the JPEG (including its MPO adoption), PNG and WebP decoders ever parse the data (3.5).
- `image_multi_frame` for APNG, animated WebP and MPO, without seeking (3.6). An APNG with an unaccepted tRNS form still gives `image_multi_frame`, because the tRNS decision runs after the header checks.
- Byte-identical PNG output, the same size, orientation and pixels, the white compositing, metadata stripping and determinism (3.9, 3.10), for every input not rejected by 2.29.
- Fixed messages with no cause or context, the nine codes, and `TypeError` for wrong types (3.11). Only the two messages named in 2.28 change.
- `PreparedImage` hiding, bytearray copying and the `ImagePreparer` protocol (3.12); lazy import and the exports (3.13); packaging (3.14); the test suite (3.15).

**Scope:**
All inputs where `isBugCondition` is false must be unaffected. This includes:
- Every image with a valid M where P <= M, or M is `None`, under any filter state.
- Every image in the error band under any filter state, and every image above `ImageLimits`, under the `ignore` or `error` filter states, whatever M is. F and F' both give `image_too_large`. The only difference is the message wording, which `C_MSG` excludes for the two codes that change; `image_too_large` keeps its message.
- Every rejected input whose code is neither `image_support_unavailable` nor `image_settings_unsafe`, including corrupt, truncated, multi-frame, mismatched and unsupported data.
- Every image whose `has_transparency_data` is false, and every transparent image in an accepted form with at least one composited alpha below 255.
- Every structurally valid PNG (2.29 scanner rules) without tRNS, or with tRNS in an accepted form. This includes PNGs with bytes after an empty IEND, an empty IEND with a bad CRC, bad CRCs in chunks other than IHDR, PLTE and tRNS that Pillow tolerates, and a suggested PLTE of 1–256 entries in a truecolour image, with or without alpha (colour type 2 or 6). Every PNG that F already rejects keeps its code. The existing transparency tests (palette and 8-bit RGB keys written by Pillow, test_prepare.py ~947–993) stay in this group.
- Every environment in which all capabilities that the selected format needs are present, whatever other capabilities are missing (2.14).
- Every `PreparedImage` built from a policy PNG whose size and digest match its rendition (including every `prepare_image` output).

## Hypothesized Root Cause

1. **`Image.open` owns the bomb check (H1)**: `_render` (images.py ~501) calls `image_module.open(io.BytesIO(data), formats=...)`. `_open_core` calls `factory(fp, filename)` and then `_decompression_bomb_check(im.size)` (Image.py ~3692–3694). That check calls `warnings.warn(..., DecompressionBombWarning)` when `MAX_IMAGE_PIXELS < pixels <= 2 * MAX_IMAGE_PIXELS` (Image.py ~3593–3598). Whether the warning becomes an exception is decided by the caller's filters, and the SDK's `except bomb` only sees it under `error`. Confirmed by probe: `Image.open` of a 40×40 PNG with M = 1,000 recorded one `DecompressionBombWarning`.

2. **The SDK never reads M (Q1)**: the static tests forbid any mention of `MAX_IMAGE_PIXELS` (1.9), so the SDK cannot validate it. Pillow compares M without type checks (Image.py ~3581–3593): `None` disables the check; NaN and +inf make every comparison false; a string raises `TypeError`; `True`, `0` and negative values make every image fail.

3. **No capability check, and no public decoder check (Q2)**: `_import_pillow` (images.py ~422–432) checks only importability and the version. Without libwebp, `WebPImagePlugin._accept` returns a string (WebPImagePlugin.py ~29–40), `Image.open` warns with it and raises `UnidentifiedImageError` (Image.py ~3726–3731). The SDK then reports `image_decode_failed`. Pillow's public `features.check_codec(name)` returns `f"{codec}_encoder" in dir(Image.core)` (features.py ~84–99), so it detects encoders only. Decoders are looked up as `getattr(core, f"{name}_decoder")` (Image.py ~504–527). The zlib encoder is needed for every input because the output is PNG.

4. **Prefix-only version parsing (L3)**: `_version_tuple` (images.py ~434–438) uses `re.match(r"(\d+)\.(\d+)\.(\d+)", version)`. Any suffix is ignored, and there is no upper bound. `\d` also matches non-ASCII digits.

5. **Metadata-based flag (L1)**: `transparent = bool(source.has_transparency_data)` (images.py ~525). `has_transparency_data` is true for the RGBA, LA and PA modes, for any `"transparency"` key, and for an RGBA palette (Image.py ~1712–1730). Pillow's own docstring says that the image "might still appear solid".

6. **Pillow's PNG tRNS handling (1.24)**: `PngImagePlugin.chunk_tRNS` (~507–536) stores the raw 16-bit key for modes `L`, `I;16` and `RGB` whatever the bit depth, maps any non-zero 1-bit key to 255, and overwrites `im_info["transparency"]` for every tRNS chunk, so the last one wins. Samples at bit depths 2 and 4 are unpacked to scaled 8-bit values, 16-bit greyscale becomes `I;16` and is clipped on conversion, and 16-bit RGB is reduced to the high byte, while `convert_transparent` (Image.py ~1119–1130) receives the raw key. Every probe result fits one rule: the key's low byte is compared with the sample after conversion to 8 bits. That rule is inferred from the observations; the C implementation of `convert_transparent` was not read. Chunks after IDAT are read in `load_end`, which is why a late tRNS appears in `info` only after `load()`. All of this was confirmed by probe (Verification Record).

7. **Header-only PNG check (L6)**: `_check_bytes_match_rendition` (images.py ~256–273) reads only the signature, the first chunk's type and length, and the dimensions. It interpolates the dimensions into the message.

8. **One broad `try` per phase (L5)**: the load block (images.py ~522–552) wraps the size comparison, the transpose lookup and the compositing decision together with the Pillow calls. `_header_problem` is also called inside `try` (images.py ~512–517).

9. **Messages written for single causes (1.23)**: errors.py ~54–59.

## Correctness Properties

Property 1: Bug Condition - Pillow-independent, fail-closed image preparation

_For any_ input X where the bug condition holds (isBugCondition(X) returns true), the fixed code F' SHALL behave as follows:

- (C_H1) F' raises `IntelligenceError(image_too_large)` under all four filter states, for JPEG, PNG and WebP. No `DecompressionBombWarning` is recorded or written to stderr. `MAX_IMAGE_PIXELS`, `LOAD_TRUNCATED_IMAGES` and `warnings.filters` are unchanged afterwards.
- (C_Q1) F' raises `image_settings_unsafe` before any Pillow decoder is constructed, whatever the image's size.
- (C_Q2) F' raises `image_support_unavailable` before any decoder is constructed, including when the capability check itself raises (for example a `UserWarning` raised under an `error` filter). `Image.core` and `PIL.features` are unchanged afterwards.
- (C_L3) F' raises `image_support_unavailable`.
- (C_L1) F' returns a `PreparedImage` with `alpha_composited = False` and the same PNG bytes as F.
- (C_TRNS) F' raises `image_decode_failed` without calling `load()`.
- (C_STRUCT) F' raises `image_decode_failed`, with its fixed message, without calling `load()`.
- (C_WEBP_SIZE) F' raises `image_decode_failed`.
- (C_L5) F' lets the SDK-logic exception propagate unchanged, instead of reporting `image_decode_failed`.
- (C_MSG) the message equals the fixed text of 2.28 exactly, and so contains no input value.
- (C_L6) `PreparedImage` validation raises `ValidationError` for every non-policy PNG, with a fixed message that contains no input value.

Every `IntelligenceError` has no `__cause__` and no `__context__`. No result has `alpha_composited = False` while transparency metadata was ignored or misapplied.

**Validates: Requirements 2.1, 2.2, 2.3, 2.4, 2.5, 2.6, 2.7, 2.12, 2.13, 2.16, 2.17, 2.19, 2.20, 2.21, 2.26, 2.27, 2.28, 2.29**

Property 2: Preservation - Unchanged results outside the bug condition

_For any_ input X where the bug condition does NOT hold (isBugCondition(X) returns false), the fixed code SHALL produce the same result as the original code. For a successful call, F'(X) and F(X) have byte-identical PNG data and equal renditions, including `alpha_composited`. For a failed call, they raise `IntelligenceError` with the same code and the same message, or `TypeError`. `PreparedImage` validation accepts and rejects the same values. This preserves the order of checks, `ImageLimits`, the three-decoder restriction, multi-frame rejection, the rendition policy, metadata stripping, determinism, the error contract, lazy import, the exports and the packaging. Missing capabilities that the selected format does not need change nothing.

**Validates: Requirements 2.5, 2.6, 2.14, 2.18, 3.1, 3.2, 3.3, 3.4, 3.5, 3.6, 3.7, 3.8, 3.9, 3.10, 3.11, 3.12, 3.13, 3.14, 3.15**

Requirements 2.8–2.11, 2.15, 2.22–2.25 and 2.30 are documentation and test requirements; they are covered by Fix Implementation items 11 and 13 and by the Testing Strategy.

## Fix Implementation

### Changes Required

Assuming the root cause analysis is correct:

**File**: `packages/shapein3d-sdk/src/shapein3d/intelligence/images.py`

**Planned order of checks in `prepare_image`** (new steps are marked NEW; all others are unchanged):

| # | Check | Code on failure | Needs Pillow |
|---|---|---|---|
| 1 | Argument types; `_revalidated(media)` | `TypeError` | no |
| 2 | `len(data) > limits.max_bytes` | `image_too_large` | no |
| 3 | `media_type`, `byte_size`, `sha256` present | `image_unverified` | no |
| 4 | length and SHA-256 match | `image_integrity_mismatch` | no |
| 5 | `media_type` is JPEG, PNG or WebP (selected format) | `unsupported_image_format` | no |
| 6 | `import PIL`; NEW strict version gate; then import `Image`, `ImageFile`, `features`, `JpegImagePlugin`, `PngImagePlugin`, `WebPImagePlugin` | `image_support_unavailable` | yes |
| 7 | NEW: the capability matrix for the selected format (decoder, then zlib encoder) | `image_support_unavailable` | yes |
| 8 | `ImageFile.LOAD_TRUNCATED_IMAGES` is truthy | `image_settings_unsafe` | yes |
| 9 | NEW: read M once with `getattr(Image, "MAX_IMAGE_PIXELS", _MISSING)`; it must be valid (`None`, or `type(M) is int and M >= 1`) | `image_settings_unsafe` | yes |
| 10 | NEW position: after the global safety checks. If `_is_webp(data)`: SDK canvas parsed and within `ImageLimits` (the canvas is kept for steps 13 and 14c). SDK logic on the bytes; it does not call Pillow, but it now runs after Pillow is known to be usable | `image_decode_failed` / `image_too_large` | no |
| 11 | NEW: detected format from the magic bytes; none detected | `image_decode_failed` | no |
| 11a | NEW: if the detected format is PNG: `scan := _png_structure_scan(data)` (a `_PngScan`, or `None` for structurally invalid); the result is kept, and its verdict is applied at the end of step 14c and checked again at 14e' | none here (the function never raises; its verdict is deferred) | no |
| 12 | NEW: the plugin module's `_accept(data[:16]) is True` | `image_decode_failed` | yes |
| 13 | NEW: if the detected format is WebP: `_pillow_bomb_problem(canvas, M)`, before construction | `image_too_large` | no |
| 14a | NEW: plugin construction, in place of `Image.open` | `image_too_large` (bomb backstop) / `image_decode_failed` | yes |
| 14b | Header snapshot `_Header(format, size, n_frames, is_animated)`, plus NEW `"transparency" in source.info` | `image_decode_failed` | yes |
| 14c | NEW: `_pillow_bomb_problem(header.size, M)`; then, NEW, for WebP `header.size == canvas`; then `_header_problem(header, ...)` as before; then, NEW, `_png_problem(fmt, data, scan, info_has_transparency)` (structure, allow-list and cross-check) | `image_too_large` / `image_decode_failed` / `image_multi_frame` / `unsupported_image_format` / `image_format_mismatch` | no |
| 14d | `load()`; read the loaded size, `has_transparency_data` and NEW `"transparency" in source.info` | `image_too_large` (backstop) / `image_decode_failed` | yes |
| 14e | The loaded size equals the header size; NEW (14e'): `_png_problem` again with the post-load `"transparency" in source.info` (the scanner verdict itself cannot change) | `image_decode_failed` | no |
| 14f | Raw orientation value via `getexif()` (an exception counts as no value) | none | yes |
| 14g | Orientation validation (`type(value) is int and 1 <= value <= 8`) and the transpose lookup | none | no |
| 14h | Transpose, then either convert to RGBA, take `getchannel("A").getextrema()`, composite over white and convert to RGB, or convert to RGB | `image_too_large` (backstop) / `image_decode_failed` | yes |
| 14i | NEW: `alpha_composited = transparent and alpha_min < 255` | none | no |
| 14j | `tobytes`, `frombytes`, `save(format="PNG", compress_level=6)` | `image_too_large` (backstop) / `image_decode_failed` | yes |
| 15 | `media.image_size` equals the result; build `ImageRendition` and `PreparedImage` (NEW strict validation) | `image_integrity_mismatch` | no |

Reasons for this order:

- **Steps 6 and 7 come before steps 8 and 9.** A missing or unsupported Pillow, or a missing capability, is reported before a misconfiguration, as it is today (Pillow missing gives `image_support_unavailable` before `LOAD_TRUNCATED_IMAGES` is read). Steps 8 and 9 give the same code with the same message, so their relative order cannot be observed.
- **Step 7 checks only the selected format's needs (2.14).** If the detected format differs from the selected one, the selected format's capabilities are checked, and step 12 guards WebP construction; a PNG or JPEG detected under another media type is constructed (construction needs no decoder) and reaches `image_format_mismatch` in step 14c before `load()`, as today.
- **Step 9 comes before step 10 and before steps 11–14.** This satisfies 2.4 literally: an invalid M is reported before any image-specific check, whatever the image's size, including a WebP whose canvas exceeds `ImageLimits` or whose header cannot be read.
- **Precedence.** A missing or unsupported Pillow, or a missing required capability (steps 6–7), takes precedence over the settings checks (steps 8–9). The settings checks take precedence over image-specific canvas, header and size errors (step 10 and later). Invalid Pillow settings therefore always win over an oversized or malformed WebP canvas, while a missing capability wins over invalid settings. The checks that need no Pillow (steps 1–5) still come first, so the byte limit is checked before hashing and an unsupported media type is reported before any Pillow check.
- **Step 11 stays after the global safety checks and the WebP canvas check.** Data that matches no magic is `image_decode_failed` today only after Pillow is imported and `LOAD_TRUNCATED_IMAGES` is checked. Keeping that position preserves the code for garbage data when Pillow is missing: the Pillow gate comes first, so garbage data without Pillow still gives `image_support_unavailable` (3.4, 3.15).
- **History.** The previous draft of this table ran the WebP canvas check before the Pillow import. It was corrected after independent review so that the order follows 2.4. The implementation and its regression tests follow the corrected order.
- **Step 14c runs the bomb check before `_header_problem`.** `Image.open` ran Pillow's check before any SDK header check, so an error-band image that is also multi-frame or mismatched stays `image_too_large` (3.3, 3.6, Property 2).
- **Step 14c runs the WebP size cross-check before `_header_problem`.** It is an integrity check of Pillow's parse. When the sizes differ, no size-dependent decision is made on Pillow's size.
- **Step 11a scans early, and step 14c applies the verdict last, before `load()`.** The scan is pure SDK logic over bytes already verified by SHA-256, so it can run before Pillow is involved. Its verdict is deferred to the end of 14c for two reasons. Images that the existing header checks reject (`image_too_large`, `image_multi_frame`, `image_format_mismatch`, `unsupported_image_format`) keep their codes (2.29, 3.3, 3.6). Inputs that Pillow's construction already rejects keep `image_decode_failed` from 14a, so Pillow stays an independent layer. Construction parses only the chunks before the first IDAT, which it does today, and no rejected image ever reaches `load()`.

**Function changes in images.py**:

1. **`_import_pillow` returns a `_Pillow` namespace** (a private frozen dataclass) holding `Image`, `ImageFile`, `features`, `JpegImagePlugin`, `PngImagePlugin` and `WebPImagePlugin`, or `None`. It runs `import PIL` first and applies `_pillow_version_supported(getattr(PIL, "__version__", None))` before importing any submodule, so an unsupported Pillow runs no further import-time code. Any `ImportError` returns `None`. Importing the plugins registers them, which `Image.open` previously did through `preinit()`/`init()`. Importing `WebPImagePlugin` without libwebp succeeds and sets `SUPPORTED = False` (WebPImagePlugin.py ~11–15). A side effect: `Image.open(..., formats=("JPEG", "PNG", "WEBP"))` called `init()`, which imports every Pillow plugin, whenever `WEBP` was not yet registered (Image.py ~3683–3684, ~475–497). The fixed code no longer causes that import. This was read from the source and not probed.

2. **Replace `_version_tuple` and `_MINIMUM_PILLOW` with `_pillow_version_supported(version: object) -> bool` (L3, 2.19, Decision 4).** The grammar is the canonical public-version form from PEP 440 Appendix B, plus an optional local label. It uses `re.fullmatch` and explicit `[0-9]` classes, never `\d`:
   ```
   _PILLOW_VERSION = re.compile(
       r"(?:(?P<epoch>[1-9][0-9]*)!)?"
       r"(?P<release>(?:0|[1-9][0-9]*)(?:\.(?:0|[1-9][0-9]*))*)"
       r"(?P<pre>(?:a|b|rc)(?:0|[1-9][0-9]*))?"
       r"(?P<post>\.post(?:0|[1-9][0-9]*))?"
       r"(?P<dev>\.dev(?:0|[1-9][0-9]*))?"
       r"(?:\+(?P<local>[a-z0-9]+(?:\.[a-z0-9]+)*))?"
   )
   FUNCTION _pillow_version_supported(version)
     IF type(version) is not str THEN RETURN False
     m := _PILLOW_VERSION.fullmatch(version)
     IF m is None OR m.epoch OR m.pre OR m.dev THEN RETURN False
     RETURN int(first component of m.release) = 13
   END FUNCTION
   ```
   Decided rules (Decision 4, final):
   - **Accepted**: `13.Y.Z` final releases; post-releases (`13.0.0.post1`); short or long release segments, which PEP 440 pads with zeros (`13`, `13.0`, `13.1.0.1`); local labels (`13.0.0+build.1`). PEP 440 ignores local labels when matching `>=13.0.0,<14.0.0`. Every accepted value has a first release component of 13, so it is at least 13.0.0 and below 14.0.0.
   - **Rejected as out of range**: everything below 13 or at 14 and above; any `a`, `b`, `rc` or `.dev` segment on any version, including `14.0.0.dev0`, `14.0.0rc1` and `13.0.0.post1.dev0`; any epoch of 1 or more. In PEP 440 every version with an epoch of 1 or more is greater than every version without an epoch.
   - **Rejected as non-canonical (fail-closed)**: spellings that PEP 440 would normalise, for example `13.0.0-rc1`, `13.0.0c1`, `13.0.0RC1`, `v13.0.0`, surrounding whitespace, `13.00.0`, `013.0.0`, an explicit `0!` epoch, and the implicit post-release forms `13.0.0-1`, `13.0.0post1`, `13.0.0-post1` and `13.0.0.post`. Also rejected: non-ASCII digits, the empty string, and non-`str` values. Pillow's own `__version__` is always canonical, so a non-canonical string means a modified build. Some rejected forms are inside the range after normalisation; rejecting them is the approved policy, with no new dependency.
   - No `packaging` import (3.14).

3. **Add `_capabilities_present(pillow, fmt) -> bool` (Q2, 2.13, 2.14, Decision 2).** The required capabilities come from a fixed SDK mapping, looked up outside any `try`:
   ```
   _DECODER_ATTRIBUTE = {"JPEG": "jpeg_decoder", "PNG": "zip_decoder"}   // WEBP uses check_module
   FUNCTION _capabilities_present(pillow, fmt)
     attribute := _DECODER_ATTRIBUTE.get(fmt)                  // SDK logic, outside try
     try:
       IF fmt = "WEBP" THEN decoder := pillow.features.check_module("webp")
       ELSE decoder := hasattr(pillow.Image.core, attribute)
       encoder := pillow.features.check_codec("zlib")
     except MemoryError: raise
     except Exception: RETURN False                            // includes a warning raised as an error
     RETURN decoder is True AND encoder is True                // SDK logic, outside try
   END FUNCTION
   ```
   - The `try` contains only Pillow calls. `hasattr` on `Image.core` (the `PIL._imaging` extension module) reads an attribute and never modifies it. No attribute of `Image.core` or `features` is assigned, deleted or wrapped.
   - `check_module("webp")` imports `PIL._webp`. It returns `False` on `ModuleNotFoundError`, and on any other `ImportError` calls `warnings.warn(str(ex))` and returns `False` (features.py ~40–45). Probe: under `always` it returned `False` and recorded one `UserWarning`; under `ignore` it returned `False`; under `error` it raised `UserWarning`, which this `try` maps to `False`. Under the application's normal filters the warning is Pillow's and is left to the application (2.7, 2.23).
   - `check_codec` and `check_module` raise `ValueError` only for unknown names, which cannot happen for `zlib` and `webp`.
   - `jpeg_encoder` is never checked (2.14). Probe: with `jpeg_encoder` hidden, `check_codec("jpg")` became `False` while JPEG, PNG and WebP preparation all still worked.

4. **Add the M validity check (Q1, 2.4, 2.5).** `_MISSING = object()`, then `max_image_pixels = getattr(pillow.Image, "MAX_IMAGE_PIXELS", _MISSING)`. M is valid only when `max_image_pixels is None or (type(max_image_pixels) is int and max_image_pixels >= 1)`; otherwise the call fails with `image_settings_unsafe`. The value is read once per call and passed to `_render`, so the validity check and the comparisons see the same value. The SDK never assigns, deletes or `setattr`s it (2.7).

5. **Add `_pillow_bomb_problem(size: object, max_image_pixels: int | None) -> IntelligenceErrorCode | None` (H1, 2.1–2.3, 2.6).** It is pure SDK logic:
   ```
   FUNCTION _pillow_bomb_problem(size, M)
     IF M is None THEN RETURN None
     IF NOT (size is a tuple of two values whose type is exactly int) THEN RETURN None   // _header_problem reports it
     (w, h) := size
     IF max(1, w) * max(1, h) > M THEN RETURN image_too_large
     RETURN None
   END FUNCTION
   ```
   It is called on the SDK canvas before WebP construction (step 13) and on Pillow's header size after every construction (step 14c). For WebP the second call is redundant but harmless.

6. **Add `_detected_format(data) -> str | None`** (SDK logic). It returns JPEG when `data.startswith(b"\xff\xd8\xff")`, PNG when `data.startswith(_PNG_SIGNATURE)`, WEBP when `_is_webp(data)`, and otherwise `None`. These are the same tests as `JpegImagePlugin._accept` (~343–346) and `PngImagePlugin._accept` (~776–778). `_is_webp` plus a successful SDK canvas parse is equivalent to the RIFF, WEBP and fourcc tests in `WebPImagePlugin._accept` (~29–40).

7. **Replace `Image.open` in `_render` with plugin construction (H1, 3.5).** The factory mapping is `JPEG → JpegImagePlugin.jpeg_factory`, `PNG → PngImagePlugin.PngImageFile` and `WEBP → WebPImagePlugin.WebPImageFile`. Before construction, the plugin module's `_accept(data[:16])` must return exactly `True` (an identity test, not truthiness), which reproduces what `Image.open` evaluated (Image.py ~3688–3690). Probe: with `SUPPORTED = False`, WebP's `_accept` returned the truthy string "image file could not be identified because WEBP support not installed", so a truthiness test would be wrong. In that case the SDK reports `image_decode_failed` without constructing anything. Constructing it would fail with `NameError`, because `WebPImageFile._open` uses `_webp`, which is unbound when its import failed (WebPImagePlugin.py ~11–15, ~82). This guard matters only when the detected format is not the selected one, because step 7 already covers the selected one. Facts verified for direct construction:
   - `ImageFile.__init__` stores a stream with `_exclusive_fp = False` and `filename = ""` (ImageFile.py ~146–150). It converts `IndexError`, `TypeError`, `KeyError`, `EOFError` and `struct.error` from `_open` into `SyntaxError`, and rejects empty modes and non-positive sizes (ImageFile.py ~153–179). With `filename = ""`, `load()` never uses `mmap` (ImageFile.py ~307). Probe: construction of a 40×40 PNG, JPEG, lossless WebP and lossy WebP gave `_exclusive_fp = False`. After `load()`, `im.fp` was `None` and the `BytesIO` was not closed. Garbage after a PNG or JPEG signature raised `SyntaxError`.
   - `jpeg_factory` (JpegImagePlugin.py ~878–904) constructs `JpegImageFile` and, when the MP header has more than one image, adopts it as `MpoImageFile`. `_after_jpeg_open` sets `n_frames` and `is_animated` and seeks the stream, but does not call `MpoImageFile.seek` or the bomb check (MpoImagePlugin.py ~119–140). Probe: a two-frame MPO gave `MpoImageFile`, format `MPO`, `n_frames = 2`, `tell() = 0`, and no warnings, with M = 10 (P = 64), which shows that no bomb check ran. A malformed MP header makes `jpeg_factory` call `warnings.warn` (a `UserWarning`), exactly as under `Image.open`. Other exceptions from `adopt` propagate and become `image_decode_failed`, also as under `Image.open`, whose `_open_core` re-raises everything except `SyntaxError`, `IndexError`, `TypeError` and `struct.error` (Image.py ~3696–3702).
   - `WebPImageFile._open` reads 30 bytes and calls `Image._decompression_bomb_check(size, error_only=True)` before `_webp.WebPAnimDecoder(s)` (WebPImagePlugin.py ~66–82). With `error_only=True` it can raise `DecompressionBombError` but never warns. Probe: M = 500 with a 40×40 WebP raised `DecompressionBombError` from the constructor. M = 1,000 constructed without any warning. Because step 13 has already rejected every P > M, this check can fire only if another thread lowers M in between, and the backstop maps it to `image_too_large`.
   - None of the constructors calls `_decompression_bomb_check` except WebP (`error_only`). A search of all `PIL/*.py` found the check only in `Image.open`, `Image.crop` (~1410), `MpoImageFile.seek` (~165), `TiffImageFile.load_prepare` (~1354), WebP `_open`, and plugins the SDK never constructs.
   - How 3.5 is preserved without `formats=`: the SDK constructs exactly one of three plugin classes, chosen by magic tests identical to those plugins' `_accept` functions. It never calls `Image.open`, `Image.init()` or any registry lookup on the data, so no other decoder is offered the bytes. `getexif()` parses EXIF with `TiffImagePlugin.ImageFileDirectory_v2`, a metadata parser rather than an image decoder, as today. The SDK never calls `get_child_images`, `seek`, `crop` or `ImageOps`, so the `Image.open` calls at ImageFile.py ~255 and JpegImagePlugin.py ~503 (`load_djpeg`) are never reached.

8. **Restructure `_render` (L5, 2.27).** Every `try` that has `except Exception` contains only Pillow calls, in this form:
   ```
   try:
       <Pillow calls only>
   except (DecompressionBombError, DecompressionBombWarning):
       return image_too_large, None
   except MemoryError:
       raise
   except Exception:
       return image_decode_failed, None
   ```
   The SDK logic between these blocks runs outside every handler: the factory lookup, `_pillow_bomb_problem`, the WebP cross-check, `_header_problem`, `_png_structure_scan`, `_trns_accepted`, `_png_problem`, the size comparison, the transparency-presence comparison, orientation validation, the transpose lookup, `alpha_min < 255`, and the assembly of the result tuple. `_capabilities_present` (item 3) follows the same rule.
   - `_header_problem(source, expected_format, limits)` keeps its signature but receives the `_Header` snapshot. The existing fake-`Header` tests (test_prepare.py ~476–494) still apply.
   - `_orientation(source)` becomes `_exif_orientation_value(source)`, which returns the raw value inside a `try` (an exception gives `None`), plus `_valid_orientation(value) -> int`, which keeps `type(value) is int and 1 <= value <= 8` (L2, 2.18).
   - The source stays managed by `with source:`. For a stream, `ImageFile.__exit__` only sets `fp = None` (ImageFile.py ~193–197) and cannot raise.
   - Helper names must not contain the substring `open(` (for example, use `_construct_source`, not `_open_source`), because `test_there_is_no_network_storage_or_async_code` bans `open(` anywhere in the file text (test_prepare.py ~786–793).

9. **`alpha_composited` from pixels (L1, 2.16, 2.17).** The pixel path is unchanged: when `has_transparency_data` is true, the image is converted to RGBA and composited over white; otherwise it is converted to RGB. This keeps the output byte-identical (3.9). Inside the compositing `try`: `alpha_min, _ = rgba.getchannel("A").getextrema()`. After it: `alpha_composited = transparent and type(alpha_min) is int and alpha_min < 255`. JPEG is always `False`, because no JPEG mode has transparency data. Probe: RGB, L and CMYK JPEGs gave `has_transparency_data = False`. Because every unaccepted tRNS form is rejected first (item 9b), `alpha_composited = False` can only mean that Pillow applied all transparency metadata and no pixel had alpha below 255. Facts:
   - `getchannel` allocates one single-band copy, W × H bytes: about 38 MiB at the default 40,000,000 pixels and about 85 MiB at 89,478,485. `getextrema()` on a single-band image allocates nothing more. `getextrema()` on the RGBA image would instead copy all four bands one after another (Image.py ~1561–1574). The band is released before the composite.
   - Neither `getchannel` nor `getextrema` calls the bomb check. Probe: with M = 1, the full pipeline (load, getexif, all seven transposes, `convert("RGBA")`, `getchannel("A").getextrema()`, `getextrema()`, `alpha_composite`, `convert("RGB")`, `frombytes`, PNG `save`) raised nothing and recorded no warning for PNG, JPEG and WebP.
   - Probe results for the minimum alpha after `convert("RGBA")`: opaque RGBA 255; one transparent pixel 0; palette with unused int tRNS 255, used 0; palette with unused bytes tRNS 255, partly used 64; RGB colour key unmatched 255, matched 0; L colour key unmatched 255, matched 0; opaque LA 255; mode `1` key matched 0; lossy WebP with alpha 128 gave 128. A lossless WebP saved from opaque RGBA decodes as RGB (`has_transparency_data = False`).

9b. **Strict input-PNG scanner and tRNS allow-list (Decision 3, scanner Q1–Q3 = A; 1.24, 1.26, 2.29).** New SDK-logic functions with no Pillow calls. The final prototype `kiro_scanner_proto4.py` in `%TEMP%` follows this pseudocode, including the order of the cheap checks before each CRC and the two iteration counters, and was run against every probe case (Verification Record). It is a copy of `kiro_scanner_proto3.py` with one change: `PLTE_OPTIONAL = {2, 6}` instead of `{2}`. `kiro_scanner_proto3.py` forbade a PLTE in colour type 6. The earlier prototype `kiro_scanner_proto.py` computed the CRC first, accepted a non-empty IEND, and allowed a PLTE in unknown colour types. The results of both older prototypes are kept in the Verification Record for comparison.
   ```
   // Fixed constant, verified against Pillow 13.0.0 (kiro_trns_probe.py, kiro_caps_probe.py,
   // kiro_scan_probe2.py). Revalidate by re-running the 2.29 tests whenever the supported
   // Pillow range changes.
   _TRNS_ALLOWED = {(0, 1), (0, 8), (2, 8), (3, 1), (3, 2), (3, 4), (3, 8)}   // (colour type, bit depth)
   _PLTE_OPTIONAL = {2, 6}       // truecolour, with or without alpha: suggested palette,
                                 // 1-256 entries, no bit-depth rule
   _PLTE_REQUIRED = {3}          // indexed colour: 1-256 entries and at most 2**depth
                                 // every other colour type (0, 4 and invalid values): PLTE forbidden
   _MAX_CHUNK_LENGTH = 2**31 - 1

   FUNCTION _png_structure_scan(data) -> _PngScan | None      // None = structurally invalid
     // The loop below lives in _png_structure_walk, which also returns the counts of loop entries
     // and complete headers examined ("Counters"); _png_structure_scan returns only the result.
     // data is bytes whose SHA-256 was verified and which starts with the PNG signature (step 11).
     // Fields are read with struct.unpack_from at verified offsets; the only slice taken per chunk
     // is the 4-byte type. CRCs use zlib.crc32 over memoryview slices (no copy). Nothing after the
     // first IEND is read.
     n := len(data); view := memoryview(data); pos := 8
     ihdr := None; plte_entries := None; trns := None; idat_seen := False
     LOOP                                                     // one "loop entry" per pass
       IF n - pos < 12 THEN RETURN None                         // terminal check: 0-11 bytes left
                                                                // (partial header, or no IEND); reads no field
       // from here on this pass is a "complete header examined"
       length := unpack_from(">I", data, pos)
       IF length > _MAX_CHUNK_LENGTH OR length > n - pos - 12 THEN RETURN None
       ctype := data[pos+4 : pos+8]                             // 4 bytes
       IF NOT ctype.isalpha() THEN RETURN None                  // bytes.isalpha: ASCII letters only
       body := pos + 8                                          // an offset, not a slice
       IF ihdr is None THEN                                     // the first chunk
         IF ctype != IHDR OR length != 13 THEN RETURN None
         IF NOT crc_ok(view, data, pos, length) THEN RETURN None
         (width, height, depth, colour) := unpack_from(">IIBB", data, body)
         ihdr := (width, height, depth, colour)
       ELSE IF ctype = IHDR THEN RETURN None                    // duplicate
       ELSE IF ctype = PLTE THEN
         IF plte_entries is not None OR idat_seen OR trns is not None THEN RETURN None
         IF colour NOT IN _PLTE_OPTIONAL AND colour NOT IN _PLTE_REQUIRED THEN RETURN None
                                                                // 0, 4 and invalid colour types
         IF length = 0 OR length % 3 != 0 OR length > 768 THEN RETURN None   // 1-256 entries
         IF colour = 3 AND length // 3 > 2**depth THEN RETURN None          // colour type 3 only;
                                                                // never applied to 2 or 6
         IF NOT crc_ok(view, data, pos, length) THEN RETURN None
         plte_entries := length // 3
       ELSE IF ctype = tRNS THEN
         IF trns is not None OR idat_seen OR length > 256 THEN RETURN None
         IF NOT crc_ok(view, data, pos, length) THEN RETURN None
         trns := (body, length)                                 // offset and length only
       ELSE IF ctype = IDAT THEN idat_seen := True              // skipped by offset; no CRC
       ELSE IF ctype = IEND THEN
         IF length != 0 THEN RETURN None                        // non-empty IEND (boundary already checked)
         EXIT LOOP                                              // no CRC check; nothing after IEND is read
       // every other chunk type: skipped by offset; no CRC (left to Pillow)
       pos := body + length + 4
     END LOOP
     IF NOT idat_seen THEN RETURN None
     IF colour = 3 AND plte_entries is None THEN RETURN None
     RETURN _PngScan(width, height, depth, colour, plte_entries, trns)
   END FUNCTION

   FUNCTION crc_ok(view, data, pos, length) -> bool
     RETURN zlib.crc32(view[pos+4 : pos+8+length]) = unpack_from(">I", data, pos+8+length)
   END FUNCTION

   FUNCTION _trns_accepted(data, scan) -> bool                  // 2.29 allow-list
     IF scan.trns is None THEN RETURN True
     IF (scan.colour, scan.depth) NOT IN _TRNS_ALLOWED THEN RETURN False
     (offset, length) := scan.trns
     IF scan.colour = 0 THEN RETURN length = 2 AND unpack_from(">H", data, offset) <= 2**scan.depth - 1
     IF scan.colour = 2 THEN RETURN length = 6 AND every value of unpack_from(">HHH", data, offset) <= 255
     // colour = 3: the scan guarantees a PLTE before this tRNS
     RETURN 1 <= length <= scan.plte_entries
   END FUNCTION

   FUNCTION _png_problem(fmt, data, scan, info_has_transparency) -> code | None   // end of 14c, and 14e'
     IF fmt != PNG THEN
       RETURN image_decode_failed IF info_has_transparency ELSE None        // JPEG and WebP backstop
     IF scan is None OR NOT _trns_accepted(data, scan) THEN RETURN image_decode_failed
     IF info_has_transparency != (scan.trns is not None) THEN RETURN image_decode_failed   // cross-check
     RETURN None
   END FUNCTION
   ```
   - **Source of truth.** The scanner decides; `source.info` is only a cross-check after construction and again after `load()`. The probe showed why `info` alone cannot decide: Pillow maps a 1-bit key of 2 to 255, keeps only the last of two tRNS chunks, and adds a tRNS chunk that follows IDAT to `info` only during `load()`. For JPEG and WebP, step 14c and 14e' require `"transparency" not in source.info` as the same backstop (read from source: neither plugin sets that key).
   - **Pillow stays independent.** The scanner adds rejections and removes none. Inputs that Pillow rejects (for example a bad CRC in an ancillary chunk before IDAT, IDAT chunks that are not consecutive, a PLTE of 257 entries) still fail in Pillow's construction or `load()` with `image_decode_failed` (probe).
   - **Scope.** The scanner does not validate IHDR field values (Pillow maps them to a mode or rejects them), IDAT continuity (Pillow rejects it), or CRCs of chunks other than IHDR, PLTE and tRNS (scanner Q2 = A). It does not check the input IEND's CRC. It does check the input IEND's declared length: the boundary check that applies to every chunk runs first, and then any non-zero length is rejected (correction 1). Bytes after an empty IEND are never read. The output-side rule of 2.20 (item 10) is separate and also requires a valid IEND CRC and nothing after IEND.
   - **PLTE rules by colour type** (correction 2 as finally corrected; the same table as bugfix.md 2.29):

     | IHDR colour type | PLTE |
     |---|---|
     | 0 (greyscale) | forbidden |
     | 2 (truecolour) | optional, 1–256 entries, no bit-depth rule |
     | 3 (indexed colour) | required, 1–256 entries and at most 2^depth |
     | 4 (greyscale with alpha) | forbidden |
     | 6 (truecolour with alpha) | optional, 1–256 entries, no bit-depth rule |
     | any other value | forbidden (fail-closed; Pillow already rejects these IHDRs) |

     At most one PLTE, before tRNS and before the first IDAT. For colour type 3, 2^depth is 2, 4, 16 or 256 at bit depths 1, 2, 4 and 8. Colour types 2 and 6 follow the PNG specification, which allows a suggested palette there.
     - The `length // 3 > 2**depth` test runs only for colour type 3. The valid bit depths for colour types 2 and 6 are 8 and 16, where 2^depth is at least 256, so the test could never fire there anyway; the 256-entry cap is the binding limit. The probe (`kiro_png_struct_probe4.py`, Verification Record) shows the cap at the valid depths: PLTEs of 1, 255 and 256 entries are accepted and 257 entries are rejected, for both colour types at depths 8 and 16. It cannot show that the bit-depth test is absent. That is guaranteed by the pseudocode and pinned by a unit test that calls the scanner logic directly for colour types 2 and 6 (Unit Tests). No invalid-IHDR probe is cited for it.
     - A PLTE in colour type 0, 4 or an invalid colour type is rejected. Without a PLTE, invalid colour types are left to Pillow. Pillow rejects the IHDR (probe d6, d7: colour type 5 gives `SyntaxError`); those two cases show only that Pillow rejects invalid colour types and are not evidence for any other rule.
     - For an 8-bit palette, a 257-entry PLTE fails the 256-entry cap, which is checked before the bit-depth rule.
   - **Palette rules.** Palette tRNS before PLTE (the PLTE then counts as "PLTE after tRNS"), and palette tRNS longer than the palette, are rejected by policy (approved), although Pillow applied both in the probe. Both are invalid under the PNG specification, and rejecting them keeps the allow-list small.
   - **Interlacing.** The probe confirmed correct alpha for Adam7-interlaced grey 1, grey 8, RGB 8 and palette 1, 2 and 8 with tRNS (11×9 images), so interlacing is not restricted.
   - **Counters.** The loop is implemented once, in a private `_png_structure_walk(data) -> tuple[_PngScan | None, int, int]` that also returns the number of complete headers examined and the number of loop entries (see "Scanner complexity and resource limits"). `_png_structure_scan(data)` returns only the first element. The counts are two integers, so memory stays constant; tests use them to check the iteration bound on the real loop.
   - **Errors.** `_png_structure_scan` and `_trns_accepted` cannot raise for any `bytes` input: every offset is checked before `unpack_from` reads it. They run outside every `except Exception` block (2.27), so a programming error in them propagates. The property test in Testing Strategy checks that they never raise.
   - Rejected alternative (Decision 3, option 1): apply colour keys in SDK code for 16-bit and low-bit-depth images. It needs a mask built from the raw samples (about 153 MiB extra at 40,000,000 pixels for a 32-bit mask image), new pixel code, and it would still leave the 16-bit fidelity limitation.
   - 16-bit fidelity (1.25, 2.30): without tRNS, 16-bit greyscale is still accepted and clipped to 255 by Pillow, and 16-bit RGB is reduced to its high byte. This is documented, not fixed; colour management is out of scope.

10. **Strict `PreparedImage` validation (L6/Q3, 2.20, 2.21, Decision 5).** `_check_bytes_match_rendition` becomes a chunk walker that never decompresses:
    ```
    FUNCTION policyPngProblem(data, rendition) -> message | None
      IF NOT data.startswith(SIGNATURE) THEN RETURN MSG_SIGNATURE
      pos := 8; first := True; ihdr_size := None; idat := 0; iend := False
      WHILE pos < len(data)
        IF iend THEN RETURN MSG_END                               // bytes after IEND, or a second IEND
        IF len(data) - pos < 12 THEN RETURN MSG_STRUCTURE         // truncated chunk
        length := u32be(data, pos)
        IF length > 2**31 - 1 OR len(data) - pos - 12 < length THEN RETURN MSG_STRUCTURE
        type := data[pos+4 : pos+8]; body := data[pos+8 : pos+8+length]
        IF zlib.crc32(type + body) != u32be(data, pos+8+length) THEN RETURN MSG_STRUCTURE
        IF first THEN
          IF type != IHDR OR length != 13 THEN RETURN MSG_LAYOUT
          (w, h, depth, colour, compression, filter, _interlace) := unpack(">IIBBBBB", body)
          IF (depth, colour, compression, filter) != (8, 2, 0, 0) THEN RETURN MSG_PIXEL_FORMAT
          ihdr_size := (w, h); first := False
        ELSE IF type = IDAT THEN idat := idat + 1
        ELSE IF type = IEND THEN
          IF length != 0 THEN RETURN MSG_END                      // Decision 5
          iend := True
        ELSE RETURN MSG_LAYOUT                                    // duplicate IHDR or any other type
        pos := pos + 12 + length
      END WHILE
      IF first OR idat = 0 THEN RETURN MSG_LAYOUT
      IF NOT iend THEN RETURN MSG_END
      IF ihdr_size != (rendition.size.width_px, rendition.size.height_px) THEN RETURN MSG_SIZE
      IF sha256(data) != rendition.sha256 THEN RETURN MSG_DIGEST
      RETURN None
    END FUNCTION
    ```
    - The CRC of every chunk, IEND included, is checked before its type is examined, so an IEND with a bad CRC gives `MSG_STRUCTURE`. IEND must come last because any bytes after it fail. There is exactly one IEND because a second one counts as bytes after IEND. IHDR must be first and unique because a later IHDR fails as `MSG_LAYOUT`. The interlace byte is not checked (2.20).
    - The fixed messages contain no digits, dimensions, digests, chunk type names, lengths, offsets or CRCs:
      - `MSG_SIGNATURE` = "data must be a PNG image" (unchanged)
      - `MSG_STRUCTURE` = "data must be a complete PNG with valid chunk lengths and checksums"
      - `MSG_LAYOUT` = "data must hold only a PNG header and image data, in that order"
      - `MSG_END` = "data must finish with one empty end marker and nothing after it"
      - `MSG_PIXEL_FORMAT` = "data must be a truecolour PNG with eight bits per channel and standard compression and filtering"
      - `MSG_SIZE` = "the PNG size does not equal rendition.size"
      - `MSG_DIGEST` = "the SHA-256 of data does not equal rendition.sha256" (unchanged)
    - Probe: Pillow's PNG output for `Image.frombytes("RGB", ...)` saved with `format="PNG", compress_level=6` passed the prototype walker for 3×2, 97×61, 1500×1500 and 2000×2000 random images. `frombytes` gave `info == {}`. The output contained only IHDR, IDAT and IEND, with IHDR bytes `08 02 00 00 00`, an empty IEND, valid CRCs and no trailing bytes. A 1500×1500 random image produced 104 IDAT chunks, so several IDAT chunks are normal. Walking 12,018,929 bytes took 0.036 s. An RGBA PNG was rejected with the pixel-format message.
    - Source: `PngImagePlugin._save` writes IHDR with compression, filter and interlace 0, and an empty IEND (~1574). It writes iCCP, tRNS, pHYs, eXIf and text chunks only when `info`/`encoderinfo` supplies them (PngImagePlugin.py ~1435–1555), and the SDK saves an image with empty `info` and no extra parameters.

11. **Documentation in images.py** (2.8, 2.13, 2.15, 2.17, 2.23, 2.24, 2.29, 2.30): the module docstring, the "Preparation" steps, "Transparency", "Pillow's global settings and warnings", and the `PILLOW_DEFAULT_MAX_IMAGE_PIXELS` docstring.
    - The SDK reads M but never changes it. Any image above a valid positive M is `image_too_large` whatever the warning filters are. `None` disables only Pillow's threshold. An invalid M fails with `image_settings_unsafe`.
    - `LOAD_TRUNCATED_IMAGES` and M are checked once per call, and another thread can change either while decoding runs. The SDK provides no isolation between threads.
    - The capability matrix, and that it and the tRNS allow-list were verified against Pillow 13.0.0 and must be revalidated when the supported Pillow range changes.
    - The tRNS allow-list, and that every other tRNS form is `image_decode_failed`.
    - The 16-bit fidelity limitation (16-bit greyscale clipped to 255, 16-bit RGB reduced to the high byte).
    - Pillow may emit other `UserWarning`s (TIFF/EXIF metadata, MPO, APNG, and `features.check_module` for a broken WebP module) under the application's filters.
    - Corruption detection for lossy JPEG and WebP is best-effort.
    - The docstring text must not contain `open(`, `threading` or `subprocess`, because the static test bans them in the file text.

**File**: `packages/shapein3d-sdk/src/shapein3d/intelligence/errors.py`

12. **Messages (2.28).**
    - `IMAGE_SETTINGS_UNSAFE`: exactly "Image preparation refuses to run while Pillow accepts truncated images or MAX_IMAGE_PIXELS is invalid."
    - `IMAGE_SUPPORT_UNAVAILABLE`: exactly "Image preparation needs a final release of Pillow >=13.0.0,<14.0.0 with support for the image's format and PNG output; install shapein3d-sdk[images]." This covers a missing Pillow, a version outside the range, a pre-release, development release or non-canonical version ("a final release"), a missing input decoder ("support for the image's format") and a missing zlib encoder ("PNG output").
    - Update both members' enum docstrings to match. The code set stays at nine.

**File**: `packages/shapein3d-sdk/README.md`

13. **README** (2.8, 2.13, 2.15, 2.17, 2.22, 2.23, 2.24, 2.29, 2.30), edited during implementation only:
    - ~427: the SDK reads M but never changes it.
    - ~443 and the `image_decode_failed` row ~472: best-effort detection for lossy formats; unaccepted tRNS forms.
    - ~450: the `alpha_composited` rule from pixels, the tRNS allow-list and its Pillow 13.0.0 revalidation note.
    - ~465–466: the two reworded error rows, including the capability matrix, the point-in-time check and the thread race.
    - ~474: replace the warning paragraph with the new rule, and add the note on other decoder warnings.
    - ~483: label the memory figures. At 40,000,000 pixels, one RGB copy is about 114 MiB (40,000,000 × 3 bytes) and one RGBA copy about 153 MiB (× 4 bytes), plus one alpha band of about 38 MiB. These are conservative estimates, not measurements. The design does not measure peak memory.
    - ~484: the SDK reads `LOAD_TRUNCATED_IMAGES` and `MAX_IMAGE_PIXELS`.
    - A new note on the 16-bit fidelity limitation.

**Files**: `packages/shapein3d-sdk/tests/test_intelligence_prepare_image.py` and `test_intelligence_images.py`. See Testing Strategy.

### Scanner complexity and resource limits

- **Input bound.** The scanner runs on `data` after step 2, so `len(data) <= ImageLimits.max_bytes` (25 MiB by default; any positive int if the caller chooses). All costs below scale with that limit.
- **Counting convention** (the same as bugfix.md 2.29):
  - A *loop entry* is any pass into the loop.
  - A *complete header examined* is a loop entry that found at least 12 bytes remaining and therefore read a length field.
  - The terminal check (`n - pos < 12`) is the only loop entry that is not a complete header examined. It runs when 1 to 11 bytes of a malformed trailing partial header are left, or when the data ends exactly at a chunk boundary with no IEND. It reads no field and rejects.
- **Iteration bound.** Every complete header examined needs 12 bytes, and every one that does not end the scan advances `pos` by `12 + length >= 12` bytes. The number of complete headers examined is therefore at most ⌊(len(data) − 8) / 12⌋: 2,184,532 for 25 MiB. At most one terminal check follows, so loop entries ≤ ⌊(len(data) − 8) / 12⌋ + 1. The +1 occurs only on that rejection path, where loop entries = complete headers examined + 1; on every other path, including every accepted PNG (which stops at IEND), the two counts are equal. This is a proof, not an estimate. The probes matched it: no violation on every truncation of two small PNGs and on 5,000 seeded random inputs, and the measured counts below.
- **Work per iteration.** Constant: one `unpack_from` of 4 bytes, one 4-byte slice, `isalpha` on 4 bytes, and a few comparisons. There is no inner loop over the body.
- **CRC work.** At most one IHDR (13 bytes), one PLTE (at most 768 bytes) and one tRNS (at most 256 bytes) are ever checksummed, 1,037 bytes in total. The position, duplicate, colour-type and length checks run first, and a second IHDR, PLTE or tRNS is rejected before any CRC. IEND is never checksummed.
- **Memory.** Constant extra memory: one `memoryview` (no copy), a few integers, and the 4-byte type slice per iteration, which is released at once. No body is copied, and IDAT is never sliced or decompressed.
- **Measured** with the corrected prototype `kiro_scanner_proto3.py` (`kiro_scan_probe3.py`; CPython 3.12.10; five runs; this machine; not a guarantee). These figures were not re-measured with the final prototype `kiro_scanner_proto4.py`, which differs only in the colour types where a PLTE is optional (`{2, 6}` instead of `{2}`) and does no extra work per chunk:

  | Input | Bytes | Verdict | Complete headers examined | Loop entries | ⌊(len − 8) / 12⌋ | Time (min–max) | `tracemalloc` peak extra |
  |---|---|---|---|---|---|---|---|
  | 2,184,527 empty ancillary chunks | 26,214,391 | accept | 2,184,530 | 2,184,530 | 2,184,531 | 0.772–0.814 s | 665 bytes |
  | the same, with IEND replaced by an 11-byte partial header | 26,214,390 | reject | 2,184,529 | 2,184,530 | 2,184,531 | 0.753–0.782 s | 665 bytes |
  | one IDAT of random data | 26,214,400 | accept | 3 | 3 | 2,184,532 | under 1 ms | 665 bytes |
  | 1500×1500 PNG written by Pillow | 6,760,939 | accept | 106 | 106 | 563,410 | under 1 ms | 674 bytes |

  The earlier prototype measured 0.83–1.67 s and 713–754 bytes on the first, third and fourth inputs (Verification Record). The IEND and PLTE corrections change verdicts, not cost. An earlier probe, a different run on the same machine, measured Pillow's own construction and `load()` of a many-chunk file of the same shape at 3.5–4.2 s. The scanner therefore adds less than Pillow already spends on such input.
- **No chunk-count cap** (scanner Q3 = A). A cap would reject unusual but valid PNGs with many IDAT chunks (Pillow itself wrote 104–106 IDAT chunks for a 1500×1500 image). The linear bound above already limits the cost.

### Rejected alternatives

- **(H1) Intercepting the warning with `warnings.catch_warnings()` or a filter around `Image.open`.** This mutates process-global state (`warnings.filters`, and `showwarning` under `record=True`). It is not thread-safe and breaks 2.7.
- **(H1) Keeping `Image.open` and pre-checking P > M from SDK-parsed headers.** For PNG and JPEG this needs an SDK header parser that agrees with Pillow on every input. A disagreement, or M lowered by another thread between the pre-check and `Image.open`, still lets `Image.open` warn under the application's filters. Direct construction removes the warning path entirely.
- **(H1) Lowering or raising M temporarily.** Forbidden by 2.7, and racy.
- **(Q2) `features.check_codec("jpg")` as the JPEG check.** It tests `jpeg_encoder`, not the decoder (probe: hiding `jpeg_encoder` made it `False` while JPEG decoding worked; hiding `jpeg_decoder` left it `True` while JPEG decoding failed).
- **(Decision 3) Option 1, applying colour keys in SDK code.** See item 9b.
- **(Decision 3) Deciding from `source.info` alone.** It cannot see 1-bit raw keys, duplicate tRNS chunks, or a tRNS after IDAT before `load()` (probe).
- **(Scanner Q1, option B) Also rejecting bytes after IEND.** This would change behaviour for more inputs that work today (probe cases 03a and 03b), for no gain: nothing after IEND is decoded.
- **(Scanner Q1, option C) Strict only for PNGs with PLTE or tRNS.** This needs two code paths, and it leaves structural defects such as a missing IEND tolerated for other PNGs.
- **(Scanner Q2, option B) Verifying every CRC up to IEND.** IDAT data would then be read once more by the SDK, and the rule would reject inputs that work today (a bad IDAT CRC, probe case 09d), duplicating Pillow's checks without serving the tRNS decision.
- **(Scanner Q3, option B) A fixed chunk-count cap.** This would reject unusual valid files; the linear bound already limits the cost.
- **Lenient scanning that stops at the first problem.** The earlier draft stopped quietly on a truncated chunk. A tRNS chunk beyond the stopping point could then reach Pillow unseen, so the scanner now rejects instead.

## Testing Strategy

### Validation Approach

The strategy has two phases. First, run exploration tests on the UNFIXED code to show the counterexamples. Then apply the fix and show that the same tests pass, and that the preservation tests pass both before and after. The project uses `unittest` and has no Hypothesis dependency, and 3.14 forbids new dependencies. The property-based tests therefore use seeded `random.Random` generators inside `subTest` loops, as the existing tests already do (for example `test_lossless_input_keeps_every_pixel_and_is_not_resized`). Each generator records its seed in the subtest parameters, so failures can be reproduced. Tests may use `warnings.catch_warnings()`. Tests that set filter states process-wide run in fresh subprocesses through the existing `run()` helper.

Two test helpers are added:
- **`CoreProxy`**: an object that forwards attribute reads to the real `PIL.Image.core` but raises `AttributeError` for, and omits from `dir()`, a chosen set of names. Tests substitute it with `mock.patch.object(Image, "core", CoreProxy(Image.core, {...}))`, which restores the real module afterwards. Probe: this makes `hasattr` and `features.check_codec` reflect the hidden names, makes Pillow's own `_getdecoder`/`_getencoder` fail exactly as a build without them would, and leaves `Image.core` restored.
- **`png_with_trns(...)`**: builds PNGs by hand with `struct` and `zlib` (IHDR, optional PLTE, tRNS before or after IDAT, IDAT, IEND, valid CRCs) for every colour type and bit depth of 2.29, including forms Pillow cannot write. It is the generator used by `kiro_trns_probe.py`.

### Exploratory Bug Condition Checking

**Goal**: Surface counterexamples that demonstrate the bug BEFORE implementing the fix. Confirm or refute the root cause analysis. If we refute, we will need to re-hypothesize.

**Test Plan**: Write the Property 1 tests below and run them on the unfixed code. Each is expected to fail for the reason given.

**Test Cases**:
1. **Warning band, fresh process** (2.9). Set `Image.MAX_IMAGE_PIXELS = 1_000`. For each filter state in `default`, `always`, `ignore` and `error`, set the filter for `DecompressionBombWarning` and prepare a 40×40 PNG (warning band) and a 50×50 PNG (error band). Assert `image_too_large` in every case, that stderr contains no `DecompressionBombWarning` and no other output, and that `warnings.filters` (as set by the test), M (1,000) and `LOAD_TRUNCATED_IMAGES` are unchanged. On unfixed code this fails: `default`, `always` and `ignore` print `ok`, and stderr contains the warning.
2. **Warning band, in process, all formats** (2.1, 2.9). With `mock.patch.object(Image, "MAX_IMAGE_PIXELS", 1_000)` and `catch_warnings(record=True)` plus `simplefilter("always")`, prepare 40×40 JPEG, PNG, lossy WebP and lossless WebP. Assert `image_too_large` and no recorded `DecompressionBombWarning`. On unfixed code: prepared, and the warning is recorded.
3. **Invalid M** (2.4, 2.12). Use a 40×40 PNG with `LOAD_TRUNCATED_IMAGES` false and M set to each of: `1000.0`, NaN, +inf, -inf, `True`, `False`, `Count(1000)` (an `int` subclass), `0`, `-5`, `"1000"`, `object()` and `[1000]`. Assert `image_settings_unsafe` with exactly the 2.28 message, and that no plugin constructor ran (patch `PngImageFile.__init__` to raise `AssertionError`). On unfixed code: prepared, `image_too_large` or `image_decode_failed`.
4. **Missing capabilities** (2.13, Decision 2). Each case asserts `image_support_unavailable` with exactly the 2.28 message, and that no plugin was constructed:
   - JPEG input with `CoreProxy` hiding `jpeg_decoder`.
   - PNG input with `CoreProxy` hiding `zip_decoder`.
   - JPEG, PNG and WebP inputs with `CoreProxy` hiding `zip_encoder`.
   - WebP input with the import of `PIL._webp` failing as `ModuleNotFoundError` (patch `builtins.__import__` for that one name, with `PIL._webp` removed from `sys.modules` inside the patch and restored afterwards).
   - WebP input with the import failing as a plain `ImportError`: (a) under `catch_warnings(record=True)` and `simplefilter("always")`, assert one recorded `UserWarning` from Pillow and the error; (b) in a fresh subprocess with `-W error::UserWarning`, assert the error, no traceback, and that the subprocess's `warnings.filters` is unchanged.
   - A capability check that raises `RuntimeError` (a `CoreProxy` whose `__getattr__` raises it).
   On unfixed code: `image_decode_failed` in every case (from `Image.open`, `load()` or the PNG `save`), never `image_support_unavailable`. This is inferred from the probe failures and the SDK's broad handlers, not run against the SDK.
5. **Version gate** (2.19). Patch `PIL.__version__` to each of: `12.3.0`, `13.0.0rc1`, `13.0.0b1`, `13.0.0a1`, `13.0.0.dev0`, `13.1.0rc1`, `13.2.0b1`, `13.1.0.dev0`, `14.0.0.dev0`, `14.0.0rc1`, `14.0.0`, `13.0.0-1`, `13.0.0post1`, `v13.0.0`, `0!13.0.0`, `" 13.0.0"`, `""`, `"not-a-version"`, `None` and the int `13`. Assert `image_support_unavailable`. On unfixed code: `13.0.0rc1`, `13.0.0b1`, `13.0.0a1`, `13.0.0.dev0`, `13.1.0rc1`, `13.2.0b1`, `13.1.0.dev0`, `14.0.0.dev0`, `14.0.0rc1`, `14.0.0`, `13.0.0-1` and `13.0.0post1` are prepared. `v13.0.0`, `" 13.0.0"` and `0!13.0.0` already fail the unfixed `re.match` (read from the code, not run).
6. **`alpha_composited` from pixels** (2.16, 2.17). Assert `False` for an opaque RGBA PNG, a palette PNG with an unused tRNS entry (int and bytes forms), an opaque LA PNG, and a PNG with an unmatched 8-bit RGB colour key. On unfixed code: `True`.
7. **Unaccepted tRNS forms** (2.29). With `png_with_trns`, and `PngImageFile.load` patched to raise `AssertionError`, assert `image_decode_failed` for: grey 2 and 4 with a matched key; grey 16 with keys 5, 1000 and 1280; RGB 16 with keys (5, 6, 7), (1000, 2000, 3000) and (1280, 1536, 1792); grey 1 key 2; grey 8 key 261; RGB 8 key (261, 6, 7); grey 8 tRNS of length 4; duplicate tRNS; tRNS after IDAT (grey 8 and palette 8); palette tRNS before PLTE; palette tRNS longer than PLTE; colour types 4 and 6 with tRNS. On unfixed code: prepared (wrong pixels or none composited, `alpha_composited = True`). Grey 8 tRNS of length 1 is not in this list: Pillow already raises "Truncated tRNS chunk", and both F and F' give `image_decode_failed`.
7b. **Structural defects that F prepares** (`C_STRUCT`, 1.26, 2.29). With hand-built PNGs, and `PngImageFile.load` patched to raise `AssertionError`, assert `image_decode_failed` with its fixed message for every probe case marked as a compatibility change in the Verification Record:
   - missing IEND (no bytes after the last IDAT), IEND replaced by a partial header of 1, 4, 8 and 11 bytes, a truncated header after IDAT, and an IEND whose length runs past the data (with fewer than 12 bytes present, and with 12 and 40 bytes present);
   - an IEND of declared length 1 and of length 3 within the data, with a valid CRC, with an invalid CRC, and followed by other bytes (correction 1);
   - chunk types `tE1t` (before and after IDAT) and `tE\x00t` (after IDAT);
   - IHDR not first, a duplicate IHDR, and an IHDR of length 14;
   - a duplicate PLTE, a PLTE after IDAT (palette, and RGB), and a PLTE after tRNS (palette, and RGB);
   - palette PLTE lengths 7 and 0;
   - truecolour PLTEs in colour types 2 and 6 at bit depths 8 and 16: length 0, length 7, and 257 entries;
   - palette PLTE with 2^depth + 1 entries at bit depths 1, 2 and 4 (3, 5 and 17 entries), and 4 entries at bit depth 1;
   - a PLTE in colour types 0 and 4, at bit depths 8 and 16;
   - palette tRNS longer than PLTE, a duplicate tRNS, and a tRNS after IDAT.

   On unfixed code, every one of these was prepared (probes `kiro_png_struct_probe.py`, `kiro_png_struct_probe3.py` and `kiro_png_struct_probe4.py`).
8. **Strict `PreparedImage` validation** (2.20). Build PNGs without Pillow, with the `png()` helper in test_images.py, each with a matching size and digest: bit depth 16; colour types 0, 3, 4 and 6; compression 1; filter 1; added `tEXt`, `iCCP`, `eXIf`, `PLTE` and `zTXt`; a duplicate IHDR; no IDAT; no IEND; two IEND; bytes after IEND; an IEND with a non-zero length and a valid CRC; an IEND with a bad CRC; a corrupt CRC in each other chunk; and a chunk length beyond the data. Assert `ValidationError` for each. On unfixed code: each is accepted.
9. **Fixed `PreparedImage` messages** (2.21). For each failure category in case 8, plus a size mismatch (4×3 data with a 7×9 rendition) and a digest mismatch, read `errors(include_input=False, include_url=False)`. Assert that each `msg` equals `"Value error, " +` one of the seven fixed messages, and that `str(error)` without its "For further information visit" URL line contains none of `4x3`, `7x9`, the dimensions as standalone numbers (for example `\b7\b` or `\b9\b`), the digest or its first 16 characters, chunk type names, or CRC hex values. The URL line must be removed because it carries Pydantic's version (`2.14` in this venv, from the probe). On unfixed code: the size message contains `4x3` and `7x9`.
10. **Fixed environment messages** (2.28). For each cause of `image_support_unavailable` (missing Pillow in a subprocess, an out-of-range version, a pre-release, a non-canonical version, each missing capability of case 4) and of `image_settings_unsafe` (truncated with a valid M; each invalid M with truncated false), assert `str(error) == ` the fixed text. Exact equality proves that nothing was interpolated. Also assert that the support message contains `>=13.0.0,<14.0.0` and `shapein3d-sdk[images]`. Do not use substring-absence checks for values that occur in the fixed text, such as `0`, `13.0.0` or `14.0.0`. On unfixed code: the old messages fail the equality.
11. **WebP size cross-check** (2.26). Patch `images_module._webp_canvas_size` to return `(w + 1, h)` for a valid lossless WebP that is within the limits. Assert `image_decode_failed`. On unfixed code: prepared.
12. **SDK logic outside handlers** (2.27). Patch, one at a time, `_header_problem`, `_size_problem`, `_pillow_bomb_problem`, `_png_structure_scan`, `_png_problem` and `_valid_orientation` (once they exist) to raise `RuntimeError("sdk-bug")`. Assert that `RuntimeError` propagates from `prepare_image`. On unfixed code: `image_decode_failed` for `_header_problem` and `_size_problem`.

**Expected Counterexamples**:
- `prepare_image` returns a 40×40 `PreparedImage` under `default`, `always` and `ignore` with M = 1,000, and a `DecompressionBombWarning` reaches stderr.
- An invalid M gives a prepared image, `image_too_large` or `image_decode_failed`, and never `image_settings_unsafe`.
- A missing zlib encoder gives `image_decode_failed` at save; a missing WebP module gives `image_decode_failed`.
- `13.0.0rc1` and `14.0.0` are accepted. An opaque RGBA image gives `alpha_composited = True`. A 16-bit grey colour key is ignored while `alpha_composited = True`. An RGBA policy-claimed PNG is accepted. The size message contains `4x3`.
- Possible causes, all of which the exploration should confirm: `Image.open` runs the bomb check (root cause 1), M is never read (2), there is no capability check (3), prefix-only version parsing (4), the metadata-based flag (5), Pillow's tRNS handling (6), the header-only PNG check (7), broad handlers (8).

### Fix Checking

**Goal**: Verify that for all inputs where the bug condition holds, the fixed function produces the expected behavior.

**Pseudocode:**
```
FOR ALL X WHERE isBugCondition(X) DO
  result := prepare_image_fixed(X)        // or PreparedImage_fixed(X) for C_L6
  ASSERT expectedBehavior(X, result)
END FOR

FUNCTION expectedBehavior(X, result)
  IF C_Q2(X) OR C_L3(X) THEN RETURN raises(result, image_support_unavailable) AND noDecoderConstructed
                                    AND coreAndFeaturesUnchanged
  IF C_Q1(X)            THEN RETURN raises(result, image_settings_unsafe) AND noDecoderConstructed
  IF C_H1(X)            THEN RETURN raises(result, image_too_large)
                                    AND noDecompressionBombWarningEmitted
                                    AND globalsUnchanged
  IF C_TRNS(X)          THEN RETURN raises(result, image_decode_failed) AND loadNotCalled
  IF C_WEBP_SIZE(X)     THEN RETURN raises(result, image_decode_failed)
  IF C_L5(X)            THEN RETURN propagates(result, the SDK-logic exception)
  IF C_L1(X)            THEN RETURN result.rendition.alpha_composited = False
                                    AND result.data = F(X).data
  IF C_L6(X)            THEN RETURN raisesValidationError(result) AND fixedMessage(result)
  IF C_MSG(X)           THEN RETURN str(result) = FIXED_MESSAGE[result.code]
END FUNCTION
// Every IntelligenceError: __cause__ is None AND __context__ is None.
```

### Preservation Checking

**Goal**: Verify that for all inputs where the bug condition does NOT hold, the fixed function produces the same result as the original function.

**Pseudocode:**
```
FOR ALL X WHERE NOT isBugCondition(X) DO
  ASSERT prepare_image_original(X) = prepare_image_fixed(X)
         // same PNG bytes and rendition, or same IntelligenceError code and message, or TypeError
END FOR
```

**Testing Approach**: Property-based testing is recommended for preservation checking because:
- It generates many test cases automatically across the input domain
- It catches edge cases that manual unit tests might miss
- It provides strong guarantees that behavior is unchanged for all non-buggy inputs

**Test Plan**: Before writing the fix, record on UNFIXED code the outputs (SHA-256 of the PNG bytes, the rendition and the error code) for a seeded corpus of non-bug inputs, and commit the expectations as literal values in the test. The corpus is JPEG, PNG and WebP in every mode the tests already build, with orientations 1–8, metadata, transparency in accepted forms with at least one alpha below 255, multi-frame files, mismatched media types, corrupt and truncated data, and over-limit data. Use M unchanged, M = `None`, and M = a valid int at or above P. Then assert the same values after the fix. The PNG digests depend on the Pillow and zlib versions (3.10), so the test pins them only when `PIL.__version__ == "13.0.0"` and otherwise compares a fresh F' output with Pillow's decoded pixels.

**Test Cases**:
1. **Byte-identical renditions**: for seeded random RGB, RGBA (with some alpha below 255), L, LA, P, `1` and I;16 (without tRNS) images and random orientations, the fixed SDK gives the same PNG digest and rendition as recorded on the unfixed code (3.9, 3.10). Every output passes the strict `PreparedImage` validation (3.10).
2. **Accepted tRNS forms** (2.16, 2.29): with `png_with_trns`, for grey 1 (keys 0 and 1), grey 8 (key 5), RGB 8 (key (5, 6, 7)) and palette 1, 2, 4 and 8 (int form with one transparent entry, bytes form with alpha 64, and a short table [0, 64]), each matched and unmatched: the decoded alpha of every pixel equals the alpha computed from the raw samples, opaque pixels keep the RGB they have without tRNS, `alpha_composited` is `True` exactly when some pixel is below 255, and the result equals F's. Also an Adam7-interlaced grey 8 image with key 5 (probe: applied correctly). The existing `TransparencyTests` (test_prepare.py ~917–1020) pass unchanged.
3. **Non-bug M values**: M = `None`, M = P exactly, M = 10**12, and M = the default, with images within and above `ImageLimits`, under every filter state. Results equal those recorded on the unfixed code (2.5, 2.6, 3.3). The 40×40 PNG with M = 1,600 is prepared.
4. **Error band and above limits**: an error-band PNG under every filter state, and `png_header_only(20_000, 20_000)` with M = `None` and M = 10**12, give `image_too_large` (3.3).
4b. **Tolerated structure** (1.26, 2.29): these inputs give the same result as F (probes):
   - bytes after an empty IEND (garbage, and a valid-looking chunk);
   - an empty input IEND with a bad CRC (the IEND CRC is not checked);
   - a bad CRC in IDAT, and a bad CRC in an ancillary chunk after IDAT;
   - consecutive split IDAT chunks;
   - a truecolour image (colour type 2 or 6) with a suggested PLTE before IDAT: 1, 2, 255 and 256 entries at bit depths 8 and 16;
   - palette images with exactly 2^depth PLTE entries at bit depths 1, 2, 4 and 8 (2, 4, 16 and 256 entries), with pixel indices inside the palette;
   - colour types 0, 2, 4 and 6 without PLTE at bit depths 8 and 16, and colour type 3 with PLTE.

   These still give `image_decode_failed` as before: a bad CRC in an ancillary chunk before IDAT, IDAT chunks that are not consecutive, a palette PLTE of 257 entries at bit depth 8, a palette image without PLTE (bit depths 1, 2, 4 and 8; Pillow constructs and loads it, but F already rejects it), no IDAT, and a length above 2³¹−1. An IHDR with the invalid colour type 5, with or without PLTE, also keeps `image_decode_failed`, because Pillow rejects the IHDR; this case is kept only to show that. A two-frame APNG still gives `image_multi_frame`, and so does an APNG that also has a structural defect, because the verdict is applied after the header checks.
5. **Order of checks**: the existing InputVerification, Format and Limit tests pass unchanged. This covers `max_bytes` before hashing, the WebP canvas check after the Pillow and settings checks and before any plugin is constructed, multi-frame before format mismatch, and GIF/BMP/TIFF/JPEG 2000/FlashPix never reaching their decoders (3.4–3.7). An APNG with an unaccepted tRNS form still gives `image_multi_frame`. Order regression tests (2.4, 3.7) are in test_intelligence_prepare_image.py, class `ImageSpecificChecksComeLastTests` (names read from the file):
   - `test_an_invalid_max_image_pixels_beats_the_webp_canvas_check`: oversized and unreadable WebP inputs with each invalid M give `image_settings_unsafe`, with no plugin constructed and no WebP decoder built.
   - `test_a_webp_canvas_check_still_runs_when_the_settings_are_valid`: the same inputs with valid settings (default, `None`, a large int) still give `image_too_large` or `image_decode_failed`, with no plugin and no decoder.
   - `test_a_valid_webp_still_prepares_with_every_valid_setting`.
   - `test_a_missing_capability_beats_an_invalid_setting_and_an_oversized_canvas`: a missing capability wins over invalid settings, which win over an oversized canvas or an unreadable header.
   - `test_truncated_image_loading_beats_an_invalid_setting_and_an_oversized_canvas`: `LOAD_TRUNCATED_IMAGES` true wins over the canvas check.
   - `test_other_formats_report_an_invalid_setting_before_their_size`: the PNG and JPEG analogues.
   - `test_checks_that_need_no_pillow_still_come_first`: media type, integrity, verification metadata and `max_bytes` (also before hashing) still precede the settings checks.
   - `test_the_canvas_reader_is_not_called_before_the_global_checks`: `_webp_canvas_size` is not called when the settings or capabilities fail.
   - `test_the_order_of_the_checks`: a mock-based call-order test of `_import_pillow`, `_capabilities_present`, `_valid_max_image_pixels`, `_webp_canvas_size` and `_detected_format`.
   - Subprocess test `OptionalDependencyTests.test_a_webp_without_pillow_is_unavailable_whatever_its_header_says`: a WebP with no Pillow gives `image_support_unavailable` whatever its header says.
6. **Three decoders only** (3.5): replaces `test_only_the_three_decoders_are_offered_the_data`; see Unit Tests.
7. **Orientation** (2.18, 3.9): the eight orientations in PNG, JPEG and WebP, invalid values, XMP, and RATIONAL and SRATIONAL 6/1. The probe showed that Pillow returns `IFDRational(6.0)`, which equals 6 although `type(value) is int` is false, and that `ImageOps.exif_transpose` rotates such an image to 2×3. Assert orientation 1, unrotated pixels and size 3×2.
8. **Unrelated capabilities** (2.14): with `CoreProxy`, JPEG input is prepared with `zip_decoder` hidden and with the WebP module unavailable; PNG input with `jpeg_decoder` hidden and with the WebP module unavailable; WebP input with `jpeg_decoder` hidden and with `zip_decoder` hidden; every format with `jpeg_encoder` hidden. Results equal those with every capability present. Probe: each of these pipelines succeeded.
9. **Globals unchanged** (2.10): the existing global-state test, extended with M lowered to 1,000 and warning-band JPEG, PNG and WebP images. Assert that `MAX_IMAGE_PIXELS` (1,000 inside the patch, and the default 89,478,485 after it), `LOAD_TRUNCATED_IMAGES`, `warnings.filters`, `showwarning`, `formatwarning`, `sys.stderr` and `Image.core` (identity) are unchanged.

### Unit Tests

- `_pillow_version_supported`: the 2.19 list, plus `13.0.0.post1`, `13.0.0+build.1`, `13`, `13.0` and `13.1.0.1` (accepted), and `13.0.0-rc1`, `13.0.0c1`, `13.0.0RC1`, `13.0.0-1`, `13.0.0post1`, `13.0.0-post1`, `13.0.0.post`, `v13.0.0`, `" 13.0.0"`, `"13.0.0\n"`, `013.0.0`, `13.00.0`, `1!13.0.0`, `0!13.0.0`, `13.0.0.post1.dev0`, Arabic-Indic digits, `b"13.0.0"` and the int `13` (rejected). The string `"13"` is accepted. Probe 2 ran the prototype on 39 values, and each gave the result listed here. `13.1.0.1`, `13.0.0+build.1`, `13.0.0RC1`, `13.0.0-post1` and `13.0.0.post` were not in the probe; their results follow from the grammar (the probe used `13.0.0.1` and `13.0.0+local.1`).
- `_pillow_bomb_problem`: `None` M; P = M; P = M + 1; zero-width sizes, using `max(1, ·)`; invalid size shapes, which return `None`.
- `_capabilities_present`: each format requires exactly its decoder and the zlib encoder; a non-`True` result (for example a truthy string) gives `False`; an exception gives `False`; `MemoryError` propagates; `Image.core` is the same object afterwards.
- `_png_structure_scan`: one test per rule of the 2.29 scanner list, each returning `None`:
  - fewer than 12 bytes left before IEND (IEND replaced by a partial header of 1, 4, 8 and 11 bytes), a missing IEND (no bytes after the last IDAT), and data that ends right after the signature;
  - a length above 2³¹−1, and a length past the data, both before and after IDAT;
  - an IEND whose length runs past the data, with fewer than 12 bytes present (terminal check) and with 12 or more present (length check);
  - an IEND of declared length 1 and of length 3 within the data, with a valid CRC, with an invalid CRC, and followed by other bytes;
  - a chunk type with a digit, a NUL or an underscore;
  - IHDR not first, a duplicate IHDR, an IHDR length other than 13, and a bad CRC in IHDR, PLTE or tRNS;
  - each PLTE rule: duplicate; after IDAT; after tRNS; in colour types 0 and 4; in the invalid colour type 5; length 0, 7 and 771 (257 entries) in colour types 2, 3 and 6; 2^depth + 1 entries at palette bit depths 1, 2 and 4 (3, 5 and 17), and 4 entries at bit depth 1;
  - a palette image without PLTE at bit depths 1, 2, 4 and 8, no IDAT, a duplicate tRNS, a tRNS after IDAT, and a tRNS of length 257.

  Accepted cases, each returning a `_PngScan`:
  - bytes after an empty IEND (garbage, and a valid-looking chunk), which are never read: a test appends a chunk whose length runs past the end and still gets acceptance;
  - an empty IEND with a bad CRC;
  - a bad CRC in IDAT or in an ancillary chunk;
  - a truecolour image (colour type 2 or 6) with a suggested PLTE of 1, 255 and 256 entries at bit depths 8 and 16;
  - the bit-depth rule applies only to colour type 3 (scanner logic, not Pillow evidence): `_png_structure_scan` is called directly on synthetic bytes whose IHDR has colour type 2 or 6 with a bit depth below 8 and a PLTE of more than 2^depth entries (for example bit depth 1 with 4 entries), and the test asserts that the PLTE is not rejected. Such IHDRs are invalid PNG and Pillow rejects them. The test pins the SDK's own rule, because at the valid depths 8 and 16 no input can tell the rule's presence from its absence;
  - palette images with exactly 2^depth entries at bit depths 1, 2, 4 and 8;
  - split IDAT chunks;
  - a two-frame APNG.

  It also checks the returned fields and, through the counts returned by `_png_structure_walk` (item 9b, "Counters"), the counting convention: complete headers examined ≤ ⌊(len − 8) / 12⌋, loop entries ≤ ⌊(len − 8) / 12⌋ + 1, and loop entries = complete headers examined + 1 exactly on terminal-check rejections. The exhaustive truncation test truncates a small valid PNG at every length from 8 to `len(data) − 1` and at every byte offset of its last chunk, and asserts rejection and the bounds for each.
- `_trns_accepted`: every row of the 2.29 table, including keys at the range limit (grey 1 key 1, grey 8 key 255, RGB 8 key 255) and one above it.
- The `PreparedImage` walker: each 2.20 rule individually; multiple IDAT chunks accepted; interlace 1 accepted; an empty IEND required; a valid policy PNG accepted.
- **Three decoders only** (replaces test_prepare.py ~341–351, Decision 1): patch `Image.open` and `Image.init` to raise `AssertionError`, and wrap the `__init__` of `PngImageFile`, `JpegImageFile` and `WebPImageFile` to record calls. Preparing JPEG, PNG and WebP constructs exactly one plugin of the detected format. Keep the existing GIF, BMP, TIFF, JPEG 2000 and FlashPix tests.
- **Size mismatch** (replaces `test_the_size_must_match_the_png_header`, test_images.py ~260–267, Decision 1): still rejects 4×3 data with a 7×9 rendition, and asserts `MSG_SIZE` exactly and the absence of the dimensions.
- **First chunk** (replaces `test_the_first_chunk_must_be_ihdr`, test_images.py ~298–307, Decision 1): still rejects data whose first chunk is not IHDR, and asserts `MSG_LAYOUT` exactly and the absence of chunk type names.
- **WebP adversarial coverage** (2.25). For VP8 scale bits, the probe showed that the SDK and Pillow both report 37×21 after the top two bits of each dimension are set. Also test: an unknown first fourcc (`VP8Y`), `ALPH` or `ICCP` as the first chunk, and a VP8L signature byte other than 0x2F give `image_decode_failed`, with `WebPImagePlugin._webp.WebPAnimDecoder` patched to raise `AssertionError` and asserted not called. An incorrect RIFF size and a VP8X canvas larger or smaller than the frame never yield a result above `ImageLimits`; the probe showed that Pillow raises `OSError` ("could not create decoder object") for both canvas cases, which becomes `image_decode_failed`.
- Static tests (2.11, 2.13):
  - Forbid `Assign`, `AugAssign`, `AnnAssign` and `Delete` targets that are attributes named `MAX_IMAGE_PIXELS`, `LOAD_TRUNCATED_IMAGES`, `WARN_POSSIBLE_FORMATS` or `core`, and any target that is an attribute of an expression ending in `.core` or `.features`.
  - Forbid calls to `setattr` and `delattr`, whether as names or as attributes.
  - Keep the existing bans on `catch_warnings`, `simplefilter`, `filterwarnings`, `resetwarnings`, `showwarning`, `formatwarning`, `captureWarnings`, `filters`, and on importing `warnings` or `logging`.
  - Remove `assertNotIn("MAX_IMAGE_PIXELS", self.names())` (test_prepare.py ~751) and the attribute/name ban in test_images.py ~145–152. Keep that test's subprocess check that `ImageLimits` ignores the runtime global (~154–169).
  - Add: no attribute named `open` is referenced on any object in images.py (H1 regression).
  - Add: no `try` body with `except Exception` calls `_header_problem`, `_size_problem`, `_pillow_bomb_problem`, `_png_problem`, `_trns_accepted`, `_png_structure_scan`, `_png_structure_walk` or `_valid_orientation`, or refers to `_TRANSPOSE_BY_ORIENTATION` or `_TRNS_ALLOWED` (2.27).
  - Add (no IDAT copies): inside `_png_structure_walk` and `_png_structure_scan`, every subscript of the input bytes is either a slice of exactly 4 bytes (the chunk type) or a slice of the `memoryview`. Data is read only through `struct.unpack_from`. Checked by AST: no `Subscript` on the data name other than `[pos + 4 : pos + 8]`, and no call to `bytes(...)`, `bytearray(...)` or `.tobytes()` in the function. The `tracemalloc` resource test is the behavioural check.
  - Keep `test_every_broad_handler_lets_memory_errors_through` and the bare/BaseException ban.

### Property-Based Tests

- **Fix checking, H1**: for seeded random (format, width, height, M) with M in [1, 5,000] and P in (M, 2M], and every filter state run in one subprocess, the result is `image_too_large` with no warning. Use the same generator for P > 2M.
- **Fix checking, Q1**: for seeded random invalid M drawn from floats (finite, NaN, ±inf), booleans, int-subclass instances, non-positive ints, strings, bytes, lists and `None`-like sentinels, the result is `image_settings_unsafe` and no plugin is constructed.
- **Fix checking, tRNS**: for seeded random (colour type, bit depth) pairs outside `_TRNS_ALLOWED` and random keys, and for random out-of-range keys within it, the result is `image_decode_failed` without `load()`. For random keys and pixels within accepted forms, the decoded alpha of every pixel equals the alpha computed from the raw samples.
- **Scanner robustness**: for seeded random byte strings that start with the PNG signature, random chunk sequences (random types, lengths and orders, including lengths near 2³¹−1 and past the end), and random truncations of valid PNGs, `_png_structure_scan` never raises and returns `None` or a `_PngScan`. Every truncation of a valid PNG to a shorter length returns `None` (an IEND cut to fewer than 12 bytes fails the terminal check). From `_png_structure_walk`, complete headers examined never exceed ⌊(len − 8) / 12⌋, loop entries never exceed ⌊(len − 8) / 12⌋ + 1, and loop entries = complete headers examined + 1 exactly when the rejection comes from the terminal check (prototype: 5,000 seeded inputs and every truncation of two small PNGs, no violation). A `memoryview` over a read-only `bytes` object means no write is possible. Reads past the end would raise from `unpack_from`, so "never raises" also shows that it never reads past the data.
- **Scanner resources**: scanning a 25 MiB single-IDAT PNG and a 25 MiB many-chunk PNG under `tracemalloc` allocates less than 64 KiB of extra memory (corrected prototype: 665 bytes for both).
- **Fix checking, L6**: start from a valid `png()` and apply one seeded random mutation (flip a CRC byte, change the IHDR depth or colour type, insert a random ancillary chunk with a valid CRC, duplicate a chunk, give IEND a body with a valid CRC, append random bytes, truncate at a random offset). `PreparedImage` rejects every mutation with one of the seven fixed messages. Mutations that leave the bytes unchanged are skipped.
- **Preservation**: for seeded random images and P <= M (or M = `None`), compare F' outputs with the expectations recorded on F (see Preservation Checking). For seeded random transparent images in accepted forms with at least one alpha below 255, `alpha_composited` stays `True` and the digest is unchanged.
- **Preservation, PreparedImage**: every `prepare_image` output, and every `png()` built with random sizes from 1 to 64, passes validation.

### Integration Tests

- A full `prepare_image` flow in a fresh process with M = 1,000 and each filter state (test case 1), plus a successful 30×30 image (P = 900 <= M) in the same process, to show that a lowered M does not break valid images.
- The WebP warning-as-error capability case in a fresh process (exploration case 4).
- The existing `OptionalDependencyTests`: the SDK imports without Pillow; preparation without Pillow raises the new `image_support_unavailable` message, which still contains `shapein3d-sdk[images]`; Pillow is imported lazily.
- The full suite (`python -m unittest discover` from `packages/shapein3d-sdk`, as the existing tests are `unittest` based) re-run before the fix to re-verify the reported baseline of 2,035 tests (3.15), and after the fix.

### Tests replaced or changed

| Test | Location | Reason |
|---|---|---|
| `test_a_pillow_bomb_warning_is_left_to_the_process_filters` | test_prepare.py ~559–571 | 1.6; replaced by exploration case 2 |
| `test_bomb_handling_in_a_fresh_process` | test_prepare.py ~572–616 | 1.7; replaced by exploration case 1 |
| `test_global_settings_and_warning_state_are_unchanged` | test_prepare.py ~666–715 | 1.8; extended per preservation case 9 |
| `test_the_module_never_assigns_pillow_globals` | test_prepare.py ~738–751 | 1.9; per 2.11 |
| `test_the_bound_does_not_read_pillows_mutable_global` | test_images.py ~145–169 | 1.9; static part removed, subprocess part kept |
| `test_an_old_pillow_is_treated_as_missing` | test_prepare.py ~653–665 | 1.14; `14.0.0.dev0` moves to the rejected list |
| `test_an_opaque_image_with_an_alpha_channel_is_still_composited` | test_prepare.py ~1008–1013 | 1.12; now asserts `False` and the same pixels |
| `test_only_the_three_decoders_are_offered_the_data` | test_prepare.py ~341–351 | 3.15 (Decision 1); behavioural replacement under Unit Tests |
| `test_the_size_must_match_the_png_header` | test_images.py ~260–267 | 3.15 (Decision 1); fixed message, same rejection |
| `test_the_first_chunk_must_be_ihdr` | test_images.py ~298–307 | 3.15 (Decision 1); fixed message, same rejection |

No existing test uses a tRNS form that 2.29 rejects: a search found tRNS only in palette and 8-bit RGB PNGs written by Pillow (`TransparencyTests`). Pillow writes palette PNGs at bit depth 1, 2, 4 or 8 depending on the colour count, and all four are accepted.

## Open Risks and Unverified Items

All five earlier design-review conflicts are resolved by the user's decisions (Decision 1: 3.15; Decision 2: 2.13, 2.14; Decision 3: 2.29; Decision 4: 2.19; Decision 5: 2.20).

The three further design decisions are approved: the SDK input scanner as the source of truth, with `source.info` as a cross-check; the rejection of palette tRNS before PLTE and longer than the palette; and the exact `image_support_unavailable` text. The scanner decisions are also approved: strict up to IEND with bytes after IEND ignored (Q1 = A); CRCs of IHDR, PLTE and tRNS only (Q2 = A); and a linear bound without a chunk-count cap (Q3 = A). Two later scanner corrections are decided by the user: correction 1 rejects an input IEND with a non-zero declared length, without checking its CRC; correction 2 sets the PLTE rules by colour type (table in item 9b). A final correction makes the PLTE optional with 1–256 entries in colour type 6, as the PNG specification allows, instead of forbidden. The iteration bound now uses the explicit counting convention of "Scanner complexity and resource limits".

**Behavioural differences outside the bug condition (intended):**
- A WebP upload with no Pillow installed now gives `image_support_unavailable` instead of the `image_too_large` / `image_decode_failed` from the header check, because the check moved after the Pillow gate (2.4, 3.7).
- A WebP with an oversized or unreadable canvas gives `image_settings_unsafe` when `LOAD_TRUNCATED_IMAGES` is true or `MAX_IMAGE_PIXELS` is invalid, where F gave `image_too_large` / `image_decode_failed` (2.4, 3.7).
- The SDK no longer causes `Image.open` to call `Image.init()`, which imports every Pillow plugin. Read from Image.py ~3683–3684; not probed.
- `Image.open` used to emit a "WEBP support not installed" `UserWarning` for WebP data when libwebp is missing. Direct construction emits none. The selected-format case falls under Q2. The mismatched-format case still gives `image_decode_failed`, now without the warning.
- PNGs with tRNS in a rejected form, previously prepared with wrong or missing compositing, now give `image_decode_failed` (2.29, 3.9).
- PNGs with the structural defects of 1.26 that F prepares now give `image_decode_failed` (2.29, 3.9). They fall into the 15 structural categories of the 3.9 list (the sixteenth category is the tRNS forms outside the allow-list). In the Verification Record they are the 22 cases marked "yes" in the first structural table (the earlier 21 plus case 21, the non-empty IEND) and the 18 cases marked "yes" in the second structural table. Three cases of the second table repeat inputs of the first byte for byte (a3 = 21, a6 = 26, e0 = 02), so those two tables hold 37 distinct inputs marked "yes". The PLTE-presence table adds 4 "yes" cases, 2 of them new inputs (colour types 0 and 4 at bit depth 16), and the truecolour PLTE table adds 12, 11 of them new inputs (t2-8-257 repeats d2). All four tables together hold 50 distinct inputs marked "yes" (counted by SHA-256 in `kiro_png_struct_probe4.py`).
- **Colour type 6 with a PLTE.** A suggested palette of 1–256 entries is allowed, as the PNG specification allows. Pillow 13.0.0 decodes such files and F prepares them (probe c6a, c6c, m6-8-with, m6-16-with, t6-*-1, t6-*-255, t6-*-256), and F' keeps preparing them, so they are not a compatibility change. A colour type 6 PLTE of length 0, of length 7 or of 257 entries is rejected by the general length rule; F prepares those files, so they are a compatibility change in the PLTE-length category (probe t6-8-len0, t6-8-len7, t6-8-257 and the same at depth 16).
- **Non-empty input IEND** (correction 1). Pillow ignores the IEND length and F prepares such files (probe 21, a2–a4, a7). They now fail. The IEND CRC is still not checked, so an empty IEND with a bad CRC is still prepared (probe a5).

**Unverified or only simulated:**
- Missing capabilities were simulated with a proxy for `Image.core` and a patched import of `PIL._webp`. No real Pillow build lacking a decoder, an encoder or libwebp was examined.
- The `check_module` warning path was triggered only by the simulated `ImportError`; a real broken libwebp was not tested.
- The tRNS allow-list holds only for Pillow 13.0.0 (wheel in the project venv, Python 3.12.10). Other builds and versions were not probed.
- Interlaced images with tRNS were probed for grey 1, grey 8, RGB 8 and palette 1, 2 and 8 (11×9, Adam7), all correct. Palette 4 interlaced was not probed; it is accepted on the strength of the non-interlaced palette 4 result and the other interlaced palette results.
- Peak memory of the whole preparation was not measured, and the README figures will be labelled as estimates. The scanner's own memory (665–674 bytes extra) and time (0.753–0.814 s worst case at 25 MiB) were measured with the corrected prototype on one machine. The corrected prototype runs the cheap checks before each CRC, as the design does.
- The structural rules beyond what was explicitly listed in the scanner decisions were chosen from the PNG specification and are recorded for the reviewer: chunk types must be four ASCII letters (Pillow also accepts digits and underscores); PLTE is forbidden in colour types 0 and 4; a palette may not have more entries than its bit depth can index; PLTE may not follow tRNS. Each changes behaviour for inputs that Pillow tolerates today (1.26, 3.9). One further rule was decided by the user: a non-empty input IEND is rejected (the specification requires IEND to be empty, so this matches it, but Pillow tolerates the violation). The PLTE rules for colour types 2 and 6 (optional, 1–256 entries) follow the specification. A PLTE in an invalid colour type (not 0, 2, 3, 4 or 6) is rejected fail-closed; Pillow already rejects such IHDRs, so this changes no result (probe d6, kept only to show that Pillow rejects them).
- The absence of the bit-depth rule for colour types 2 and 6 cannot be observed with valid PNGs (2^depth ≥ 256 at depths 8 and 16). It rests on the pseudocode and on the planned unit test that calls the scanner directly; no probe demonstrates it.
- Why the current SDK rejects a palette image without PLTE, which Pillow 13.0.0 constructs, loads and converts to RGB (probe c3b, m3-8-without, b1c–b8c), was not investigated. Only the verdicts were observed.
- Existing tests were searched only for tRNS. Whether any existing test uses a hand-built PNG that the scanner now rejects is to be checked during implementation (3.15).
- The 2,035-test baseline was not re-run.
- Whether real WebP data can make Pillow's size differ from the SDK canvas. None was found, so 2.26 is tested only by fault injection.
- Behaviour with Pydantic or Python versions other than the venv's (Pydantic 2.14.3, Python 3.12.10).

## Verification Record

**Read in Pillow 13.0.0 sources** (`.venv/Lib/site-packages/PIL/`, approximate lines):
- `Image.py`:
  - `MAX_IMAGE_PIXELS` default `int(1024 * 1024 * 1024 // 4 // 3)` (~85).
  - `_getdecoder` resolving `getattr(core, f"{decoder_name}_decoder")` (~504–527) and `_getencoder` resolving `f"{encoder_name}_encoder"` (~529–552).
  - `convert`: `convert_transparent` for modes `1`, `L`, `I`, `I;16` and `RGB` to `LA`/`RGBA` (~1119–1130); palette alpha for `P` to `RGBA` (~1172–1182); the bytes-transparency warning for P to L, RGB or P (~1130–1138), which the SDK never triggers because it converts such images only to RGBA.
  - `_decompression_bomb_check` (~3577–3598).
  - `Image.open` calling `preinit()` (~3671), `init()` when a format is not registered (~3683–3684), the factory followed by the bomb check (~3692–3694), the exception handling (~3696–3702), and the accept-string warnings (~3726–3731).
  - `crop` calls the check (~1410).
  - `getextrema` copies each band (~1561–1574).
  - `has_transparency_data` (~1712–1730).
  - `save` calls `preinit()` (~2651) and `init()` only for unknown formats (~2689).
  - The module-level `alpha_composite` calls `core.alpha_composite` directly (~3737–3748).
- `ImageFile.py`: `__init__` (~121–179); `__exit__` and `close` (~193–216); the `mmap` condition (~307); the `LOAD_TRUNCATED_IMAGES` reads in `load` (~408–445).
- `JpegImagePlugin.py`: `_accept` (~343–346); `_open` (~356–415); `load_read` (~422–437); `jpeg_factory` (~878–904); `load_djpeg`'s `Image.open` (~503).
- `MpoImagePlugin.py`: `_after_jpeg_open` (~119–140); `seek` with the bomb check (~147–171); `adopt` (~179–199).
- `PngImagePlugin.py`: the mode table with `(16, 0)` mapped to `I;16` (~85); `chunk_tRNS` (~507–536); `_accept` (~776–778); APNG `n_frames` (~833–854); `getexif` loads when there is no EXIF (~1117–1120); `_save` chunk emission (~1352–1578).
- `WebPImagePlugin.py`: the `SUPPORTED` import guard (~11–15); `_accept` (~29–40); `_get_size` with the 14-bit masks (~43–57); `_open` with `error_only=True` before `WebPAnimDecoder` (~66–82).
- `features.py`: the `modules` table with `webp` (~17–24); `check_module` (~27–47); the `codecs` table with `jpg` → `jpeg` and `zlib` → `zip` (~73–79); `check_codec` testing `f"{codec}_encoder" in dir(Image.core)` (~84–99).
- A search of every `PIL/*.py` for `_decompression_bomb_check(` matched only `Image.open`, `Image.crop`, MPO `seek`, TIFF `load_prepare`, WebP `_open` (`error_only`), and plugins the SDK never constructs (BLP, DCX, EPS, GBR, GD, GIF, ICNS, ICO, MIC, Spider, WAL, WMF and the font modules).

**Probed** (scripts in `%TEMP%`, outside the repository, run with the project venv: Pillow 13.0.0, Pydantic 2.14.3, Python 3.12.10; output written to files and read back):

`kiro_probe1.py` and `kiro_probe2.py` (first design draft):
- `check_codec("jpg")`, `check_codec("zlib")` and `check_module("webp")` are all `True`. `Image.core` has `jpeg_decoder`, `jpeg_encoder`, `zip_decoder` and `zip_encoder`. `WebPImagePlugin.SUPPORTED` is `True`.
- Direct construction with M = 1,000 of 40×40 PNG, JPEG, lossless WebP and lossy WebP emitted no warning, and the whole pipeline ran. `Image.open` of the same PNG emitted one `DecompressionBombWarning`. With M = 500, WebP construction raised `DecompressionBombError`, and PNG construction raised nothing.
- With M = 1 set after construction, the pipeline raised nothing and recorded no warnings for PNG, JPEG and WebP.
- A two-frame MPO through `jpeg_factory` gave `MpoImageFile`, `n_frames` 2, `is_animated` true, `tell()` 0, and no warnings, with M = 10.
- Pillow's PNG output from `frombytes` RGB contains only IHDR, IDAT and IEND, with IHDR `08 02 00 00 00`, an empty IEND, valid CRCs and no trailing bytes. 1500×1500 random data gives 104 IDATs. The prototype walker accepted every output and walked 12 MB in 0.036 s.
- The alpha minima listed in Fix Implementation item 9. The unfixed SDK reports `alpha_composited = True` with a white pixel for an I;16 PNG with a matched colour key.
- EXIF orientation typed 5 or 10 with value 6/1 reads as `IFDRational` 6.0: `type is int` is false, it equals 6, and `exif_transpose` gives size 2×3.
- The unfixed `PreparedImage` message for 4×3 data with a 7×9 rendition: `Value error, the PNG is 4x3 but the rendition says 7x9`, followed by a URL containing `2.14`.
- WebP: setting the VP8 scale bits gives 37×21 from both the SDK and Pillow. A VP8X canvas larger or smaller than the frame makes Pillow raise `OSError`. A wrong RIFF size makes Pillow raise `OSError`.
- The prototype version parser's results for 39 strings and values (listed under Unit Tests, with the exceptions noted there).

`kiro_caps_probe.py` (capabilities; `Image.core` replaced by a proxy and restored in `finally`):
- Baseline: JPEG, PNG and WebP pipelines (direct construction, `load`, `convert("RGB")`, `frombytes`, PNG save) all succeeded.
- `zip_encoder` hidden: `check_codec("zlib")` `False`; all three pipelines failed with `OSError: encoder zip not available`.
- `zip_decoder` hidden: `check_codec("zlib")` still `True`; JPEG and WebP succeeded; PNG failed with `OSError: decoder zip not available`.
- `jpeg_decoder` hidden: `check_codec("jpg")` still `True`; PNG and WebP succeeded; JPEG failed with `OSError: decoder jpeg not available`.
- `jpeg_encoder` hidden: `check_codec("jpg")` `False`; all three pipelines succeeded.
- After restoration, `Image.core` was the real module again.
- `PIL._webp` import raising `ImportError`: `check_module("webp")` returned `False` and recorded one `UserWarning` ("simulated DLL load failed") under `always`; returned `False` under `ignore`; raised `UserWarning` under `error`. Raising `ModuleNotFoundError`: `False` with no warning.
- WebP `_accept` with `SUPPORTED = False` returned a truthy string, not `True`.
- tRNS edge cases: palette tRNS longer than PLTE and palette tRNS before PLTE were both applied correctly; grey 8 tRNS of length 4 used the first two bytes; grey 8 tRNS of length 1 raised `ValueError: Truncated tRNS chunk`; grey 1 raw key 2 was stored as 255 and made the 1-valued pixels transparent; an Adam7-interlaced grey 8 image with key 5 got the expected alpha.

`kiro_trns_probe.py` (hand-built PNGs, direct `PngImageFile` construction, alpha of every pixel after `convert("RGBA")` compared with values computed from the raw samples, opaque RGB compared with the same image without tRNS, and alpha checked again after a 90° transpose):

| Colour type, depth | Case | Pillow mode; `info` before `load()` | Observed | Verdict |
|---|---|---|---|---|
| grey 1 | key 0, matched | `1`; 0 | alpha correct | pass |
| grey 1 | key 1, matched | `1`; 255 | alpha correct | pass |
| grey 1 | key 0, unmatched | `1`; 0 | all 255 | pass |
| grey 2 | key 2, matched | `L`; 2 | all 255 (samples scaled to 0, 85, 170, 255) | fail |
| grey 2 | key 2, unmatched | `L`; 2 | all 255 | pass (by coincidence) |
| grey 4 | key 5, matched | `L`; 5 | all 255 (samples scaled) | fail |
| grey 4 | key 5, unmatched | `L`; 5 | all 255 | pass (by coincidence) |
| grey 8 | key 5, matched | `L`; 5 | alpha correct | pass |
| grey 8 | key 5, unmatched | `L`; 5 | all 255 | pass |
| grey 8 | key 261 (spec-invalid) | `L`; 261 | pixels of value 5 transparent | fail |
| grey 16 | key 5 | `I;16`; 5 | alpha correct | pass |
| grey 16 | key 1000 | `I;16`; 1000 | all 255; pixels 1000 opaque | fail |
| grey 16 | key 1280 | `I;16`; 1280 | pixels 0 transparent, pixels 1280 opaque | fail |
| grey 16 | key 7, unmatched | `I;16`; 7 | all 255 | pass (by coincidence) |
| RGB 8 | key (5, 6, 7), matched | `RGB`; (5, 6, 7) | alpha correct | pass |
| RGB 8 | key (9, 9, 9), unmatched | `RGB`; (9, 9, 9) | all 255 | pass |
| RGB 8 | key (261, 6, 7) (spec-invalid) | `RGB`; (261, 6, 7) | pixels (5, 6, 7) transparent | fail |
| RGB 16 | key (5, 6, 7) | `RGB`; (5, 6, 7) | pixels (1280, 1536, 1792) transparent, pixels (5, 6, 7) opaque | fail |
| RGB 16 | key (1000, 2000, 3000) | `RGB`; same | all 255 | fail |
| RGB 16 | key (1280, 1536, 1792) | `RGB`; same | pixels (5, 6, 7) transparent instead | fail |
| RGB 16 | key (7, 7, 7), unmatched | `RGB`; same | all 255 | pass (by coincidence) |
| palette 1, 2, 4, 8 | int form (entry 1 alpha 0), used | `P`; 1 | alpha correct | pass (each depth) |
| palette 1, 2, 4, 8 | int form, unused | `P`; 1 | all 255 | pass (each depth) |
| palette 1, 2, 4, 8 | bytes form (alpha 64), used | `P`; `b"\xff@"` | alpha correct, RGB unchanged | pass (each depth) |
| palette 1, 2, 4, 8 | bytes form, unused | `P`; `b"\xff@"` | all 255 | pass (each depth) |
| palette 1, 2, 4, 8 | short table [0, 64], used | `P`; `b"\x00@"` | alpha correct | pass (each depth) |
| grey 8 | tRNS after IDAT | `L`; absent (present after `load()`) | applied after `load()` | applied, but invisible before `load()` |
| palette 8 | tRNS after IDAT | `P`; absent (present after `load()`) | applied after `load()` | applied, but invisible before `load()` |
| grey 8 | two tRNS (5, then 128) | `L`; 128 | the last one applied | fail |
| grey + alpha 8 (type 4) | with tRNS | `LA`; absent | tRNS ignored; own alpha used | ignored |
| RGB + alpha 8 (type 6) | with tRNS | `RGBA`; absent | tRNS ignored; own alpha used | ignored |

In every passing case the opaque pixels kept the RGB they have without tRNS, and a 90° transpose kept the same alpha values. "Pass (by coincidence)" means no pixel matched, so the probe cannot show that the key would have been applied; such combinations are rejected because their matched case failed.

16-bit greyscale without tRNS: samples 0, 255, 256, 1000, 32768 and 65535 converted to RGB 0, 255, 255, 255, 255 and 255 (clipped). 16-bit RGB samples 1000, 2000 and 3000 converted to 3, 7 and 11 (high byte).

`kiro_scan_probe.py` (earlier, lenient draft scan; superseded): a 26,214,331-byte PNG of 2,184,525 empty ancillary chunks. The draft scan took 0.535 s (chunks before IDAT) and 0.487 s (after IDAT); Pillow's construct and `load()` took 4.164 s and 3.475 s.

`kiro_png_struct_probe.py` (structural defects; hand-built PNGs; Pillow direct `PngImagePlugin.PngImageFile` construction, `load()` and `convert("RGB")`; the current, unfixed `prepare_image` imported from the repository source with `-B`; and the earlier scanner prototype `kiro_scanner_proto.py`). `kiro_png_struct_probe3.py` re-ran the same 44 inputs, built by a verbatim copy of the case code, against Pillow, the current SDK, the earlier prototype and the corrected prototype `kiro_scanner_proto3.py`. `kiro_png_struct_probe4.py` re-ran the same 44 inputs (verbatim copy of the case code) against Pillow, the current SDK, `kiro_scanner_proto3.py` and the final prototype `kiro_scanner_proto4.py`. Pillow and current-SDK results were identical in all three runs, and the final prototype's verdict equals the corrected prototype's in all 44 cases (0 changes; no case in this table has colour type 6). The "Compatibility change" column follows the final prototype. Case 21 is the only verdict that changed from the earlier prototype:

| # | Case | Pillow 13.0.0 | Current SDK | Earlier prototype | Prototypes v3 and v4 (final) | Compatibility change |
|---|---|---|---|---|---|---|
| 01 | valid grey 8 | ok | prepared | accept | accept | no |
| 02 | missing IEND | ok | prepared | reject | reject | **yes** |
| 03a | garbage after IEND | ok | prepared | accept (not read) | accept (not read) | no |
| 03b | valid-looking chunk after IEND | ok | prepared | accept (not read) | accept (not read) | no |
| 04 | truncated chunk header after IDAT | ok | prepared | reject | reject | **yes** |
| 05 | chunk after IDAT, length past end | `OSError` | `image_decode_failed` | reject | reject | no |
| 06 | chunk before IDAT, length past end | `OSError` | `image_decode_failed` | reject | reject | no |
| 07a | length > 2³¹−1 before IDAT | `OSError` | `image_decode_failed` | reject | reject | no |
| 07b | length > 2³¹−1 after IDAT | `OSError` | `image_decode_failed` | reject | reject | no |
| 08a | type `tE1t` before IDAT | ok (Pillow accepts digits) | prepared | reject | reject | **yes** |
| 08b | type `tE1t` after IDAT | ok | prepared | reject | reject | **yes** |
| 08c | type with NUL before IDAT | `SyntaxError` | `image_decode_failed` | reject | reject | no |
| 08d | type with NUL after IDAT | ok | prepared | reject | reject | **yes** |
| 09a | bad CRC in IHDR | `SyntaxError` | `image_decode_failed` | reject | reject | no |
| 09b | bad CRC in PLTE | `SyntaxError` | `image_decode_failed` | reject | reject | no |
| 09c | bad CRC in tRNS | `SyntaxError` | `image_decode_failed` | reject | reject | no |
| 09d | bad CRC in IDAT | ok | prepared | accept | accept | no |
| 09e | bad CRC in tEXt before IDAT | `SyntaxError` | `image_decode_failed` | accept (Pillow still rejects) | accept (Pillow still rejects) | no |
| 09f | bad CRC in tEXt after IDAT | ok | prepared | accept | accept | no |
| 10 | IHDR not first | ok | prepared | reject | reject | **yes** |
| 11 | duplicate IHDR | ok | prepared | reject | reject | **yes** |
| 12 | IHDR length 14 | ok | prepared | reject | reject | **yes** |
| 13 | no IDAT | `OSError` | `image_decode_failed` | reject | reject | no |
| 14 | duplicate PLTE | ok | prepared | reject | reject | **yes** |
| 15 | palette, second PLTE after IDAT | ok | prepared | reject | reject | **yes** |
| 15b | RGB, only PLTE after IDAT | ok | prepared | reject | reject | **yes** |
| 15c | palette tRNS before PLTE | ok | prepared | reject | reject | **yes** |
| 15d | palette tRNS longer than PLTE | ok | prepared | reject | reject | **yes** |
| 15e | duplicate tRNS (grey 8) | ok | prepared | reject | reject | **yes** |
| 15f | tRNS after IDAT (grey 8) | ok | prepared | reject | reject | **yes** |
| 16 | PLTE length 7 | ok | prepared | reject | reject | **yes** |
| 17a | PLTE length 0 | ok | prepared | reject | reject | **yes** |
| 17b | palette 8-bit, PLTE 257 entries | `ValueError` | `image_decode_failed` | reject | reject (256-entry cap) | no |
| 17c | 1-bit palette with 4 entries | ok | prepared | reject | reject | **yes** |
| 18 | RGB with suggested PLTE | ok | prepared | accept | accept | no |
| 19 | PLTE in grey 8 | ok | prepared | reject | reject | **yes** |
| 20 | palette without PLTE | ok in Pillow | `image_decode_failed` | reject | reject | no |
| 21 | non-empty input IEND (length 3) | ok | prepared | accept | **reject (changed)** | **yes (changed)** |
| 22 | IDAT, tEXt, IDAT | `OSError` (truncated) | `image_decode_failed` | accept (Pillow still rejects) | accept (Pillow still rejects) | no |
| 22b | split consecutive IDAT | ok | prepared | accept | accept | no |
| 23 | two-frame APNG | ok, `n_frames` 2 | `image_multi_frame` | accept | accept | no |
| 24 | RGB tRNS before suggested PLTE | ok | prepared | reject | reject | **yes** |
| 25 | signature only | `SyntaxError` | `image_decode_failed` | reject | reject | no |
| 26 | IEND length past end (8 bytes present) | ok | prepared | reject | reject (terminal check) | **yes** |

Totals for this table: 44 cases; 22 marked "yes" (the earlier 21 plus case 21).

`kiro_png_struct_probe3.py`, new cases (a)–(e), as re-run by `kiro_png_struct_probe4.py`. Case d5 (colour type 2 at bit depth 1, an invalid IHDR) is removed and is not evidence for any rule. Cases d6 and d7 (the invalid colour type 5) are kept only to show that Pillow already rejects invalid colour types. The columns are as above, plus the final prototype's two counters. "Headers" is complete headers examined, "entries" is loop entries, and the bound is ⌊(len − 8) / 12⌋. Verdicts of the earlier prototype (`kiro_scanner_proto.py`) and of `kiro_scanner_proto3.py` are noted only where they differ from the final prototype. Pillow and current-SDK results were identical in the probe3 and probe4 runs.

| # | Case | Pillow 13.0.0 | Current SDK | Final prototype (v4) | Headers / entries / bound | Compatibility change |
|---|---|---|---|---|---|---|
| a1 | empty IEND (baseline grey 8) | ok | prepared | accept | 3 / 3 / 5 | no |
| a2 | IEND length 1, valid CRC | ok | prepared | reject (non-empty IEND; earlier: accept) | 3 / 3 / 5 | **yes** |
| a3 | IEND length 3, valid CRC | ok | prepared | reject (non-empty IEND; earlier: accept) | 3 / 3 / 5 | **yes** |
| a4 | IEND length 3, bad CRC | ok | prepared | reject (non-empty IEND; earlier: accept) | 3 / 3 / 5 | **yes** |
| a5 | empty IEND, bad CRC | ok | prepared | accept (IEND CRC not checked) | 3 / 3 / 5 | no |
| a6 | IEND length 50, 8 bytes present | ok | prepared | reject (terminal check) | 2 / 3 / 5 | **yes** |
| a7 | IEND length 3, then 7 trailing bytes | ok | prepared | reject (non-empty IEND; earlier: accept) | 3 / 3 / 6 | **yes** |
| a8 | IEND length 50, 12 bytes present | ok | prepared | reject (length past end) | 3 / 3 / 5 | **yes** |
| a9 | IEND length 50, 40 bytes present | ok | prepared | reject (length past end) | 3 / 3 / 7 | **yes** |
| b1a | palette 1-bit, PLTE 2 entries | ok | prepared | accept | 4 / 4 / 6 | no |
| b1b | palette 1-bit, PLTE 3 entries | ok | prepared | reject (bit-depth rule) | 2 / 2 / 6 | **yes** |
| b1c | palette 1-bit, no PLTE | ok | `image_decode_failed` | reject | 3 / 3 / 5 | no |
| b2a | palette 2-bit, PLTE 4 entries | ok | prepared | accept | 4 / 4 / 7 | no |
| b2b | palette 2-bit, PLTE 5 entries | ok | prepared | reject (bit-depth rule) | 2 / 2 / 7 | **yes** |
| b2c | palette 2-bit, no PLTE | ok | `image_decode_failed` | reject | 3 / 3 / 5 | no |
| b4a | palette 4-bit, PLTE 16 entries | ok | prepared | accept | 4 / 4 / 10 | no |
| b4b | palette 4-bit, PLTE 17 entries | ok | prepared | reject (bit-depth rule) | 2 / 2 / 10 | **yes** |
| b4c | palette 4-bit, no PLTE | ok | `image_decode_failed` | reject | 3 / 3 / 5 | no |
| b8a | palette 8-bit, PLTE 256 entries | ok | prepared | accept | 4 / 4 / 70 | no |
| b8b | palette 8-bit, PLTE 257 entries | `ValueError: invalid palette size` | `image_decode_failed` | reject (256-entry cap fires first) | 2 / 2 / 70 | no |
| b8c | palette 8-bit, no PLTE | ok | `image_decode_failed` | reject | 3 / 3 / 5 | no |
| c0a | colour type 0, PLTE 2 entries | ok, mode `L` | prepared | reject (PLTE forbidden) | 2 / 2 / 7 | **yes** |
| c0b | colour type 0, no PLTE | ok | prepared | accept | 3 / 3 / 5 | no |
| c2a | colour type 2, PLTE 2 entries | ok, mode `RGB` | prepared | accept | 4 / 4 / 8 | no |
| c2b | colour type 2, no PLTE | ok | prepared | accept | 3 / 3 / 6 | no |
| c3a | colour type 3, PLTE 2 entries | ok, mode `P` | prepared | accept | 4 / 4 / 6 | no |
| c3b | colour type 3, no PLTE | ok | `image_decode_failed` | reject | 3 / 3 / 5 | no |
| c4a | colour type 4, PLTE 2 entries | ok, mode `LA` | prepared | reject (PLTE forbidden) | 2 / 2 / 7 | **yes** |
| c4b | colour type 4, no PLTE | ok | prepared | accept | 3 / 3 / 6 | no |
| c6a | colour type 6, PLTE 2 entries | ok, mode `RGBA` | prepared | accept (v3: reject, PLTE forbidden; earlier: accept) | 4 / 4 / 9 | no |
| c6b | colour type 6, no PLTE | ok | prepared | accept | 3 / 3 / 7 | no |
| c6c | colour type 6, PLTE 256 entries | ok, mode `RGBA` | prepared | accept (v3: reject, PLTE forbidden; earlier: accept) | 4 / 4 / 72 | no |
| d1 | RGB 8, PLTE 256 entries | ok | prepared | accept | 4 / 4 / 71 | no |
| d2 | RGB 8, PLTE 257 entries | ok | prepared | reject (256-entry cap) | 2 / 2 / 71 | **yes** |
| d3 | RGB 16, PLTE 256 entries | ok | prepared | accept | 4 / 4 / 72 | no |
| d4 | RGB 16, no PLTE | ok | prepared | accept | 3 / 3 / 7 | no |
| d6 | invalid IHDR (colour type 5), PLTE 2 entries; shows only that Pillow rejects it | `SyntaxError` | `image_decode_failed` | reject (PLTE forbidden; earlier: accept) | 2 / 2 / 7 | no |
| d7 | invalid IHDR (colour type 5), no PLTE; shows only that Pillow rejects it | `SyntaxError` | `image_decode_failed` | accept (left to Pillow) | 3 / 3 / 5 | no (Pillow rejects) |
| d8 | palette 8-bit, PLTE 256, tRNS 256 | ok (one Pillow `UserWarning`) | prepared | accept | 5 / 5 / 92 | no |
| e1 | IEND replaced by 1-byte partial header | ok | prepared | reject (terminal check) | 2 / 3 / 4 | **yes** |
| e4 | IEND replaced by 4-byte partial header | ok | prepared | reject (terminal check) | 2 / 3 / 4 | **yes** |
| e8 | IEND replaced by 8-byte partial header | ok | prepared | reject (terminal check) | 2 / 3 / 5 | **yes** |
| e11 | IEND replaced by 11-byte partial header | ok | prepared | reject (terminal check) | 2 / 3 / 5 | **yes** |
| e0 | no bytes after the last IDAT | ok | prepared | reject (terminal check) | 2 / 3 / 4 | **yes** |

Totals for this table: 44 cases (probe3's 45 minus d5); 18 marked "yes". Cases a3, a6 and e0 have the same bytes as cases 21, 26 and 02 of the first table, so the two tables hold 37 distinct inputs marked "yes". Verdicts of the final prototype that differ from `kiro_scanner_proto3.py`: c6a and c6c (reject → accept, PLTE now optional in colour type 6); there are no others. Verdicts that differ from the earlier prototype: a2, a3, a4, a7 (non-empty IEND) and d6 (PLTE in an invalid colour type). In b8b and 17b the bit-depth rule (257 > 2^8) would also reject, but the 256-entry cap is checked first.

`kiro_png_struct_probe4.py`, PLTE presence by colour type. Valid IHDR combinations only: bit depth 8 for colour types 0, 2, 3, 4 and 6, and bit depth 16 for colour types 0, 2, 4 and 6. Each image is 4×2 with valid pixel data; "with PLTE" means a 2-entry PLTE before IDAT, and the colour type 3 pixel indices are 0 and 1. "Pillow 13.0.0" is direct `PngImageFile` construction, `load()` and `convert("RGB")`.

| Case | Colour type, bit depth | PLTE | Pillow 13.0.0 | Current SDK | Final scanner (v4) | Compatibility change |
|---|---|---|---|---|---|---|
| m0-8-with | 0, 8 | 2 entries | ok, mode `L` | prepared | reject (PLTE forbidden) | **yes** (same bytes as c0a) |
| m0-8-without | 0, 8 | none | ok, mode `L` | prepared | accept | no |
| m0-16-with | 0, 16 | 2 entries | ok, mode `I;16` | prepared | reject (PLTE forbidden) | **yes** |
| m0-16-without | 0, 16 | none | ok, mode `I;16` | prepared | accept | no |
| m2-8-with | 2, 8 | 2 entries | ok, mode `RGB` | prepared | accept | no |
| m2-8-without | 2, 8 | none | ok, mode `RGB` | prepared | accept | no |
| m2-16-with | 2, 16 | 2 entries | ok, mode `RGB` | prepared | accept | no |
| m2-16-without | 2, 16 | none | ok, mode `RGB` | prepared | accept | no |
| m3-8-with | 3, 8 | 2 entries | ok, mode `P` | prepared | accept | no |
| m3-8-without | 3, 8 | none | ok, mode `P` (constructed, loaded and converted) | `image_decode_failed` | **reject** (palette image without PLTE) | no (already rejected by the current SDK) |
| m4-8-with | 4, 8 | 2 entries | ok, mode `LA` | prepared | reject (PLTE forbidden) | **yes** (same bytes as c4a) |
| m4-8-without | 4, 8 | none | ok, mode `LA` | prepared | accept | no |
| m4-16-with | 4, 16 | 2 entries | ok, mode `RGBA` | prepared | reject (PLTE forbidden) | **yes** |
| m4-16-without | 4, 16 | none | ok, mode `RGBA` | prepared | accept | no |
| m6-8-with | 6, 8 | 2 entries | ok, mode `RGBA` | prepared | accept (v3: reject) | no |
| m6-8-without | 6, 8 | none | ok, mode `RGBA` | prepared | accept | no |
| m6-16-with | 6, 16 | 2 entries | ok, mode `RGBA` | prepared | accept (v3: reject) | no |
| m6-16-without | 6, 16 | none | ok, mode `RGBA` | prepared | accept | no |

Totals for this table: 18 cases; 4 marked "yes", 2 of them new inputs (m0-16-with and m4-16-with). Without a PLTE, colour types 0, 2, 4 and 6 are accepted, and colour type 3 is **rejected**: Pillow 13.0.0 constructs, loads and converts that file, while the current SDK already gives `image_decode_failed` (why was not investigated). Verdicts that differ from `kiro_scanner_proto3.py`: m6-8-with and m6-16-with (reject → accept).

`kiro_png_struct_probe4.py`, truecolour PLTE sizes (colour types 2 and 6, bit depths 8 and 16; 4×2 images with valid pixel data; PLTE before IDAT). Every case within a row group gave the same result; the probe output lists each case separately (t2-8-1, t2-8-255, and so on).

| Colour type, bit depth | PLTE | Pillow 13.0.0 | Current SDK | Final scanner (v4) | `kiro_scanner_proto3.py` | Compatibility change |
|---|---|---|---|---|---|---|
| 2, 8 | 1, 255 and 256 entries | ok, mode `RGB` | prepared | accept | accept | no |
| 2, 8 | 257 entries | ok, mode `RGB` | prepared | reject (256-entry cap) | reject | **yes** (same bytes as d2) |
| 2, 8 | length 0 | ok, mode `RGB` | prepared | reject (length rule) | reject | **yes** |
| 2, 8 | length 7 | ok, mode `RGB` | prepared | reject (length rule) | reject | **yes** |
| 2, 16 | 1, 255 and 256 entries | ok, mode `RGB` | prepared | accept | accept | no |
| 2, 16 | 257 entries | ok, mode `RGB` | prepared | reject (256-entry cap) | reject | **yes** |
| 2, 16 | length 0 | ok, mode `RGB` | prepared | reject (length rule) | reject | **yes** |
| 2, 16 | length 7 | ok, mode `RGB` | prepared | reject (length rule) | reject | **yes** |
| 6, 8 | 1, 255 and 256 entries | ok, mode `RGBA` | prepared | accept | reject (PLTE forbidden) | no |
| 6, 8 | 257 entries | ok, mode `RGBA` | prepared | reject (256-entry cap) | reject (PLTE forbidden) | **yes** |
| 6, 8 | length 0 | ok, mode `RGBA` | prepared | reject (length rule) | reject (PLTE forbidden) | **yes** |
| 6, 8 | length 7 | ok, mode `RGBA` | prepared | reject (length rule) | reject (PLTE forbidden) | **yes** |
| 6, 16 | 1, 255 and 256 entries | ok, mode `RGBA` | prepared | accept | reject (PLTE forbidden) | no |
| 6, 16 | 257 entries | ok, mode `RGBA` | prepared | reject (256-entry cap) | reject (PLTE forbidden) | **yes** |
| 6, 16 | length 0 | ok, mode `RGBA` | prepared | reject (length rule) | reject (PLTE forbidden) | **yes** |
| 6, 16 | length 7 | ok, mode `RGBA` | prepared | reject (length rule) | reject (PLTE forbidden) | **yes** |

Totals for this table: 24 cases; 12 marked "yes", 11 of them new inputs (2, 8 with 257 entries repeats d2). Verdicts that differ from `kiro_scanner_proto3.py`: the six colour type 6 cases with 1, 255 and 256 entries (reject → accept). At bit depths 8 and 16, 2^depth ≥ 256, so these cases show the 256-entry cap but cannot show whether the bit-depth rule is applied; its absence for colour types 2 and 6 rests on the pseudocode and the planned unit test (Unit Tests). Across all four structural tables, `kiro_png_struct_probe4.py` counted 50 distinct inputs marked "yes" by SHA-256.

`kiro_png_struct_probe3.py`, truncation and iteration bound (corrected prototype):
- **Last chunk.** The base PNG (grey 8, 4×2, 75 bytes, IEND at offsets 63–74) was truncated to every length from 63 to 74. Every length was rejected by the terminal check, with 2 headers and 3 loop entries against a bound of 4 or 5. Length 75 was accepted with 3 headers and 3 loop entries (bound 5).
- **Exhaustive.** Truncating the 75-byte base PNG at every length from 8 to 74 rejected all 67 truncations. Truncating a 138-byte PNG (palette 8-bit, PLTE, tRNS, IDAT, tEXt, IEND) at every length from 8 to 137 rejected all 130 truncations. Both full-length files were accepted, the first with 3 headers and 3 entries (bound 5), the second with 6 and 6 (bound 10).
- **Random.** 5,000 seeded inputs (seed 20240601) with random chunk types, lengths (including 2³¹−1, 2³¹, 2³²−1 and 1,000), bad CRCs and truncations raised no exception.
- **Assertions over all of the above:** complete headers examined ≤ ⌊(len − 8) / 12⌋; loop entries ≤ ⌊(len − 8) / 12⌋ + 1; loop entries = complete headers examined + 1 on every terminal-check rejection, and equal on every other outcome. There were 0 violations.
- **Re-run with the final prototype** (`kiro_png_struct_probe4.py`, `kiro_scanner_proto4.py`): the last-chunk truncations 63–74 were all rejected (12 of 12); the exhaustive truncations rejected 67 of 67 and 130 of 130, with both full-length files accepted (3 / 3, bound 5; 6 / 6, bound 10); the same 5,000 seeded inputs raised no exception; 0 bound violations.

`kiro_scan_probe2.py` (earlier prototype):
- **Allow-list agreement:** 28 hand-built cases covering every row of the 2.29 table and its limits. The prototype's verdict matched the table in all 28 (0 mismatches).
- **Interlacing:** with Adam7-interlaced 11×9 images, Pillow's alpha matched the expected alpha for every pixel, and the prototype accepted each image. The forms were palette 8 (int form and a 4-entry bytes form), palette 2, palette 1, RGB 8 key (5, 6, 7), grey 8 key 5 and grey 1 key 1.
- **Cost** (five runs each; the earlier prototype counted one iteration per chunk whose type had been checked, which equals complete headers examined on these accepted inputs):

| Input | Bytes | Iterations | Bound ⌊(len − 8) / 12⌋ | Time | `tracemalloc` peak extra |
|---|---|---|---|---|---|
| 2,184,527 empty ancillary chunks | 26,214,391 | 2,184,530 | 2,184,531 | 0.83–1.67 s | 713 bytes |
| one IDAT of random data | 26,214,400 | 3 | 2,184,532 | < 1 ms | 713 bytes |
| 1500×1500 PNG written by Pillow | 6,760,939 | 106 | 563,410 | < 1 ms | 754 bytes |

The filler count in the first row was previously given as 2,184,525, which is the count of the earlier `kiro_scan_probe.py` file. The `kiro_scan_probe2.py` construction gives 2,184,527 filler chunks (IHDR + 2,184,527 + IDAT + IEND = 2,184,530 chunks), as `kiro_scan_probe3.py` printed. An earlier run of the same probe used a per-byte letter check instead of `bytes.isalpha` and took 1.80–1.85 s for the first case, with a peak of 1,013 bytes.

`kiro_scan_probe3.py` (corrected prototype `kiro_scanner_proto3.py`; same builders as `kiro_scan_probe2.py`, copied):
- **Allow-list agreement:** the same 28 cases; the corrected prototype matched the 2.29 table in all 28 (0 mismatches), with no verdict change from the earlier prototype.
- **Interlacing:** the same 7 interlaced forms; alpha correct and accepted in all 7.
- **Cost:** the table in "Scanner complexity and resource limits".

`kiro_png_struct_probe4.py` (final prototype `kiro_scanner_proto4.py`; allow-list and interlace builders copied from `kiro_scan_probe3.py`):
- **Allow-list agreement:** the same 28 cases; the final prototype matched the 2.29 table in all 28 (0 mismatches), with no verdict change from `kiro_scanner_proto3.py`.
- **Interlacing:** the same 7 interlaced forms; alpha correct and accepted in all 7, with no verdict change.
- **Cost:** not re-measured (see "Scanner complexity and resource limits").
