# Design: M018 Public API documentation and developer onboarding

## Documentation hierarchy

| Layer | Where | Role |
|---|---|---|
| Onboarding | Root README "Getting started", SDK README introduction and Quickstart | Install, run one example, find the rest |
| Index | `docs/sdk/README.md` | Where to start; guides; reference; what has no guide |
| Guides | `docs/sdk/guides/*.md` | Task-oriented, executed code, conventions and limitations, links to reference and README |
| Examples | `examples/*/`, indexed in `docs/sdk/examples.md` | Runnable scripts with expected behaviour |
| Reference | `docs/sdk/PUBLIC_API.md`, `docs/sdk/reference/<package>.md` | Generated from the source: every public name |
| Module reference | SDK README sections | Full rules, limits, limitations (unchanged in substance) |

The 74 README-missing names are handled by this hierarchy rather than by new README paragraphs: every one gets a
generated reference entry; the ones a task needs are explained in a guide; the rest are reference-only.

## Generator (`scripts/public_api.py`, extended)

The M017 script keeps its interface (`--check`, `--write`, JSON by default) and adds `--coverage`. It builds a
`Model` of the inventory once:

- **Canonical entries.** A class or function exported by several packages (for example `MeshMeasurements` from
  `geometry` and `geometry.simplification`, or `Vector3D` also exported as `MeshVertex`) is documented once, under the
  export whose name equals the object's `__name__`, then the package that contains its defining module, then the
  shortest package name. Other exports are one-line entries linking to it. Constants are never merged (equal small
  integers are the same object).
- **Signatures.** `inspect.signature`, formatted by the script: classes by name, `Annotated[...]` reduced to the type
  and its `annotated_types` bounds (`Ge`, `Le`, ...), unions and generics rebuilt, enum defaults as `Enum.MEMBER`,
  functions as names, memory addresses removed. Enums and protocols show members instead of a constructor; a class
  whose constructor is inherited from outside the SDK (exceptions) shows none.
- **Descriptions.** The object's own `__doc__` (never an inherited one); for a constant, the string literal after its
  module-level assignment, found with `ast` in the package's modules. Google-style sections become a label and a
  list; `<` is escaped; nothing becomes a heading.
- **Related names and usage.** Public objects named in signature annotations (resolved by identity), and the guide
  code blocks and example scripts that import the name (by `ast`).
- **Categories.** A fixed table (`CATEGORIES`) with explicit names, name patterns within geometry and verification, and
  package defaults; an unknown package stops generation. Exceptions and `*ErrorCode` enums form one category.
- **Failure.** `GenerationError` for an unresolvable name, an anchor collision or a memory address; exit status 2.
- **Check.** `--check` compares the snapshot, every generated page and the absence of stale pages.

## Documentation tests (`tests/test_docs.py`)

Guide blocks run in a fresh namespace each, in-process; the examples added for M018 run in a subprocess and their
key output lines are compared; existing examples are run by their own tests, and a test requires every example
script to be named in some test. Links are parsed outside code fences; anchors use GitHub's algorithm (lowercase,
punctuation removed, spaces to hyphens, duplicates numbered). Imports are parsed with `ast`. The categories and the
undescribed names are read from the generator.

## Source change

Attribute docstrings for `MAX_SPHERE_RINGS`, `MAX_SPHERE_SECTORS`, `MAX_CYLINDER_SEGMENTS` and `SUPPORTED_FORMATS`
(string statements after the assignment; no behaviour change), so that every public name has a description.

## Alternatives considered

- *Sphinx or MkDocs with autodoc*: a new dependency and build, and output outside the repository. Rejected (scope:
  no heavyweight tooling); the Markdown pages render on GitHub.
- *Hand-written reference paragraphs*: drift from the code and the prompt rules them out.
- *Basing on `main`*: would duplicate M017's generator and snapshot. Rejected; stacked on M017 instead.
