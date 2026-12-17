"""A stroke ("vector") font, like the lettering on the old vector cabinets.

Each glyph is a few line strokes on a 4 x 6 grid (x right, y down; the
baseline is y = 6). A stroke is a run of two-digit points "xy", so "0040"
is a line from (0, 0) to (4, 0). Lowercase letters are drawn as capitals.

`Font` is a drop-in for the `render()` part of pygame.font.Font. It draws in
the vector font or the ordinary system font depending on the module setting
STYLE ("vector" or "classic"), which can be changed at any time.
"""
from __future__ import annotations

import pygame

STYLE = "vector"

GLYPHS = {
    "A": "060110304146 0343",
    "B": "06003041423303 3344453606",
    "C": "401001051646",
    "D": "06003041453606",
    "E": "40000646 0333",
    "F": "400006 0333",
    "G": "41301001051636454323",
    "H": "0006 4046 0343",
    "I": "1030 2026 1636",
    "J": "404536160504",
    "K": "0006 0340 1246",
    "L": "000646",
    "M": "0600234046",
    "N": "06004640",
    "O": "103041453616050110",
    "P": "06003041423303",
    "Q": "103041453616050110 2446",
    "R": "06003041423303 2346",
    "S": "413010010213334445361605",
    "T": "0040 2026",
    "U": "000516364540",
    "V": "002640",
    "W": "0016233640",
    "X": "0046 4006",
    "Y": "002340 2326",
    "Z": "00400646",
    "0": "103041453616050110 4105",
    "1": "112026 1636",
    "2": "01103041420646",
    "3": "01103041423313 3344453616 05",
    "4": "36300444",
    "5": "4000023243453606",
    "6": "40100105163645433202",
    "7": "00404116",
    "8": "10304142331302 0110 1304051636454433",
    "9": "06364541301001031444",
    ".": "2526",
    ",": "2517",
    ":": "2122 2425",
    ";": "2122 2425 16",
    "-": "0343",
    "+": "0343 2125",
    "/": "0640",
    "\\": "0046",
    "!": "2024 2526",
    "?": "011030414223 2425",
    "(": "30111536",
    ")": "10313516",
    "[": "30101636",
    "]": "10303616",
    "%": "4006 0010110100 3545463635",
    ">": "014305",
    "<": "410345",
    "=": "0242 0444",
    "'": "2022",
    '"': "1012 3032",
    "_": "0646",
    "*": "0343 1135 3115",
    "#": "1016 3036 0242 0444",
    "|": "2026",
    "^": "022042",
}
GLYPHS["&"] = "46140110201102050616 3646 4434"
GLYPHS["–"] = GLYPHS["-"]          # en dash
GLYPHS["—"] = GLYPHS["-"]          # em dash


def _parse(spec: str) -> list[list[tuple[int, int]]]:
    strokes = []
    for run in spec.split():
        pts = [(int(run[i]), int(run[i + 1])) for i in range(0, len(run) - 1, 2)]
        if len(pts) == 1:
            pts.append(pts[0])
        strokes.append(pts)
    return strokes


STROKES = {ch: _parse(spec) for ch, spec in GLYPHS.items()}


class VectorFace:
    """Draws strings in the stroke font. `cap` is the capital height in pixels."""

    def __init__(self, cap: float, bold: bool = False):
        self.unit = cap / 6.0
        self.bold = bold
        self.advance = self.unit * 6.0
        self.pad = max(2, int(self.unit * 1.5))
        self.height = int(self.unit * 6 + self.pad * 2)

    def width(self, text: str) -> int:
        return int(len(text) * self.advance - self.unit * 2 + self.pad * 2) if text else 1

    def draw(self, surf: pygame.Surface, text: str, origin, color) -> None:
        """Draw onto any surface; origin is the top-left of the text box."""
        u = self.unit
        x0 = origin[0] + self.pad
        y0 = origin[1] + self.pad
        for i, ch in enumerate(text.upper()):
            strokes = STROKES.get(ch)
            if strokes is None:
                if ch.isspace():
                    continue
                strokes = STROKES["?"]
            gx = x0 + i * self.advance
            for st in strokes:
                pts = [(gx + x * u, y0 + y * u) for x, y in st]
                if pts[0] == pts[-1] and len(pts) == 2:      # a dot
                    pts = [pts[0], (pts[0][0] + 1, pts[0][1])]
                pygame.draw.aalines(surf, color, False, pts)
                if self.bold:
                    pygame.draw.aalines(surf, color, False, [(px + 1, py) for px, py in pts])
                    if u > 4:
                        pygame.draw.aalines(surf, color, False, [(px, py + 1) for px, py in pts])

    def render(self, text: str, color) -> pygame.Surface:
        """A transparent surface with the text, antialiased through its alpha."""
        w, h = self.width(text), self.height
        tmp = pygame.Surface((w, h))
        self.draw(tmp, text, (0, 0), (255, 255, 255))
        out = pygame.Surface((w, h), pygame.SRCALPHA)
        out.fill((*color[:3], 0))
        alpha = pygame.surfarray.pixels_alpha(out)
        alpha[:] = pygame.surfarray.array_red(tmp)
        del alpha
        return out


class Font:
    """Like pygame.font.Font for render(): vector or classic, per STYLE."""

    CACHE_MAX = 600

    def __init__(self, size: int, bold: bool = False):
        self.size = size
        self.bold = bold
        self._sys = None
        self.vector = VectorFace(size * 0.66, bold)
        self._cache: dict = {}

    def _system(self):
        if self._sys is None:
            self._sys = pygame.font.SysFont("dejavusansmono,monospace", self.size, bold=self.bold)
        return self._sys

    def render(self, text: str, antialias: bool = True, color=(255, 255, 255), background=None):
        color = tuple(color)
        key = (STYLE, text, color)
        img = self._cache.get(key)
        if img is None:
            if STYLE == "vector":
                img = self.vector.render(text, color)
            else:
                img = self._system().render(text, antialias, color)
            if len(self._cache) >= self.CACHE_MAX:
                self._cache.clear()
            self._cache[key] = img
        return img


def set_style(style: str) -> None:
    global STYLE
    STYLE = style if style in ("vector", "classic") else "vector"


def glyph_bounds_ok() -> bool:
    """Every stroke stays on the grid (used by the tests)."""
    return all(0 <= x <= 4 and 0 <= y <= 7 for s in STROKES.values() for st in s for x, y in st)

