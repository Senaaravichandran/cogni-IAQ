"""SSD1306 128x64 framebuffer with a 5x7 pixel font (Adafruit-GFX style cells 6x8).

The framebuffer is packed in the controller's native page format (8 pages x 128
columns, one byte = 8 vertical pixels, LSB on top), so the dashboard decodes
frames from the virtual node, from Wokwi and from a real ESP32 identically.
"""

from __future__ import annotations

import base64

W, H = 128, 64

_GLYPHS = {
    " ": "00000 00000 00000 00000 00000 00000 00000",
    "0": "01110 10001 10011 10101 11001 10001 01110",
    "1": "00100 01100 00100 00100 00100 00100 01110",
    "2": "01110 10001 00001 00010 00100 01000 11111",
    "3": "11111 00010 00100 00010 00001 10001 01110",
    "4": "00010 00110 01010 10010 11111 00010 00010",
    "5": "11111 10000 11110 00001 00001 10001 01110",
    "6": "00110 01000 10000 11110 10001 10001 01110",
    "7": "11111 00001 00010 00100 01000 01000 01000",
    "8": "01110 10001 10001 01110 10001 10001 01110",
    "9": "01110 10001 10001 01111 00001 00010 01100",
    "A": "01110 10001 10001 11111 10001 10001 10001",
    "B": "11110 10001 10001 11110 10001 10001 11110",
    "C": "01110 10001 10000 10000 10000 10001 01110",
    "D": "11100 10010 10001 10001 10001 10010 11100",
    "E": "11111 10000 10000 11110 10000 10000 11111",
    "F": "11111 10000 10000 11110 10000 10000 10000",
    "G": "01110 10001 10000 10111 10001 10001 01111",
    "H": "10001 10001 10001 11111 10001 10001 10001",
    "I": "01110 00100 00100 00100 00100 00100 01110",
    "J": "00111 00010 00010 00010 00010 10010 01100",
    "K": "10001 10010 10100 11000 10100 10010 10001",
    "L": "10000 10000 10000 10000 10000 10000 11111",
    "M": "10001 11011 10101 10101 10001 10001 10001",
    "N": "10001 10001 11001 10101 10011 10001 10001",
    "O": "01110 10001 10001 10001 10001 10001 01110",
    "P": "11110 10001 10001 11110 10000 10000 10000",
    "Q": "01110 10001 10001 10001 10101 10010 01101",
    "R": "11110 10001 10001 11110 10100 10010 10001",
    "S": "01111 10000 10000 01110 00001 00001 11110",
    "T": "11111 00100 00100 00100 00100 00100 00100",
    "U": "10001 10001 10001 10001 10001 10001 01110",
    "V": "10001 10001 10001 10001 10001 01010 00100",
    "W": "10001 10001 10001 10101 10101 10101 01010",
    "X": "10001 10001 01010 00100 01010 10001 10001",
    "Y": "10001 10001 10001 01010 00100 00100 00100",
    "Z": "11111 00001 00010 00100 01000 10000 11111",
    ".": "00000 00000 00000 00000 00000 01100 01100",
    ",": "00000 00000 00000 00000 01100 00100 01000",
    ":": "00000 01100 01100 00000 01100 01100 00000",
    "/": "00000 00001 00010 00100 01000 10000 00000",
    "%": "11000 11001 00010 00100 01000 10011 00011",
    "-": "00000 00000 00000 11111 00000 00000 00000",
    "+": "00000 00100 00100 11111 00100 00100 00000",
    "!": "00100 00100 00100 00100 00100 00000 00100",
    ">": "01000 00100 00010 00001 00010 00100 01000",
    "<": "00010 00100 01000 10000 01000 00100 00010",
    "(": "00010 00100 01000 01000 01000 00100 00010",
    ")": "01000 00100 00010 00010 00010 00100 01000",
    "#": "01010 01010 11111 01010 11111 01010 01010",
    "=": "00000 00000 11111 00000 11111 00000 00000",
    "'": "01100 00100 01000 00000 00000 00000 00000",
    "*": "00000 00100 10101 01110 10101 00100 00000",
    "_": "00000 00000 00000 00000 00000 00000 11111",
    "^": "00100 01010 10001 00000 00000 00000 00000",
}
_FONT = {ch: [row for row in g.split()] for ch, g in _GLYPHS.items()}


class Framebuffer:
    def __init__(self):
        self.px = bytearray(W * H)

    def clear(self):
        self.px = bytearray(W * H)

    def pixel(self, x: int, y: int, on: int = 1):
        if 0 <= x < W and 0 <= y < H:
            self.px[y * W + x] = 1 if on else 0

    def fill_rect(self, x, y, w, h, on=1):
        for yy in range(y, y + h):
            for xx in range(x, x + w):
                self.pixel(xx, yy, on)

    def rect(self, x, y, w, h, on=1):
        for xx in range(x, x + w):
            self.pixel(xx, y, on); self.pixel(xx, y + h - 1, on)
        for yy in range(y, y + h):
            self.pixel(x, yy, on); self.pixel(x + w - 1, yy, on)

    def hline(self, x, y, w, on=1):
        for xx in range(x, x + w):
            self.pixel(xx, y, on)

    def text(self, x: int, y: int, s: str, size: int = 1, on: int = 1):
        for ch in s.upper():
            g = _FONT.get(ch, _FONT[" "])
            for r, row in enumerate(g):
                for c, bit in enumerate(row):
                    if bit == "1":
                        for dy in range(size):
                            for dx in range(size):
                                self.pixel(x + c * size + dx, y + r * size + dy, on)
            x += 6 * size

    def pages(self) -> bytes:
        out = bytearray(W * H // 8)
        for page in range(H // 8):
            for x in range(W):
                b = 0
                for bit in range(8):
                    if self.px[(page * 8 + bit) * W + x]:
                        b |= 1 << bit
                out[page * W + x] = b
        return bytes(out)

    def b64(self) -> str:
        return base64.b64encode(self.pages()).decode("ascii")


def render_status(fb: Framebuffer, *, room: str, engine: str, level: str, counts, buf: int,
                  r: dict, alert_text: str, wifi: bool, clock: str, blink: bool, relays: dict):
    """Same layout as firmware drawStatus() in cogniaq_esp32.ino."""
    fb.clear()
    fb.text(0, 0, f"COGNIAQ {room}")
    fb.text(128 - 6 * len(engine), 0, engine)
    fb.hline(0, 9, 128)
    if buf < 10:
        fb.text(0, 13, "WARMING UP", 1)
        fb.text(0, 23, f"BUFFER {buf}/10", 1)
        fb.rect(70, 23, 56, 7)
        fb.fill_rect(71, 24, int(54 * buf / 10), 5)
    else:
        fb.text(0, 12, level, 2)
        fb.text(74, 12, "SNN L/M/H")
        fb.text(74, 21, "/".join(str(c) for c in counts))
    fb.text(0, 32, f"CO2 {r['co2']:.0f}PPM")
    fb.text(80, 32, f"PM {r['pm25']:.0f}")
    fb.text(0, 42, f"T {r['temp']:.1f}C RH {r['rh']:.0f}%")
    fb.text(98, 42, f"V{min(999, r['tvoc']):.0f}")
    tags = ("F" if relays.get("fan") else "-") + ("P" if relays.get("purifier") else "-")
    if alert_text:
        if blink:
            fb.fill_rect(0, 53, 128, 11, 1)
            fb.text(2, 55, alert_text[:19], 1, on=0)
        else:
            fb.rect(0, 53, 128, 11)
            fb.text(2, 55, alert_text[:19])
    else:
        fb.text(0, 55, f"AIR OK  {clock}")
        fb.text(116, 55, tags)
