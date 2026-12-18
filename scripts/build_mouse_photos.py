"""Transforme les téléchargements de scripts/fetch_mouse_photos.py en photos livrées avec l'application web.

    pip install pillow
    python scripts/build_mouse_photos.py

Pour chaque produit, il garde un candidat (scripts/mouse_photo_choices.json peut en nommer un autre, ou "none"
quand chaque candidat est faux), le rogne, rend transparent un fond blanc uni pour que la souris se pose sur
le thème sombre, et écrit ui/public/mice/<product_id>.webp (480 px max) plus ui/src/lib/mouse-photos.json
(quels produits ont une photo, et d'où elle vient).
"""

from __future__ import annotations

import json
from collections import deque
from pathlib import Path

from PIL import Image, ImageChops, ImageFilter

ROOT = Path(__file__).resolve().parent.parent
RAW = ROOT / "ui" / "mouse-photos-raw"
OUT = ROOT / "ui" / "public" / "mice"
CREDITS = ROOT / "ui" / "src" / "lib" / "mouse-photos.json"
CHOICES = ROOT / "scripts" / "mouse_photo_choices.json"
SIZE = 480


def load(path: Path) -> Image.Image:
    img = Image.open(path)
    img.load()
    if img.mode in ("P", "LA", "L", "CMYK", "I;16"):
        img = img.convert("RGBA")
    return img.convert("RGBA")


def white_to_transparent(img: Image.Image, tolerance: int = 18) -> Image.Image:
    """Remplissage par diffusion depuis les bords : les pixels presque blancs qui touchent le bord deviennent
    transparents."""
    rgb = img.convert("RGB")
    w, h = rgb.size
    px = rgb.load()
    alpha = img.getchannel("A").copy()
    ap = alpha.load()

    def whiteish(x: int, y: int) -> bool:
        r, g, b = px[x, y]
        return ap[x, y] > 0 and min(r, g, b) >= 255 - tolerance and max(r, g, b) - min(r, g, b) < 12

    border = [(x, 0) for x in range(w)] + [(x, h - 1) for x in range(w)]
    border += [(0, y) for y in range(h)] + [(w - 1, y) for y in range(h)]
    white_border = sum(whiteish(x, y) for x, y in border)
    if white_border < 0.6 * len(border):  # pas une simple photo studio sur fond blanc : garder la photo telle quelle
        return img
    seen = bytearray(w * h)
    queue = deque(p for p in border if whiteish(*p))
    for x, y in queue:
        seen[y * w + x] = 1
    while queue:
        x, y = queue.popleft()
        ap[x, y] = 0
        for nx, ny in ((x + 1, y), (x - 1, y), (x, y + 1), (x, y - 1)):
            if 0 <= nx < w and 0 <= ny < h and not seen[ny * w + nx] and whiteish(nx, ny):
                seen[ny * w + nx] = 1
                queue.append((nx, ny))
    alpha = alpha.filter(ImageFilter.GaussianBlur(0.8))  # adoucir le bord découpé
    out = img.copy()
    out.putalpha(alpha)
    return out


def trim(img: Image.Image) -> Image.Image:
    bbox = img.getchannel("A").getbbox()
    if bbox and img.getchannel("A").getextrema()[0] == 0:
        img = img.crop(bbox)
    else:  # opaque : rogner une bordure uniforme s'il y en a une
        bg = Image.new("RGB", img.size, img.convert("RGB").getpixel((0, 0)))
        diff = ImageChops.difference(img.convert("RGB"), bg).convert("L").point(lambda v: 255 if v > 20 else 0)
        box = diff.getbbox()
        if box:
            img = img.crop(box)
    return img


def build(path: Path) -> Image.Image:
    img = load(path)
    img.thumbnail((SIZE * 2, SIZE * 2))  # remplissage par diffusion sur une taille raisonnable
    img = trim(white_to_transparent(img))
    pad = max(img.size) // 20
    canvas = Image.new("RGBA", (img.width + 2 * pad, img.height + 2 * pad), (0, 0, 0, 0))
    if img.getchannel("A").getextrema()[0] == 255:  # photo opaque : pas de marge, pas de transparence à montrer
        canvas = img
    else:
        canvas.paste(img, (pad, pad), img)
    canvas.thumbnail((SIZE, SIZE))
    return canvas


def main() -> int:
    sources = json.loads((RAW / "sources.json").read_text(encoding="utf-8"))
    choices = json.loads(CHOICES.read_text(encoding="utf-8")) if CHOICES.exists() else {}
    OUT.mkdir(parents=True, exist_ok=True)
    credits: dict[str, dict] = {}
    for entry in sources:
        pid = str(entry["product_id"])
        target = OUT / f"{pid}.webp"
        choice = choices.get(pid, 0)
        cands = entry["candidates"]
        if choice == "none" or not cands:
            target.unlink(missing_ok=True)
            continue
        cand = cands[choice] if isinstance(choice, int) else next(c for c in cands if c["file"] == choice)
        try:
            build(RAW / cand["file"]).save(target, "WEBP", quality=82, method=6)
        except Exception as exc:  # téléchargement illisible : pas de photo, le dessin reste
            print(f"{pid}: {cand['file']} skipped ({exc})")
            target.unlink(missing_ok=True)
            continue
        credits[pid] = {"source": cand["url"], "origin": "manufacturer" if cand["from"] == "manufacturer" else "search"}
    ordered = dict(sorted(credits.items(), key=lambda kv: int(kv[0])))
    CREDITS.write_text(json.dumps(ordered, indent=1) + "\n", encoding="utf-8")
    print(f"{len(credits)} photos in {OUT.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
