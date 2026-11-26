"""Compare one reconstructed slide render with its source image."""

import argparse
import json
from pathlib import Path

from PIL import Image, ImageChops, ImageOps, ImageStat


def load_rgb(path):
    with Image.open(path) as image:
        foreground = ImageOps.exif_transpose(image).convert("RGBA")
        background = Image.new("RGBA", foreground.size, "white")
        return Image.alpha_composite(background, foreground).convert("RGB")


def content_box(source_size, render_size, stretch):
    render_width, render_height = render_size
    if stretch:
        return 0, 0, render_width, render_height
    width, height = source_size
    scale = min(render_width / width, render_height / height)
    fitted_width = max(1, round(width * scale))
    fitted_height = max(1, round(height * scale))
    left = (render_width - fitted_width) // 2
    top = (render_height - fitted_height) // 2
    return left, top, left + fitted_width, top + fitted_height


def compare(source, render, output, stretch):
    box = content_box(source.size, render.size, stretch)
    aligned_render = render.crop(box)
    reference = source.resize(aligned_render.size, Image.Resampling.LANCZOS)
    difference = ImageChops.difference(reference, aligned_render)
    red, green, blue = difference.split()
    peak_difference = ImageChops.lighter(ImageChops.lighter(red, green), blue)
    heatmap = ImageOps.colorize(
        peak_difference, "#10162B", "#FF4B24", mid="#FAC94B", midpoint=96
    )

    output.mkdir(parents=True, exist_ok=True)
    render.save(output / "preview.png")
    comparison = Image.new("RGB", (reference.width * 2, reference.height))
    comparison.paste(reference, (0, 0))
    comparison.paste(aligned_render, (reference.width, 0))
    comparison.save(output / "comparison.png")
    Image.blend(reference, aligned_render, 0.5).save(output / "overlay.png")
    difference.save(output / "absolute_difference.png")
    heatmap.save(output / "diff.png")

    channel_means = ImageStat.Stat(difference).mean
    metrics = {
        "source_size_px": list(source.size),
        "render_size_px": list(render.size),
        "compared_render_box_px": list(box),
        "mae_0_to_255": sum(channel_means) / len(channel_means),
        "rgb_mean_absolute_difference_0_to_255": dict(zip(("r", "g", "b"), channel_means)),
        "ssim": None,
        "ssim_status": "not_run",
    }
    try:
        import numpy as np
        from skimage.metrics import structural_similarity
    except ImportError:
        metrics["ssim_status"] = "dependency_unavailable"
    else:
        window = min(7, reference.width, reference.height)
        if window >= 3:
            metrics["ssim"] = float(structural_similarity(
                np.asarray(reference),
                np.asarray(aligned_render),
                channel_axis=2,
                data_range=255,
                win_size=window if window % 2 else window - 1,
            ))
            metrics["ssim_status"] = "computed"
        else:
            metrics["ssim_status"] = "content_too_small"
    (output / "visual_metrics.json").write_text(
        json.dumps(metrics, indent=2) + "\n", encoding="utf-8"
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("render", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--stretch", action="store_true", help="Compare an image stretched to fill the slide.")
    args = parser.parse_args()
    compare(load_rgb(args.source), load_rgb(args.render), args.output, args.stretch)


if __name__ == "__main__":
    main()
