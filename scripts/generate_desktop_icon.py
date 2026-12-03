"""Generate crisp desktop icons (.ico for Windows and .iconset PNGs for macOS)."""
from __future__ import annotations

import argparse
from pathlib import Path
from PIL import Image, ImageDraw


def _render_rounded_square(src_path: Path, size: int = 1024) -> Image.Image:
    img = Image.open(src_path).convert("RGBA")
    img = img.resize((size, size), Image.Resampling.LANCZOS)

    # Subtle squircle / rounded corners (~21% radius) for clean Windows 11 & macOS Dock aesthetic
    radius = int(size * 0.21)
    mask = Image.new("L", (size, size), 0)
    draw = ImageDraw.Draw(mask)
    draw.rounded_rectangle([(0, 0), (size - 1, size - 1)], radius=radius, fill=255)

    out = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    out.paste(img, (0, 0), mask)
    return out


def make_rounded_icon(src_path: Path, dst_path: Path) -> None:
    out = _render_rounded_square(src_path, size=512)
    dst_path.parent.mkdir(parents=True, exist_ok=True)
    ico_sizes = [(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)]
    out.save(dst_path, format="ICO", sizes=ico_sizes)
    print(f"Generated {dst_path} ({dst_path.stat().st_size} bytes)")


def make_macos_iconset(src_path: Path, iconset_dir: Path) -> None:
    base = _render_rounded_square(src_path, size=1024)
    iconset_dir.mkdir(parents=True, exist_ok=True)
    specs = [
        ("icon_16x16.png", 16),
        ("icon_16x16@2x.png", 32),
        ("icon_32x32.png", 32),
        ("icon_32x32@2x.png", 64),
        ("icon_128x128.png", 128),
        ("icon_128x128@2x.png", 256),
        ("icon_256x256.png", 256),
        ("icon_256x256@2x.png", 512),
        ("icon_512x512.png", 512),
        ("icon_512x512@2x.png", 1024),
    ]
    for filename, dim in specs:
        resized = base if dim == 1024 else base.resize((dim, dim), Image.Resampling.LANCZOS)
        resized.save(iconset_dir / filename, format="PNG")
    print(f"Generated macOS iconset at {iconset_dir} ({len(specs)} PNGs)")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Generate Dreamina Studio desktop icons.")
    parser.add_argument(
        "--macos-iconset",
        type=Path,
        default=None,
        help="Optional output .iconset directory for macOS PNG icons.",
    )
    args = parser.parse_args()

    repo = Path(__file__).resolve().parent.parent
    src = repo / "public" / "icons" / "icon-512.png"
    if not src.is_file():
        src = repo / "public" / "dreamina-logo-192.png"

    if args.macos_iconset:
        make_macos_iconset(src, args.macos_iconset)
    else:
        dst = repo / "desktop" / "assets" / "dreamina.ico"
        make_rounded_icon(src, dst)
