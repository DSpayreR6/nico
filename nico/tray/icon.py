"""The tray icon of NiCo Tray: NiCo's own icon, only the N takes the colour
of the state (Martin, 2026-12-20). The two gear pieces and the blue
background stay as they are; "white" is the icon unchanged.

Made at run time from the one icon file (nico-256.png), so there is no second
picture to keep in step. Pure Python: a small PNG reader (8-bit RGBA/RGB,
not interlaced - what assets/icons holds), the N found as the largest white
area, then scaled down for the tray. Results are cached per colour.
"""
from __future__ import annotations

import struct
import zlib
from collections import deque
from pathlib import Path

COLORS = {
    "grey":   (0x9c, 0xa0, 0xb0),
    "green":  (0x40, 0xb0, 0x30),
    "yellow": (0xf0, 0xa0, 0x20),
    "red":    (0xe0, 0x30, 0x40),
}
SIZES = (16, 22, 32, 48)

_HERE = Path(__file__).resolve()
CANDIDATES = (
    # installed package: $out/lib/nico/nico/tray/icon.py -> $out/share/icons
    _HERE.parents[4] / "share" / "icons" / "hicolor" / "256x256" / "apps" / "nico.png",
    # source tree
    _HERE.parents[2] / "assets" / "icons" / "nico-256.png",
)


def read_png(data: bytes) -> tuple[int, int, list]:
    """Rows of (r, g, b, a) tuples."""
    if data[:8] != b"\x89PNG\r\n\x1a\n":
        raise ValueError("not a PNG")
    i, idat, w = 8, b"", 0
    while i < len(data):
        n, kind = struct.unpack(">I4s", data[i:i + 8])
        chunk = data[i + 8:i + 8 + n]
        i += 12 + n
        if kind == b"IHDR":
            w, h, depth, ctype, _c, _f, inter = struct.unpack(">IIBBBBB", chunk)
            if depth != 8 or ctype not in (2, 6) or inter:
                raise ValueError("unsupported PNG")
        elif kind == b"IDAT":
            idat += chunk
    bpp = 4 if ctype == 6 else 3
    raw, stride = zlib.decompress(idat), w * bpp
    rows, prev, pos = [], bytearray(stride), 0
    for _y in range(h):
        f, line = raw[pos], bytearray(raw[pos + 1:pos + 1 + stride])
        pos += 1 + stride
        for x in range(stride):
            a = line[x - bpp] if x >= bpp else 0
            up = prev[x]
            c = prev[x - bpp] if x >= bpp else 0
            if f == 1:
                line[x] = (line[x] + a) & 255
            elif f == 2:
                line[x] = (line[x] + up) & 255
            elif f == 3:
                line[x] = (line[x] + (a + up) // 2) & 255
            elif f == 4:
                pa, pb, pc = abs(up - c), abs(a - c), abs(a + up - 2 * c)
                pr = a if pa <= pb and pa <= pc else (up if pb <= pc else c)
                line[x] = (line[x] + pr) & 255
        rows.append([tuple(line[x * bpp:x * bpp + bpp]) + ((255,) if bpp == 3 else ())
                     for x in range(w)])
        prev = line
    return w, h, rows


def _lum(p) -> float:
    return 0.3 * p[0] + 0.59 * p[1] + 0.11 * p[2]


def n_mask(w: int, h: int, px: list) -> list:
    """The N: the largest connected white area, grown by 2 px so its soft
    edge changes colour with it."""
    white = [[_lum(p) > 140 for p in row] for row in px]
    seen = [[False] * w for _ in range(h)]
    best: list = []
    for y in range(h):
        for x in range(w):
            if white[y][x] and not seen[y][x]:
                seen[y][x] = True
                q, area = deque([(x, y)]), []
                while q:
                    a, b = q.popleft()
                    area.append((a, b))
                    for u, v in ((a + 1, b), (a - 1, b), (a, b + 1), (a, b - 1)):
                        if 0 <= u < w and 0 <= v < h and white[v][u] and not seen[v][u]:
                            seen[v][u] = True
                            q.append((u, v))
                if len(area) > len(best):
                    best = area
    mask = [[False] * w for _ in range(h)]
    for a, b in best:
        mask[b][a] = True
    # grow: separable 5x5 max
    row = [[any(r[max(0, x - 2):x + 3]) for x in range(w)] for r in mask]
    return [[any(row[v][x] for v in range(max(0, y - 2), min(h, y + 3))) for x in range(w)]
            for y in range(h)]


def recolor(px: list, mask: list, color: str) -> list:
    if color == "white":
        return px
    target = COLORS[color]
    out = []
    for prow, mrow in zip(px, mask):
        row = []
        for p, m in zip(prow, mrow):
            if m:
                k = max(0.0, min(1.0, (_lum(p) - 40) / 180))   # white -> colour, edge blends
                row.append(tuple(int(p[i] + (target[i] - p[i]) * k) for i in range(3)) + (p[3],))
            else:
                row.append(p)
        out.append(row)
    return out


def scale(w: int, h: int, px: list, n: int) -> bytes:
    """Area average down to n x n, as ARGB32 in network byte order."""
    out = bytearray()
    for ty in range(n):
        y0, y1 = ty * h // n, max(ty * h // n + 1, (ty + 1) * h // n)
        for tx in range(n):
            x0, x1 = tx * w // n, max(tx * w // n + 1, (tx + 1) * w // n)
            r = g = b = a = 0
            for y in range(y0, y1):
                for p in px[y][x0:x1]:
                    r += p[0] * p[3]; g += p[1] * p[3]; b += p[2] * p[3]; a += p[3]
            cnt = (y1 - y0) * (x1 - x0)
            if a:
                out += bytes((a // cnt, r // a, g // a, b // a))
            else:
                out += b"\x00\x00\x00\x00"
    return bytes(out)


class Icons:
    """Pixmaps per colour for the tray (a(iiay)), made on first use."""

    def __init__(self, path: Path | None = None):
        self._cache: dict = {}
        self._src = None
        for p in ([path] if path else CANDIDATES):
            try:
                w, h, px = read_png(p.read_bytes())  # outside-config
            except (OSError, ValueError):
                continue
            self._src = (w, h, px, n_mask(w, h, px))
            break

    @property
    def available(self) -> bool:
        return self._src is not None

    def pixmaps(self, color: str) -> list:
        if color not in self._cache:
            w, h, px, mask = self._src
            img = recolor(px, mask, color)
            self._cache[color] = [(n, n, scale(w, h, img, n)) for n in SIZES]
        return self._cache[color]
