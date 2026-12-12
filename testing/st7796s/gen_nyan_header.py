#!/usr/bin/env python3
"""
gen_nyan_header.py - Mengekstrak frame RGB565 dari videos/nyan_cat.mp4 untuk
pemutaran animasi video pada layar TFT 4.0" Sitronix ST7796S (480x320).

Di ESP32-WROOM-32E-N8 (8 MB Flash, tanpa PSRAM), video MP4 pra-konversi ke
urutan frame RGB565 (160x96 -> di-upscale 3x menjadi 480x288 penuh saat dikirim
lewat SPI CASET/RASET/RAMWR).
"""
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
SRC_VID = os.path.normpath(os.path.join(HERE, "..", "..", "videos", "nyan_cat.mp4"))
OUT_HDR = os.path.join(HERE, "nyan_video.h")

FRAME_W = 160
FRAME_H = 96
NUM_FRAMES = 24
FPS = 8
START_SEC = 5.0


def main():
    if not os.path.isfile(SRC_VID):
        print(f"ERROR: berkas video tidak ditemukan: {SRC_VID}", file=sys.stderr)
        sys.exit(1)

    # Crop area aktif Nyan Cat (bebas pillarbox hitam samping) lalu skala ke 160x96 RGB24
    vf = f"fps={FPS},crop=406:244:66:58,scale={FRAME_W}:{FRAME_H}:flags=area"
    cmd = [
        "ffmpeg", "-v", "error",
        "-ss", str(START_SEC),
        "-i", SRC_VID,
        "-vf", vf,
        "-frames:v", str(NUM_FRAMES),
        "-f", "rawvideo",
        "-pix_fmt", "rgb24",
        "pipe:1",
    ]
    raw = subprocess.check_output(cmd)
    frame_bytes = FRAME_W * FRAME_H * 3
    actual_frames = len(raw) // frame_bytes
    if actual_frames == 0:
        print("ERROR: gagal mengekstrak frame dari video.", file=sys.stderr)
        sys.exit(1)

    total_px = actual_frames * FRAME_W * FRAME_H
    lines = [
        "/* Dihasilkan otomatis oleh gen_nyan_header.py dari videos/nyan_cat.mp4 (RGB565) */",
        "#ifndef NYAN_VIDEO_H",
        "#define NYAN_VIDEO_H",
        "#include <stdint.h>",
        f"#define NYAN_VID_W      {FRAME_W}",
        f"#define NYAN_VID_H      {FRAME_H}",
        f"#define NYAN_VID_FRAMES {actual_frames}",
        f"#define NYAN_VID_FPS    {FPS}",
        f"static const uint16_t NYAN_VID_RGB565[{actual_frames}][{FRAME_W * FRAME_H}] = {{",
    ]

    for fi in range(actual_frames):
        lines.append("  {")
        base = fi * frame_bytes
        vals = []
        for i in range(0, frame_bytes, 3):
            r = raw[base + i]
            g = raw[base + i + 1]
            b = raw[base + i + 2]
            v = ((r & 0xF8) << 8) | ((g & 0xFC) << 3) | (b >> 3)
            vals.append(v)
        for j in range(0, len(vals), 16):
            chunk = ",".join(f"0x{x:04X}" for x in vals[j : j + 16])
            lines.append(f"    {chunk},")
        lines.append("  },")

    lines.append("};")
    lines.append("#endif /* NYAN_VIDEO_H */")

    with open(OUT_HDR, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
    print(
        f"Berhasil membuat {OUT_HDR} "
        f"({actual_frames} frame x {FRAME_W}x{FRAME_H}, {total_px * 2:,} byte RGB565)"
    )


if __name__ == "__main__":
    main()
