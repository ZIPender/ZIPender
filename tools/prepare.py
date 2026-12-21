#!/usr/bin/env python3
"""Turn the source art and fonts into the small files src/build.py embeds.

Run once, or again when a source picture changes; the outputs in src/img and src/fonts are committed, so
the daily GitHub Action never needs this script, Pillow, or the paths below.

    .venv/bin/python tools/prepare.py
"""
import io
import json
import math
import subprocess
import tempfile
import urllib.request
from pathlib import Path

from fontTools.ttLib import TTFont
from PIL import Image, ImageChops, ImageFilter, ImageSequence

ROOT = Path(__file__).resolve().parent.parent
IMG = ROOT / "src" / "img"
FONTS = ROOT / "src" / "fonts"

PERSO = Path("/mnt/fast2/projects/perso")
SYSTEM_FONTS = Path("/usr/share/fonts/TTF")
AVATAR_URL = "https://github.com/ZIPender.png?size=460"
# "New textures" from the Cobblemon Expeditions Modrinth gallery: every board tier, in game.
BOARDS_URL = "https://cdn.modrinth.com/data/HtRy1shF/images/bea23f7e67bb385ce6966fabd5f6525ec97a636a.png"
DEMO_GIF = PERSO / "3ds-projects/pkmn-randomizer-3ds-release/media/demo.gif"
# Frames of the demo GIF (as ImageMagick coalesces them) shown by the 3DS card, in order: pick a game, pick a
# style, roll a seed, randomizing at 30 % and 73 %, game ready, title screen. The first is also the still frame.
DEMO_FRAMES = [12, 20, 28, 76, 80, 84, 0]
# The Prison Expanded card plays lunch in the canteen: the Workshop gallery's Preview_lunch.gif (3 s of the trailer's
# 09_lunch_tables clip at 10 fps, the camera held still), cut at its own size to the card's 434 x 180 art shape around
# two full rows of tables and the food counter (x0, y0, x1, y1).
PRISON = PERSO / "Rimworld-Prison-Expanded"
LUNCH_GIF = PRISON / "branding/out/preview/Preview_lunch.gif"
LUNCH_CROP = (0, 48, 520, 264)
# The mod's Workshop icon without its transparent margin and black frame (8 px a side): the card's tile rounds it.
ICON_CROP = (8, 8, 120, 120)


def fetch(url):
    req = urllib.request.Request(url, headers={"User-Agent": "ZIPender-profile/1.0"})
    with urllib.request.urlopen(req, timeout=30) as r:
        return Image.open(io.BytesIO(r.read()))


def save(im, name, **kw):
    out = IMG / name
    im.save(out, "WEBP", method=6, **kw)
    print(f"  {name:28} {im.size[0]}x{im.size[1]}  {out.stat().st_size / 1024:.1f} KB")


def cover(im, w, h, focus=(0.5, 0.5)):
    """Scale `im` to fill w x h and crop the overflow around `focus` (fractions of the source)."""
    s = max(w / im.width, h / im.height)
    im = im.resize((round(im.width * s), round(im.height * s)), Image.LANCZOS)
    x = min(max(round(im.width * focus[0] - w / 2), 0), im.width - w)
    y = min(max(round(im.height * focus[1] - h / 2), 0), im.height - h)
    return im.crop((x, y, x + w, y + h))


def pixel_upscale(im, factor):
    return im.resize((im.width * factor, im.height * factor), Image.NEAREST)


def images():
    IMG.mkdir(parents=True, exist_ok=True)
    print("images")
    save(fetch(AVATAR_URL).convert("RGBA").resize((440, 440), Image.LANCZOS), "avatar.webp", quality=86)  # keeps its transparent background

    boards = fetch(BOARDS_URL).convert("RGB")
    save(cover(boards, 1040, 500, focus=(0.5, 0.42)), "cobblemon-boards.webp", quality=78)
    save(pixel_upscale(Image.open(PERSO / "Minecraft-Cobblemon-Expeditions/icon.png").convert("RGBA"), 1),
         "cobblemon-icon.webp", lossless=True)

    gif = Image.open(LUNCH_GIF)
    lunch = [f.convert("RGB").crop(LUNCH_CROP) for f in ImageSequence.Iterator(gif)]
    loop("prison-lunch", lunch, slot=gif.info["duration"] / 1000)
    save(Image.open(PRISON / "PrisonExpanded/About/ModIcon.png").convert("RGBA").crop(ICON_CROP), "prison-icon.webp",
         quality=90)

    media = PERSO / "3ds-projects/pkmn-randomizer-3ds-release/media"
    save(pixel_upscale(Image.open(media / "icon.png").convert("RGBA"), 3), "randomizer-icon.webp", lossless=True)
    with tempfile.TemporaryDirectory() as tmp:
        # Pillow composites partial GIF frames over the wrong background, so let ImageMagick coalesce them.
        subprocess.run(["magick", str(DEMO_GIF), "-coalesce", f"{tmp}/f_%03d.png"], check=True)
        for n, index in enumerate(DEMO_FRAMES):
            frame = Image.open(f"{tmp}/f_{index:03d}.png").convert("RGB")  # 800 x 980: both screens at 2x
            save(frame.resize((400, 490), Image.LANCZOS), f"randomizer-{n}.webp", quality=80)


def loop(name, frames, slot, level=28, columns=6):
    """A recording as build.py's art_loop plays it: the first frame as a still (<name>-scene.webp), then for each
    later frame only what changed since the one before, as transparent cells of one sheet (<name>.webp) that pile up
    until the loop starts over, and the timing in <name>.json. `slot` is how long each frame shows, in seconds."""
    shown = frames[0].copy()  # what the card shows so far: the still and every cell on top of it
    cells = []
    for frame in frames[1:]:
        # Compared with what is shown rather than with the frame before, so changes under `level` can't pile up; by the
        # channel that changed most, so a change of colour at the same brightness counts too.
        r, g, b = ImageChops.difference(frame, shown).split()
        changed = ImageChops.lighter(ImageChops.lighter(r, g), b).point(lambda v: 255 if v > level else 0)
        changed = changed.filter(ImageFilter.MaxFilter(3))
        cell = frame.copy()
        cell.putalpha(changed)
        cells.append(cell)
        shown.paste(frame, (0, 0), changed)
    w, h = frames[0].size
    sheet = Image.new("RGBA", (columns * w, math.ceil(len(cells) / columns) * h))
    for n, cell in enumerate(cells):
        sheet.paste(cell, (n % columns * w, n // columns * h))
    save(frames[0], f"{name}-scene.webp", quality=65)
    save(sheet, f"{name}.webp", quality=65)
    timing = {"scene": f"{name}-scene.webp", "sheet": f"{name}.webp", "size": [w, h], "columns": columns,
              "cells": len(cells), "slot": slot, "slots": len(frames)}
    (IMG / f"{name}.json").write_text(json.dumps(timing) + "\n")
    print(f"  {name}.json{'':16} {len(cells)} cells of {w}x{h}, {len(frames)} slots of {slot} s")


def fonts():
    """Ship the two weights the SVGs use as WOFF2. build.py subsets them per picture."""
    FONTS.mkdir(parents=True, exist_ok=True)
    print("fonts")
    for weight in ("Regular", "Bold"):
        src = SYSTEM_FONTS / f"JetBrainsMonoNLNerdFontMono-{weight}.ttf"
        font = TTFont(src)
        font.flavor = "woff2"
        out = FONTS / f"JetBrainsMonoNLNerdFontMono-{weight}.woff2"
        font.save(out)
        print(f"  {out.name:44} {out.stat().st_size / 1024:.0f} KB")


if __name__ == "__main__":
    images()
    fonts()
