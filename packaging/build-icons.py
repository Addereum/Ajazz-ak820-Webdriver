#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-only
"""Generate 64x64 active/inactive tray icons from public/icon-512.png."""

import os
import shutil
import sys

def main() -> None:
    if len(sys.argv) != 3:
        print(f"Usage: {sys.argv[0]} <src_png> <out_dir>", file=sys.stderr)
        sys.exit(1)

    src, out_dir = sys.argv[1], sys.argv[2]
    os.makedirs(out_dir, exist_ok=True)

    try:
        from PIL import Image, ImageDraw, ImageOps

        img = Image.open(src).convert("RGBA")
        w, h = img.size

        active = img.copy()
        ImageDraw.Draw(active).ellipse(
            [w - 140, h - 140, w - 20, h - 20],
            fill=(46, 204, 113, 255),
            outline=(255, 255, 255, 255),
            width=16,
        )
        active.resize((64, 64), Image.Resampling.LANCZOS).save(
            os.path.join(out_dir, "ak820-active.png")
        )

        gray = ImageOps.grayscale(img.convert("RGB"))
        alpha = img.split()[3].point(lambda p: int(p * 0.45))
        inactive = Image.merge("RGBA", (gray, gray, gray, alpha))
        ImageDraw.Draw(inactive).ellipse(
            [w - 140, h - 140, w - 20, h - 20],
            fill=(231, 76, 60, 255),
            outline=(255, 255, 255, 255),
            width=16,
        )
        inactive.resize((64, 64), Image.Resampling.LANCZOS).save(
            os.path.join(out_dir, "ak820-inactive.png")
        )
    except ImportError:
        shutil.copyfile(src, os.path.join(out_dir, "ak820-active.png"))
        shutil.copyfile(src, os.path.join(out_dir, "ak820-inactive.png"))


if __name__ == "__main__":
    main()
