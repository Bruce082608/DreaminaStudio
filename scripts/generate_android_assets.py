"""Generate Dreamina Studio Android adaptive launcher icons and splash screens."""
from pathlib import Path
from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parent.parent
RES = ROOT / "android" / "app" / "src" / "main" / "res"


def make_round(img: Image.Image, size: int) -> Image.Image:
    resized = img.resize((size, size), Image.Resampling.LANCZOS)
    mask = Image.new("L", (size, size), 0)
    ImageDraw.Draw(mask).ellipse((0, 0, size - 1, size - 1), fill=255)
    out = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    out.paste(resized, (0, 0), mask)
    return out


def make_foreground(img: Image.Image, size: int) -> Image.Image:
    # Adaptive icon foreground: 108dp canvas with safe zone ~66% center
    canvas = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    inner = int(round(size * 0.66))
    resized = img.resize((inner, inner), Image.Resampling.LANCZOS)
    radius = max(8, inner // 5)
    mask = Image.new("L", (inner, inner), 0)
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, inner - 1, inner - 1), radius=radius, fill=255)
    offset = (size - inner) // 2
    canvas.paste(resized, (offset, offset), mask)
    return canvas


def make_splash(icon: Image.Image, w: int, h: int, bg_rgb=(246, 246, 244)) -> Image.Image:
    canvas = Image.new("RGBA", (w, h), (*bg_rgb, 255))
    logo_sz = int(min(w, h) * 0.24)
    logo = icon.resize((logo_sz, logo_sz), Image.Resampling.LANCZOS)
    rad = max(8, logo_sz // 5)
    mask = Image.new("L", (logo_sz, logo_sz), 0)
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, logo_sz - 1, logo_sz - 1), radius=rad, fill=255)
    canvas.paste(logo, ((w - logo_sz) // 2, (h - logo_sz) // 2), mask)
    return canvas.convert("RGB")


def main() -> None:
    icon = Image.open(ROOT / "public" / "icons" / "icon-512.png").convert("RGBA")
    maskable = Image.open(ROOT / "public" / "icons" / "maskable-512.png").convert("RGBA")

    r, g, b, _ = maskable.getpixel((4, 4))
    bg_hex = f"#{r:02x}{g:02x}{b:02x}"
    print(f"Adaptive icon background color: {bg_hex}")

    bg_xml = (
        '<?xml version="1.0" encoding="utf-8"?>\n'
        "<resources>\n"
        f'    <color name="ic_launcher_background">{bg_hex}</color>\n'
        "</resources>\n"
    )
    (RES / "values" / "ic_launcher_background.xml").write_text(bg_xml, encoding="utf-8")

    mipmaps = {
        "mipmap-mdpi": (48, 108),
        "mipmap-hdpi": (72, 162),
        "mipmap-xhdpi": (96, 216),
        "mipmap-xxhdpi": (144, 324),
        "mipmap-xxxhdpi": (192, 432),
    }

    for folder, (legacy_sz, fg_sz) in mipmaps.items():
        out_dir = RES / folder
        out_dir.mkdir(parents=True, exist_ok=True)
        icon.resize((legacy_sz, legacy_sz), Image.Resampling.LANCZOS).save(out_dir / "ic_launcher.png")
        make_round(maskable, legacy_sz).save(out_dir / "ic_launcher_round.png")
        make_foreground(icon, fg_sz).save(out_dir / "ic_launcher_foreground.png")

    splashes = {
        "drawable": (480, 800),
        "drawable-port-mdpi": (320, 480),
        "drawable-port-hdpi": (480, 800),
        "drawable-port-xhdpi": (720, 1280),
        "drawable-port-xxhdpi": (960, 1600),
        "drawable-port-xxxhdpi": (1280, 1920),
        "drawable-land-mdpi": (480, 320),
        "drawable-land-hdpi": (800, 480),
        "drawable-land-xhdpi": (1280, 720),
        "drawable-land-xxhdpi": (1600, 960),
        "drawable-land-xxxhdpi": (1920, 1280),
    }
    for folder, (w, h) in splashes.items():
        out_dir = RES / folder
        out_dir.mkdir(parents=True, exist_ok=True)
        make_splash(icon, w, h, (246, 246, 244)).save(out_dir / "splash.png", optimize=True)

    # Dark-mode splash variant for night theme devices
    night_dir = RES / "drawable-night"
    night_dir.mkdir(parents=True, exist_ok=True)
    make_splash(icon, 720, 1280, (23, 23, 22)).save(night_dir / "splash.png", optimize=True)

    print("Generated all Dreamina Studio Android icons and splash assets.")


if __name__ == "__main__":
    main()
