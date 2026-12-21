"""SAMPLE machine model as STEP (brief 314), for the invented filler of the sample plant: a body, a tank and a
spout, 3000 x 2000 x 2600 mm, Z up. Written by hand as AP214 text, so no CAD kernel and no binary file is needed."""
from __future__ import annotations

# (x, y, z, width, depth, height) in mm
BOXES = ((0, 0, 0, 3000, 2000, 1200), (600, 400, 1200, 1800, 1200, 1400), (2500, 800, 1500, 500, 400, 300))


def sample_machine_step() -> bytes:
    out: list[str] = []

    def add(entity: str) -> str:
        out.append(f"#{len(out) + 1}={entity};")
        return f"#{len(out)}"

    def point(p) -> str:
        return add(f"CARTESIAN_POINT('',({p[0]:.1f},{p[1]:.1f},{p[2]:.1f}))")

    def direction(d) -> str:
        return add(f"DIRECTION('',({d[0]:.1f},{d[1]:.1f},{d[2]:.1f}))")

    def placement(origin, z, x) -> str:
        return add(f"AXIS2_PLACEMENT_3D('',{point(origin)},{direction(z)},{direction(x)})")

    def solid(box) -> str:
        x, y, z, w, d, h = box
        corner = [(x + (i & 1) * w, y + (i >> 1 & 1) * d, z + (i >> 2 & 1) * h) for i in range(8)]
        vertex = [add(f"VERTEX_POINT('',{point(p)})") for p in corner]
        edges: dict[tuple[int, int], str] = {}

        def oriented(a: int, b: int) -> str:
            lo, hi = min(a, b), max(a, b)
            if (lo, hi) not in edges:
                delta = [corner[hi][k] - corner[lo][k] for k in range(3)]
                length = sum(abs(v) for v in delta)
                vector = add(f"VECTOR('',{direction([v / length for v in delta])},1.0)")
                line = add(f"LINE('',{point(corner[lo])},{vector})")
                edges[lo, hi] = add(f"EDGE_CURVE('',{vertex[lo]},{vertex[hi]},{line},.T.)")
            return add(f"ORIENTED_EDGE('',*,*,{edges[lo, hi]},{'.T.' if a == lo else '.F.'})")

        faces = []
        # Corner numbers of each face, counter-clockwise seen from outside, and its outward normal.
        for ring, normal in (((0, 2, 3, 1), (0, 0, -1)), ((4, 5, 7, 6), (0, 0, 1)), ((0, 1, 5, 4), (0, -1, 0)),
                             ((2, 6, 7, 3), (0, 1, 0)), ((0, 4, 6, 2), (-1, 0, 0)), ((1, 3, 7, 5), (1, 0, 0))):
            loop = add(f"EDGE_LOOP('',({','.join(oriented(ring[i], ring[(i + 1) % 4]) for i in range(4))}))")
            bound = add(f"FACE_OUTER_BOUND('',{loop},.T.)")
            across = (1, 0, 0) if normal[0] == 0 else (0, 1, 0)
            plane = add(f"PLANE('',{placement(corner[ring[0]], normal, across)})")
            faces.append(add(f"ADVANCED_FACE('',({bound}),{plane},.T.)"))
        shell = add(f"CLOSED_SHELL('',({','.join(faces)}))")
        return add(f"MANIFOLD_SOLID_BREP('',{shell})")

    context = add("APPLICATION_CONTEXT('automotive design')")
    mechanical = add(f"PRODUCT_CONTEXT('',{context},'mechanical')")
    product = add(f"PRODUCT('SAMPLE','SAMPLE filler (invented)','',({mechanical}))")
    formation = add(f"PRODUCT_DEFINITION_FORMATION('','',{product})")
    stage = add(f"PRODUCT_DEFINITION_CONTEXT('part definition',{context},'design')")
    definition = add(f"PRODUCT_DEFINITION('design','',{formation},{stage})")
    shape = add(f"PRODUCT_DEFINITION_SHAPE('','',{definition})")
    millimetre = add("(LENGTH_UNIT()NAMED_UNIT(*)SI_UNIT(.MILLI.,.METRE.))")
    radian = add("(NAMED_UNIT(*)PLANE_ANGLE_UNIT()SI_UNIT($,.RADIAN.))")
    steradian = add("(NAMED_UNIT(*)SI_UNIT($,.STERADIAN.)SOLID_ANGLE_UNIT())")
    tolerance = add(f"UNCERTAINTY_MEASURE_WITH_UNIT(LENGTH_MEASURE(0.001),{millimetre},'distance_accuracy_value','')")
    units = add(f"(GEOMETRIC_REPRESENTATION_CONTEXT(3)GLOBAL_UNCERTAINTY_ASSIGNED_CONTEXT(({tolerance}))"
                f"GLOBAL_UNIT_ASSIGNED_CONTEXT(({millimetre},{radian},{steradian}))REPRESENTATION_CONTEXT('',''))")
    items = [placement((0, 0, 0), (0, 0, 1), (1, 0, 0))] + [solid(box) for box in BOXES]
    brep = add(f"ADVANCED_BREP_SHAPE_REPRESENTATION('SAMPLE filler',({','.join(items)}),{units})")
    add(f"SHAPE_DEFINITION_REPRESENTATION({shape},{brep})")

    head = ("ISO-10303-21;\nHEADER;\nFILE_DESCRIPTION(('SAMPLE machine model, invented'),'2;1');\n"
            "FILE_NAME('SAMPLE_filler.step','2026-01-01T00:00:00',(''),(''),'','','');\n"
            "FILE_SCHEMA(('AUTOMOTIVE_DESIGN'));\nENDSEC;\nDATA;\n")
    return (head + "\n".join(out) + "\nENDSEC;\nEND-ISO-10303-21;\n").encode("ascii")
