"""Draw the art for the EqVoice micro-bar button and write it into the addon folder as 32-bit TGA files.

    python tools/make_micro_art.py            writes eqvoice-addon/EqVoice/Micro{Up,Down}.tga and Voice{Speaking,Open,Known,Muted,Deafened}.tga (and the other pictures the panel draws)

The panel's shapes and icons are those of EqUpdater's Bubbles skin: Round.tga and Ring.tga are the corners of every rounded box, Bubble.tga is a rising
bubble, and the Icon*.tga are the launcher's line icons, drawn here from the same paths (equpdater/qtui/qml/EqUi/Glyphs.qml).

The 1.12 client wants uncompressed TGA with power-of-two sides. The frame is 32x64 like the client's own micro-button art: the
visible body is the lower 40 pixels and the top 18 are empty, so a 28x58 button lines up with the real ones. The glyph and the
slash are white (the slash has a black edge): the addon tints them with SetVertexColor to show the state.

The five Voice*.tga files are the little icons beside players' names (addon Icons.lua). Their pictures are Ollie's: 24 x 24 PNGs in
tools/art/voice-icons/, made 16 x 16 here (the 1.12 client wants power-of-two sides, and 16 is the size they are drawn at, so 1:1).

The files are generated, small and checked in, so the game never needs Pillow; this script only exists to make them again.
"""
from __future__ import annotations

import math
import re
import struct
import sys
from pathlib import Path

from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "eqvoice-addon" / "EqVoice"
SS = 8                                                   # supersampling: drawn 8x too big, then averaged down

ICONS = ROOT / "tools" / "art" / "voice-icons"
VOICE = {"VoiceSpeaking.tga": "speaking", "VoiceOpen.tga": "open", "VoiceKnown.tga": "known", "VoiceMuted.tga": "muted", "VoiceDeafened.tga": "deafened"}
# vol_high = speaking.png, vol_mid = open.png, vol_low = known.png (see addon Icons.lua)
# The launcher's line icons: 24 x 24 paths, stroke 2, round ends. The microphone is ours, in the same style (the launcher has none).
def _o(x, y, r):
    return "M%g %gA%g %g 0 1 1 %g %gA%g %g 0 1 1 %g %g" % (x + r, y, r, r, x - r, y, r, r, x + r, y)


GLYPHS = {
    "IconClose.tga": "M6 6L18 18M18 6L6 18",
    "IconDown.tga": "M6 9L12 15L18 9",
    "IconLeft.tga": "M15 6L9 12L15 18",
    "IconRight.tga": "M9 6L15 12L9 18",
    "IconCheck.tga": "M4.5 12.5L10 18L19.5 6.5",
    "IconMic.tga": "M12 3.5A3 3 0 0 1 15 6.5L15 11.5A3 3 0 0 1 9 11.5L9 6.5A3 3 0 0 1 12 3.5ZM5.5 11.5A6.5 6.5 0 0 0 18.5 11.5M12 18L12 21M8.5 21L15.5 21",
    "IconSound.tga": "M4 9.5L8 9.5L13 5L13 19L8 14.5L4 14.5ZM16.5 9C17.9 10.8 17.9 13.2 16.5 15",
    "IconFriends.tga": _o(9, 8, 4) + "M2 20.5C2 12.8 16 12.8 16 20.5M16 4.4C20.4 5.2 20.4 10.8 16 11.6M19 14.6C21 15.7 22 17.6 22 20.5",
    "IconChat.tga": "M4 4.5L20 4.5L20 16L11 16L6.5 20L6.5 16L4 16Z",
    "IconSliders.tga": "M4 7L12.5 7M17.5 7L20 7M4 17L6.5 17M11.5 17L20 17" + _o(15, 7, 2.3) + _o(9, 17, 2.3),
}
SHAPES = ("Round.tga", "Ring.tga", "Bubble.tga", "Knob.tga")
NAMES = ("MicroUp.tga", "MicroDown.tga", "Logo.tga", "VoiceX.tga") + SHAPES + tuple(sorted(GLYPHS)) + tuple(sorted(VOICE))


def write_tga(img: Image.Image, path: Path) -> None:
    """Uncompressed 32-bit TGA, origin bottom-left: the plainest form every 1.12 client reads."""
    img = img.convert("RGBA")
    w, h = img.size
    header = struct.pack("<BBBHHBHHHHBB", 0, 0, 2, 0, 0, 0, 0, 0, w, h, 32, 8)        # 8 = eight alpha bits, bottom-left origin
    rows = []
    px = img.load()
    for y in range(h - 1, -1, -1):
        rows.append(b"".join(struct.pack("BBBB", px[x, y][2], px[x, y][1], px[x, y][0], px[x, y][3]) for x in range(w)))
    path.write_bytes(header + b"".join(rows))


def read_tga(path: Path) -> Image.Image:
    data = path.read_bytes()
    idlen, cmap, kind, _, _, _, _, _, w, h, bpp, desc = struct.unpack("<BBBHHBHHHHBB", data[:18])
    assert kind == 2 and bpp == 32 and cmap == 0 and idlen == 0, "not the plain 32-bit TGA this script writes"
    img = Image.new("RGBA", (w, h))
    px, base = img.load(), 18
    top_left = bool(desc & 0x20)
    for row in range(h):
        y = row if top_left else h - 1 - row
        for x in range(w):
            b, g, r, a = data[base:base + 4]
            px[x, y] = (r, g, b, a)
            base += 4
    return img


def lerp(a, b, t):
    return tuple(int(round(a[i] + (b[i] - a[i]) * t)) for i in range(len(a)))


def frame(down: bool) -> Image.Image:
    W, H = 32, 64
    im = Image.new("RGBA", (W * SS, H * SS), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    x0, y0, x1, y1 = 2, 23, 30, 62                                   # the visible body: 28 x 39
    if down:
        x0, y0, x1, y1 = x0 + 0, y0 + 1, x1 - 0, y1 + 0
    r = 5 * SS

    def box(inset, fill):
        d.rounded_rectangle(((x0 + inset) * SS, (y0 + inset) * SS, (x1 - inset) * SS - 1, (y1 - inset) * SS - 1), radius=max(1, r - inset * SS), fill=fill)

    box(0, (0, 0, 0, 235))                                           # dark outline
    top, bottom = ((18, 15, 12), (10, 8, 7)) if down else ((52, 45, 36), (24, 20, 16))
    edge_hi, edge_lo = ((120, 92, 38), (66, 48, 20)) if down else ((196, 156, 70), (104, 76, 30))
    # the bronze rim: a vertical gradient laid down one row at a time, clipped to the rounded rectangle by a mask
    rim = Image.new("RGBA", im.size, (0, 0, 0, 0))
    rd = ImageDraw.Draw(rim)
    for yy in range(y0 * SS, y1 * SS):
        t = (yy - y0 * SS) / float((y1 - y0) * SS)
        rd.line(((x0 * SS, yy), (x1 * SS, yy)), fill=lerp(edge_hi, edge_lo, t) + (255,))
    mask = Image.new("L", im.size, 0)
    ImageDraw.Draw(mask).rounded_rectangle((x0 * SS + SS, y0 * SS + SS, x1 * SS - SS - 1, y1 * SS - SS - 1), radius=r - SS, fill=255)
    im.paste(rim, (0, 0), mask)
    # the face, inside the rim
    face = Image.new("RGBA", im.size, (0, 0, 0, 0))
    fd = ImageDraw.Draw(face)
    for yy in range(y0 * SS, y1 * SS):
        t = (yy - y0 * SS) / float((y1 - y0) * SS)
        fd.line(((x0 * SS, yy), (x1 * SS, yy)), fill=lerp(top, bottom, t) + (255,))
    fmask = Image.new("L", im.size, 0)
    ImageDraw.Draw(fmask).rounded_rectangle((x0 * SS + 3 * SS, y0 * SS + 3 * SS, x1 * SS - 3 * SS - 1, y1 * SS - 3 * SS - 1), radius=max(1, r - 3 * SS), fill=255)
    im.paste(face, (0, 0), fmask)
    # a one-pixel bevel inside the face: light on top when up, on the bottom when pressed
    bev = (255, 240, 200, 70)
    if down:
        d.line(((x0 + 4) * SS, (y1 - 4) * SS, (x1 - 4) * SS, (y1 - 4) * SS), fill=bev, width=SS // 2)
    else:
        d.line(((x0 + 4) * SS, (y0 + 4) * SS, (x1 - 4) * SS, (y0 + 4) * SS), fill=bev, width=SS // 2)
    return im.resize((W, H), Image.LANCZOS)


def voice_icon(name: str) -> Image.Image:
    """One of the five pictures, 24 x 24 grey on clear, as a 32 x 32 texture (big over a nameplate, scaled down by the client in the small places).
    Only the alpha is resized, so the grey stays one clean colour
    (resizing the colours of the clear pixels too would put a dark fringe round the edge)."""
    src = Image.open(ICONS / (name + ".png")).convert("RGBA")
    px = src.load()
    solid = [px[x, y][:3] for x in range(src.size[0]) for y in range(src.size[1]) if px[x, y][3] > 200]
    colour = tuple(sum(c[i] for c in solid) // max(1, len(solid)) for i in range(3)) if solid else (227, 227, 227)
    out = Image.new("RGBA", (32, 32), colour + (0,))
    out.putalpha(src.getchannel("A").resize((32, 32), Image.LANCZOS))
    return out


def voice_x() -> Image.Image:
    """32 x 32, the same grey as the other voice pictures: a heavy cross with rounded ends (EqVoice is not connected; the addon tints it red)."""
    big = Image.new("L", (32 * SS, 32 * SS), 0)
    d = ImageDraw.Draw(big)
    a, b, wd = 8 * SS, 24 * SS, int(4.6 * SS)
    d.line([a, a, b, b], fill=255, width=wd)
    d.line([a, b, b, a], fill=255, width=wd)
    for p in ((a, a), (b, b), (a, b), (b, a)):
        d.ellipse([p[0] - wd / 2, p[1] - wd / 2, p[0] + wd / 2, p[1] + wd / 2], fill=255)
    img = Image.new("RGBA", (32, 32), (227, 227, 227, 0))
    img.putalpha(big.resize((32, 32), Image.LANCZOS))
    return img


def _arc(x0, y0, r, large, sweep, x1, y1) -> list:
    """Points along an SVG circle arc (both radii are the same in every icon)."""
    d = math.hypot(x1 - x0, y1 - y0)
    r = max(r, d / 2)
    h = math.sqrt(max(0.0, r * r - d * d / 4)) * (1 if large == sweep else -1)
    cx, cy = (x0 + x1) / 2 + h * (y1 - y0) / d, (y0 + y1) / 2 - h * (x1 - x0) / d
    a0, a1 = math.atan2(y0 - cy, x0 - cx), math.atan2(y1 - cy, x1 - cx)
    if sweep and a1 <= a0:
        a1 += 2 * math.pi
    if not sweep and a1 >= a0:
        a1 -= 2 * math.pi
    return [(cx + r * math.cos(a0 + (a1 - a0) * i / 24), cy + r * math.sin(a0 + (a1 - a0) * i / 24)) for i in range(1, 25)]


def strokes(path: str) -> list:
    """The lines of an SVG path with absolute M, L, C, A and Z: lists of points."""
    out, pts = [], []
    for cmd, rest in re.findall(r"([MLCAZ])([^MLCAZ]*)", path):
        n = [float(v) for v in rest.split()]
        if cmd == "M":
            pts = [(n[0], n[1])]
            out.append(pts)
        elif cmd == "L":
            pts.append((n[0], n[1]))
        elif cmd == "A":
            pts += _arc(*pts[-1], n[0], n[3] == 1, n[4] == 1, n[5], n[6])
        elif cmd == "C":
            p = [pts[-1], (n[0], n[1]), (n[2], n[3]), (n[4], n[5])]
            pts += [tuple(sum(w * q[k] for w, q in zip(((1 - t) ** 3, 3 * t * (1 - t) ** 2, 3 * t * t * (1 - t), t ** 3), p)) for k in (0, 1))
                    for t in (i / 24 for i in range(1, 25))]
        else:
            pts.append(pts[0])
    return out


def white(mask: Image.Image, size: int) -> Image.Image:
    img = Image.new("RGBA", (size, size), (255, 255, 255, 0))
    img.putalpha(mask.resize((size, size), Image.LANCZOS))
    return img


def glyph(path: str) -> Image.Image:
    """One line icon, white, 32 x 32 (drawn at 12 to 22 in the game)."""
    k = 32 * SS / 24.0
    big = Image.new("L", (32 * SS, 32 * SS), 0)
    d = ImageDraw.Draw(big)
    for pts in strokes(path):
        pts = [(x * k, y * k) for x, y in pts]
        d.line(pts, fill=255, width=int(2 * k), joint="curve")
        for x, y in pts:
            d.ellipse([x - k, y - k, x + k, y + k], fill=255)
    return white(big, 32)


def ring(width: float) -> Image.Image:
    """A circle's outline, white, 32 x 32: four quarters of it are the corners of a card's edge, the whole of it is a bubble."""
    big = Image.new("L", (32 * SS, 32 * SS), 0)
    d = ImageDraw.Draw(big)
    d.ellipse([0, 0, 32 * SS - 1, 32 * SS - 1], fill=255)
    w = width * SS
    d.ellipse([w, w, 32 * SS - 1 - w, 32 * SS - 1 - w], fill=0)
    return white(big, 32)


def disc(size: int) -> Image.Image:
    """A disc that fills its square exactly, white: the corners of every filled box, and the slider's knob."""
    big = Image.new("L", (size * SS, size * SS), 0)
    ImageDraw.Draw(big).ellipse([0, 0, size * SS - 1, size * SS - 1], fill=255)
    return white(big, size)


def make(out: Path = OUT) -> list:
    out.mkdir(parents=True, exist_ok=True)
    arts = {"MicroUp.tga": frame(False), "MicroDown.tga": frame(True)}
    arts.update({tga: voice_icon(png) for tga, png in VOICE.items()})
    arts.update({tga: glyph(path) for tga, path in GLYPHS.items()})
    arts["Knob.tga"], arts["Round.tga"] = disc(16), disc(32)
    arts["Ring.tga"], arts["Bubble.tga"] = ring(32 / 24.0), ring(2)                 # a card's corner is 12 pixels: its edge comes out one pixel wide
    arts["VoiceX.tga"] = voice_x()
    arts["Logo.tga"] = Image.open(ICONS.parent / "eqvoice-logo.png").convert("RGBA").resize((64, 64), Image.LANCZOS)      # the panel's header: EqUpdater's icon
    for name, img in arts.items():
        write_tga(img, out / name)
    return [out / n for n in NAMES]


def main(argv: list) -> int:
    files = make()
    for f in files:
        print("wrote", f, f.stat().st_size, "bytes")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
