"""Mesh simplification: the SDK's own kernel, an independent quality assessment and a checked call.

- ``QuadricSimplificationKernel`` (``kernel``): constrained quadric edge collapse in pure Python. It
  implements ``MeshSimplificationKernel`` and needs no optional dependency.
- ``measure_surface_deviation`` and ``SurfaceDeviation`` (``deviation``): sampled two-sided surface
  distance between any two meshes.
- ``assess_simplification``, ``SimplificationQualityPolicy``, ``SimplificationQualityReport`` and the
  constraint types (``quality``): what changed, measured by the SDK and not by the kernel.
- ``run_mesh_simplification`` and ``MeshSimplificationResult`` (``result``): simplify through any
  kernel, then validate and assess; a result that fails a constraint is never returned.

The request contract is ``shapein3d.geometry.MeshSimplificationRequest``. Everything here is pure
Python and imports no geometry library.
"""

from shapein3d.geometry.simplification.deviation import SurfaceDeviation, measure_surface_deviation
from shapein3d.geometry.simplification.kernel import QuadricSimplificationKernel
from shapein3d.geometry.simplification.quality import (
    MeshMeasurements,
    SimplificationConstraint,
    SimplificationConstraintResult,
    SimplificationQualityPolicy,
    SimplificationQualityReport,
    assess_simplification,
    feature_edges,
    measure_mesh,
    mesh_digest,
)
from shapein3d.geometry.simplification.result import (
    MeshSimplificationResult,
    SimplificationParameters,
    run_mesh_simplification,
)

__all__ = [
    "MeshMeasurements",
    "MeshSimplificationResult",
    "QuadricSimplificationKernel",
    "SimplificationConstraint",
    "SimplificationConstraintResult",
    "SimplificationParameters",
    "SimplificationQualityPolicy",
    "SimplificationQualityReport",
    "SurfaceDeviation",
    "assess_simplification",
    "feature_edges",
    "measure_mesh",
    "measure_surface_deviation",
    "mesh_digest",
    "run_mesh_simplification",
]
