#!/usr/bin/env python3
"""
gen_cat_header.py - Mengonversi image/cat.jpg menjadi array C RGB565 (PROGMEM)
untuk uji tampilan nyata pada layar TFT 4.0" Sitronix ST7796S (480x320).
"""
import os
import sys
from PIL import Image

HERE = os.path.dirname(os.path.abspath(__file__))
SRC_IMG = os.path.normpath(os.path.join(HERE, "..", "..", "image", "cat.jpg"))
OUT_HDR = os.path.join(HERE, "cat_image.h")

TARGET_W = 280
TARGET_H = 280


def rgb888_to_rgb565(r: int, g: int, b: int) -> int:
    return ((r & 0xF8) << 8) | ((g & 0xFC) << 3) | (b >> 3)


def main():
    if not os.path.isfile(SRC_IMG):
        print(f"ERROR: berkas sumber tidak ditemukan: {SRC_IMG}", file=sys.stderr)
        sys.exit(1)

    img = Image.open(SRC_IMG).convert("RGB")
    img = img.resize((TARGET_W, TARGET_H), Image.Resampling.LANCZOS)
    pixels = list(img.get_flattened_data() if hasattr(img, "get_flattened_data") else img.getdata())

    vals = [rgb888_to_rgb565(r, g, b) for (r, g, b) in pixels]
    lines = [
        "/* Dihasilkan otomatis oleh gen_cat_header.py dari image/cat.jpg (RGB565) */",
        "#ifndef CAT_IMAGE_H",
        "#define CAT_IMAGE_H",
        "#include <stdint.h>",
        f"#define CAT_IMG_W {TARGET_W}",
        f"#define CAT_IMG_H {TARGET_H}",
        f"static const uint16_t CAT_IMG_RGB565[{TARGET_W * TARGET_H}] = {{",
    ]
    per_line = 12
    for i in range(0, len(vals), per_line):
        chunk = ", ".join(f"0x{v:04X}" for v in vals[i : i + per_line])
        lines.append(f"    {chunk},")
    lines.append("};")
    lines.append("#endif /* CAT_IMAGE_H */")

    with open(OUT_HDR, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
    print(f"Berhasil membuat {OUT_HDR} ({TARGET_W}x{TARGET_H}, {len(vals)*2:,} byte RGB565)")


if __name__ == "__main__":
    main()
