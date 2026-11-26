"""Report native PowerPoint objects and screen for near-full-slide bitmaps."""

import argparse
import json
from pathlib import Path

from pptx import Presentation
from pptx.enum.shapes import MSO_SHAPE_TYPE
from pptx.oxml.ns import qn


def walk_shapes(shapes, scale=(1.0, 1.0), offset=(0.0, 0.0)):
    """Map unrotated shape bounds through enclosing group transforms."""
    for shape in shapes:
        x = offset[0] + shape.left * scale[0]
        y = offset[1] + shape.top * scale[1]
        width = shape.width * scale[0]
        height = shape.height * scale[1]
        if shape.shape_type != MSO_SHAPE_TYPE.GROUP:
            yield shape, (x, y, width, height)
            continue

        transform = shape.element.find(qn("p:grpSpPr")).find(qn("a:xfrm"))
        child_offset = transform.find(qn("a:chOff")) if transform is not None else None
        child_size = transform.find(qn("a:chExt")) if transform is not None else None
        if child_offset is None or child_size is None:
            yield from walk_shapes(shape.shapes, scale, offset)
            continue
        child_width = int(child_size.get("cx"))
        child_height = int(child_size.get("cy"))
        child_scale = (
            width / child_width if child_width else scale[0],
            height / child_height if child_height else scale[1],
        )
        child_origin = (
            x - int(child_offset.get("x")) * child_scale[0],
            y - int(child_offset.get("y")) * child_scale[1],
        )
        yield from walk_shapes(shape.shapes, child_scale, child_origin)


def clipped_ratio(bounds, slide_width, slide_height):
    x, y, width, height = bounds
    clipped_width = max(0, min(slide_width, x + width) - max(0, x))
    clipped_height = max(0, min(slide_height, y + height) - max(0, y))
    return clipped_width * clipped_height / (slide_width * slide_height)


def audit_slide(slide, number, width, height):
    counts = dict.fromkeys(
        ("native_text", "native_shapes", "charts", "tables", "images", "svg_assets", "raster_assets"), 0
    )
    image_assets = []
    editable_objects = 0
    for shape, bounds in walk_shapes(slide.shapes):
        tag = shape.element.tag
        # On a slide, populated picture placeholders also use p:pic.
        picture = tag == qn("p:pic")
        has_image_fill = bool(shape.element.xpath("./p:spPr/a:blipFill"))
        if picture or has_image_fill:
            svg = bool(shape.element.xpath(".//*[local-name()='svgBlip']"))
            counts["images"] += 1
            counts["svg_assets" if svg else "raster_assets"] += 1
            image_assets.append({
                "name": shape.name,
                "type": "svg_asset" if svg else "raster_asset",
                "slide_area_ratio": round(clipped_ratio(bounds, width, height), 4),
            })
        native_text = shape.has_text_frame and bool(shape.text_frame.text.strip())
        native_shape = tag == qn("p:cxnSp") or (
            tag == qn("p:sp")
            and shape.shape_type not in (MSO_SHAPE_TYPE.TEXT_BOX, MSO_SHAPE_TYPE.PLACEHOLDER)
        )
        counts["native_text"] += int(native_text)
        counts["native_shapes"] += int(native_shape)
        counts["charts"] += int(shape.has_chart)
        counts["tables"] += int(shape.has_table)
        editable_objects += int(native_text or native_shape or shape.has_chart or shape.has_table)

    if slide.element.xpath("./p:cSld/p:bg/p:bgPr/a:blipFill"):
        counts["images"] += 1
        counts["raster_assets"] += 1
        image_assets.append({"name": "Slide background", "type": "raster_asset", "slide_area_ratio": 1.0})

    large_rasters = [
        asset["name"] for asset in image_assets
        if asset["type"] == "raster_asset" and asset["slide_area_ratio"] >= 0.85
    ]
    return {
        "slide_number": number,
        **counts,
        "image_assets": image_assets,
        "raster_area_ratio_sum": round(sum(
            asset["slide_area_ratio"] for asset in image_assets if asset["type"] == "raster_asset"
        ), 4),
        "near_full_slide_rasters": large_rasters,
        "possible_flattened_slide": bool(large_rasters) and editable_objects <= 2,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("pptx", type=Path)
    args = parser.parse_args()
    deck = Presentation(args.pptx)
    if not deck.slides:
        parser.error("The presentation has no slides.")
    report = {
        "presentation": args.pptx.name,
        "slides": [
            audit_slide(slide, number, deck.slide_width, deck.slide_height)
            for number, slide in enumerate(deck.slides, start=1)
        ],
        "notes": [
            "Area uses unrotated bounds and excludes inherited master/layout assets.",
            "Summed areas may include overlap. Review flags against the source and element manifest.",
            "Table cells are represented by the table count. Review chart data and text manually.",
        ],
    }
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
