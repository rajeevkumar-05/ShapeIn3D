"""Limits that bound the work and memory of one compilation.

Every limit is a count or a size, never a time, so the same document and limits give the same
result on every machine. Reaching a limit is a ``resource_limit_exceeded`` error that names the
limit (``CompilerDiagnostic.limit``); a document is never compiled partially.
"""

from pydantic import Field

from shapein3d.contracts import ContractModel


class CompilerLimits(ContractModel):
    """Configurable bounds of the compiler. The defaults suit documents written by people and tools."""

    max_serialized_bytes: int = Field(
        default=8 * 1024 * 1024, strict=True, ge=1, description="Largest JSON source accepted, in bytes (UTF-8)."
    )
    max_nodes: int = Field(default=10_000, strict=True, ge=1, description="Most nodes in a document.")
    max_edges: int = Field(default=50_000, strict=True, ge=0, description="Most input references, over all nodes.")
    max_outputs: int = Field(default=256, strict=True, ge=1, description="Most outputs in a document.")
    max_boolean_inputs: int = Field(default=256, strict=True, ge=2, description="Most inputs of one boolean node.")
    max_depth: int = Field(
        default=1_000, strict=True, ge=1, description="Longest chain of dependencies, counted in nodes, from a source to an output."
    )
    max_length: float = Field(
        default=1e9, strict=True, gt=0, description="Largest primitive dimension or translation component, in the document's unit."
    )
    min_scale_factor: float = Field(default=1e-9, strict=True, gt=0, description="Smallest absolute scale factor.")
    max_scale_factor: float = Field(default=1e9, strict=True, gt=0, description="Largest absolute scale factor.")
    max_work: int = Field(
        default=5_000_000, strict=True, ge=1, description="Most elementary graph steps (node and edge visits) of one compilation."
    )
    max_diagnostics: int = Field(default=100, strict=True, ge=1, description="Most diagnostics reported; the rest are summarised.")
