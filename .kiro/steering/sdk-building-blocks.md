---
inclusion: always
---

# SDK building blocks for shapein3d.parts

Call these existing functions; never reimplement them. Lengths in mm, angles in radians, +Z up. `shapein3d.contracts` provides `Vector3D`, `Transform3D`, `LengthUnit` and `ExportFormat`.

## (a) Make, place, rotate, join and cut

Preferred route: describe the part as IR, compile it, then execute it with the mesh engine.

- `shapein3d.compiler.BoxNode(id=, size_x=, size_y=, size_z=)`: a box centred on the origin.
- `shapein3d.compiler.CylinderNode(id=, radius=, height=)`: a cylinder along Z, centred on the origin.
- `shapein3d.compiler.TranslateNode(id=, input=, offset=Vector3D(x=, y=, z=))`: move a node.
- `shapein3d.compiler.PlaceNode(id=, input=, reference=, axes=(AxisPlacement(axis="z", mode=PlacementMode.AFTER, distance=0.0),))`: place by bounding boxes (`after`, `before`, `center`, `min`, `max`); not a contact check.
- `shapein3d.compiler.RotateNode(id=, input=, axis=Vector3D(...), angle=)`: rotate about an axis through the origin.
- `shapein3d.compiler.BooleanNode(id=, operation=BooleanOperation.UNION | DIFFERENCE | INTERSECTION, inputs=(...))`: join or cut; a difference is the first input minus the rest.
- `shapein3d.compiler.GeometryDocument.create(nodes=[...], outputs=[OutputSelection(name=, node=)])`: the document.
- `shapein3d.compiler.compile_geometry(document)` returns `CompilationResult`: check `.succeeded` and `.errors`, or call `.plan_or_raise()`.
- `shapein3d.executor.execute_plan(plan, kernels=(TrimeshManifoldKernel(),), settings=ExecutionSettings())` returns `ExecutionResult`: check `.ok` and `.diagnostics`; the mesh is `.output(name).mesh`.
- `shapein3d.geometry.adapters.TrimeshManifoldKernel()`: the mesh engine (Trimesh and Manifold3D, `geometry-mesh` extra); every Boolean needs it.
- `shapein3d.executor.ExecutionSettings(tessellation=TessellationSettings(cylinder_segments=48), check_self_intersection=False)`: cylinder resolution and stricter Boolean operands.

Direct mesh route, for one-off meshes such as a stand-in for a held component:

- `shapein3d.geometry.tessellate_box(sx, sy, sz)` and `tessellate_cylinder(radius, height, settings)` return a `Mesh3D` centred on the origin.
- `shapein3d.geometry.apply_mesh_transform(DeterministicTransformKernel(), MeshTransformRequest(mesh=, transform=))`: `Transform3D.from_translation(v)`, `Transform3D.from_axis_angle(axis, angle)`, chained in order with `a.then(b)`.
- `shapein3d.geometry.apply_mesh_boolean(TrimeshManifoldKernel(), MeshBooleanRequest(operation=MeshBooleanOperation.DIFFERENCE, left=, right=))`: raises `GeometryKernelError` on failure.

## (b) Check

- `shapein3d.geometry.analyze_interference(a, b)` returns `InterferenceAnalysis`: `.kind` is `separate`, `touching`, `intersecting`, `contains` (a holds b), `contained` or `indeterminate` (see `.reason`); `.interferes` means they share volume. Never treat `indeterminate` as `separate`.
- `shapein3d.geometry.minimum_distance(a, b)` returns `DistanceAnalysis`: use `.exact_squared_distance` (a fraction) only when `.is_complete`; `.approximate_distance` is for display only.
- `shapein3d.verification.verify_assembly({"name": mesh, ...}, AssemblySpec(touching_is_failure=True, clearance=ClearanceRequirement(minimum="0.2", unit=LengthUnit.MM)))` returns `AssemblyVerificationReport`: pass only if `.verified`; per pair `.pair(a, b).kind` and `.clearance.outcome`. A minimum is a decimal string, never a float.
- `shapein3d.verification.check_mesh_integrity(mesh)` returns `VerificationReport` (closed, manifold, wound, no self-intersection, volume): pass only if `.verified`; reasons are in `.failed` and `.not_run`.
- `shapein3d.geometry.analyze_self_intersections(mesh).is_verified_crossing_free` and `analyze_integrity(mesh).has(IntegrityCode.OPEN_BOUNDARY)`: single findings.

## (c) Export STL

- `shapein3d.exporters.export_mesh(mesh, ExportFormat.STL)` returns `ExportedMesh`: binary bytes in `.data`, read back and compared (`.result.verified`, `.result.sha256`); raises `MeshExportError`. It writes no file, so the caller writes `.data`. `ExportOptions(ascii=True)` gives text STL.

## (d) Merge

- `shapein3d.geometry.merge_meshes([a, b])` returns one `Mesh3D` whose parts stay separate (no welding, not a union, same unit). For one solid, use a `union` Boolean.
