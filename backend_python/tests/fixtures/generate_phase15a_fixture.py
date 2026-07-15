import ezdxf
from pathlib import Path


def main() -> None:
    fixture_path = Path(__file__).with_name("phase15a_expansion.dxf")
    doc = ezdxf.new("R2010")
    # Explicitly set drawing units to millimeters (this project's canonical unit).
    # ezdxf.new() defaults $INSUNITS to 6 (meters), which would make the parser's
    # unit-normalization scale every coordinate in this fixture by 1000x - not what
    # the small test coordinates below (e.g. 100, 200) are meant to represent.
    doc.header["$INSUNITS"] = 4
    msp = doc.modelspace()
    _ = doc.layers.new("A-TEST")

    block = doc.blocks.new(name="PH15_BLOCK", base_point=(0, 0, 0))
    block.add_line((0, 0), (10, 0), dxfattribs={"layer": "A-TEST"})
    block.add_circle((5, 5), 2, dxfattribs={"layer": "A-TEST"})
    block.add_text("B-TXT", dxfattribs={"height": 1.0, "layer": "A-TEST"}).set_placement((2, 2))

    msp.add_blockref(
        "PH15_BLOCK",
        (100, 200),
        dxfattribs={"rotation": 45, "xscale": 2.0, "yscale": 1.5, "layer": "A-TEST"},
    )

    msp.add_ellipse(center=(40, 20), major_axis=(12, 0, 0), ratio=0.5, dxfattribs={"layer": "A-TEST"})
    msp.add_spline([(0, 0), (5, 8), (12, 4), (20, 10)], dxfattribs={"layer": "A-TEST"})
    msp.add_leader([(0, 0), (3, 2), (6, 3)], dxfattribs={"layer": "A-TEST"})
    msp.add_solid([(0, 0), (4, 0), (4, 3), (0, 3)], dxfattribs={"layer": "A-TEST"})
    msp.add_trace([(10, 10), (14, 10), (14, 13), (10, 13)], dxfattribs={"layer": "A-TEST"})

    try:
        image_def = doc.add_image_def(filename="placeholder.png", size_in_pixel=(640, 480))
        msp.add_image(image_def, insert=(60, 60), size_in_units=(20, 15), dxfattribs={"layer": "A-TEST"})
    except Exception:
        pass

    try:
        mleader_builder = msp.add_multileader_mtext("PH15 NOTE")
        mleader_builder.quick_leader("PH15 NOTE", target=(30, 30), segment1=(40, 35), segment2=(45, 40))
    except Exception:
        pass

    doc.saveas(fixture_path)
    print(fixture_path)


if __name__ == "__main__":
    main()
