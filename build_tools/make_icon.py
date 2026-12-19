from __future__ import annotations

from pathlib import Path
from PIL import Image, ImageDraw, ImageFont


def generate_app_icon(out_path: Path) -> None:
    out_path.parent.mkdir(parents=True, exist_ok=True)
    size = 512
    im = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(im)

    # Outer dark Kindle chassis rounded rectangle
    draw.rounded_rectangle([24, 24, size - 24, size - 24], radius=96, fill=(30, 29, 26, 255))
    # Subtle warm jade accent ring
    draw.rounded_rectangle(
        [44, 44, size - 44, size - 44],
        radius=78,
        outline=(39, 88, 74, 255),
        width=12,
    )
    # Inner warm E-Ink paper screen
    draw.rounded_rectangle([84, 78, size - 84, size - 118], radius=34, fill=(245, 242, 235, 255))

    # Subtle manga panel lines inside the E-Ink screen
    draw.rectangle([108, 102, size - 108, 206], outline=(190, 184, 170, 255), width=6)
    draw.rectangle([108, 224, 246, size - 142], outline=(190, 184, 170, 255), width=6)
    draw.rectangle([264, 224, size - 108, size - 142], outline=(190, 184, 170, 255), width=6)

    # Bold "K3" monogram centered over the E-Ink screen
    font = None
    for fp in (
        r"C:\Windows\Fonts\segoeuib.ttf",
        r"C:\Windows\Fonts\arialbd.ttf",
        r"C:\Windows\Fonts\msyhbd.ttc",
    ):
        if Path(fp).exists():
            try:
                font = ImageFont.truetype(fp, 170)
                break
            except Exception:
                continue
    if font is None:
        font = ImageFont.load_default()

    text = "K3"
    bbox = draw.textbbox((0, 0), text, font=font)
    tw, th = bbox[2] - bbox[0], bbox[3] - bbox[1]
    tx = (size - tw) // 2 - bbox[0]
    ty = 78 + ((size - 196) - th) // 2 - bbox[1]
    draw.text((tx, ty), text, fill=(39, 88, 74, 255), font=font)

    # Minimal Kindle bottom pill indicator
    draw.rounded_rectangle([206, size - 88, size - 206, size - 68], radius=10, fill=(110, 106, 98, 255))

    im.save(
        out_path,
        format="ICO",
        sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)],
    )


if __name__ == "__main__":
    generate_app_icon(Path(__file__).resolve().parent.parent / "assets" / "icon.ico")
    print("Icon generated successfully.")
