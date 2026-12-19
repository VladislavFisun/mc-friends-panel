"""Small, scalable pixel landscape drawn directly into the dashboard."""

from math import sin
from random import Random

from PySide6.QtCore import QPoint, QRectF, Qt
from PySide6.QtGui import (
    QColor,
    QIcon,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPixmap,
    QPolygon,
)
from PySide6.QtWidgets import QFrame


def cube():
    pix = QPixmap(48, 48)
    pix.fill(Qt.transparent)
    p = QPainter(pix)
    p.setRenderHint(QPainter.Antialiasing)
    p.setPen(Qt.NoPen)
    for color, pts in [
        ("#268673", [(3, 13), (24, 24), (24, 47), (3, 35)]),
        ("#135b59", [(24, 24), (45, 13), (45, 35), (24, 47)]),
        ("#49ce92", [(3, 13), (24, 24), (24, 32), (17, 28), (17, 33), (10, 29), (10, 25), (3, 21)]),
        ("#2baa84", [(24, 24), (45, 13), (45, 21), (40, 24), (40, 29), (32, 33), (32, 28), (24, 32)]),
        ("#90f6b6", [(3, 13), (24, 2), (45, 13), (24, 24)]),
        ("#64dc9b", [(15, 10), (22, 6), (29, 10), (22, 14)]),
        ("#64dc9b", [(26, 17), (33, 13), (40, 17), (33, 20)]),
    ]:
        p.setBrush(QColor(color))
        p.drawPolygon(QPolygon([QPoint(*xy) for xy in pts]))
    p.end()
    return QIcon(pix)


def landscape():
    rng = Random(21)
    pix = QPixmap(355, 64)
    p = QPainter(pix)

    def rect(x, y, w, h, color):
        p.fillRect(x, y, w, h, QColor(color))

    sky = QLinearGradient(0, 0, 0, 53)
    for t, col in [(0, "#323d70"), (0.4, "#98729e"), (0.68, "#ffa481"), (1, "#ffd7a3")]:
        sky.setColorAt(t, QColor(col))
    p.fillRect(pix.rect(), sky)
    for _ in range(52):
        rect(rng.randrange(145, 355), rng.randrange(17), 1, 1, "#b8e4ed")
    for _ in range(16):
        x, y = rng.randrange(120, 352), rng.randrange(13, 32)
        rect(x, y, rng.randrange(9, 35), 1, "#80ffb194")
        rect(x + 7, y - 1, 8, 1, "#65ffc4ad")
    rect(239, 16, 13, 13, "#fff6bf")
    rect(236, 13, 19, 19, "#32ffdeb3")
    for j, color in enumerate(("#796491", "#4f537e", "#294666")):
        for x in range(0, 355, 2):
            h = int(32 + j * 5 + sin(x * 0.055 + 2 * j) * 5 + sin(x * 0.125 + j) * 3 + rng.random() * 2)
            rect(x, h, 2, 64 - h, color)
    rect(0, 45, 355, 19, "#526998")
    for _ in range(165):
        x, y = rng.randrange(355), rng.randrange(45, 64)
        rect(
            x,
            y,
            rng.randrange(1, 9),
            1,
            rng.choice(["#f8ae92", "#ffd4ae"]) if abs(x - 245) < rng.randrange(3, 18) else "#7184ad",
        )

    def pine(x, y, h, col):
        rect(x - 1, y - h, 2, h, col)
        for i in range(1, h - 3, 2):
            half = 1 + int(i * 0.24) - (1 if i % 6 == 1 else 0)
            rect(x - half, y - h + i, half * 2 + 1, 2, col)

    for x in range(120, 355, 3):
        if abs(x - 236) > 23 or rng.random() > 0.7:
            pine(x, 45, rng.randrange(5, 14), "#243955")
    for x in range(250, 355, 4):
        pine(x, 52, rng.randrange(12, 31), "#153847")
    for x in range(252, 355, 4):
        ground = 52 - (x - 252) // 14 + rng.randrange(2)
        rect(x, ground, 4, 22, "#142d39")
        rect(x, ground, 4, 2, "#32615b")
    # A lit cabin and its reflection.
    rect(267, 34, 27, 15, "#703f42")
    rect(267, 34, 14, 15, "#ad6047")
    for i in range(4):
        rect(267, 38 + 3 * i, 27, 1, "#522f39")
    rect(286, 23, 4, 9, "#432f43")
    for i in range(4):
        rect(288 + i * 2, 20 - i * 3, i + 2, 2, "#89ffdcba")
    for i in range(10):
        rect(273 - i, 26 + i, 15 + 2 * i, 1, "#232e49")
        rect(273 - i, 26 + i, 2, 1, "#f28a62")
        rect(274 - i, 27 + i, 2 * i, 1, "#8e4943")
    for x, y in [(272, 32), (269, 39), (284, 39), (290, 39)]:
        rect(x - 1, y - 1, 5, 6, "#a65836")
        rect(x, y, 3, 4, "#ffde81")
        rect(x + 1, y, 1, 4, "#e19149")
    rect(275, 39, 4, 10, "#382a36")
    for x in range(256, 308, 3):
        rect(x, 49, 3, 5, "#132b39")
        rect(x, 48, 3, 1, "#d08b52")
    for x, y, h in [
        (263, 52, 29),
        (311, 54, 36),
        (331, 55, 43),
        (347, 56, 52),
        (180, 53, 31),
        (200, 54, 22),
        (191, 53, 37),
    ]:
        pine(x, y, h, "#112937")
    for x in range(0, 355, 4):
        if x < 220 or x > 286:
            rect(x, int(55 + sin(x * 0.06) * 4) + rng.randrange(3), 4, 20, "#0e2230")
    shade = QLinearGradient(0, 0, 355, 0)
    for t, c in [(0, "#152633"), (0.31, "#152633"), (0.62, "#00152633"), (1, "#00152633")]:
        shade.setColorAt(t, QColor(c))
    p.fillRect(pix.rect(), shade)
    p.end()
    return pix


class Banner(QFrame):
    def __init__(self):
        super().__init__()
        self.art = landscape()
        self.setFixedHeight(164)

    def paintEvent(self, event):
        p = QPainter(self)
        path = QPainterPath()
        path.addRoundedRect(QRectF(self.rect()), 15, 15)
        p.setClipPath(path)
        p.drawPixmap(self.rect(), self.art)
        p.end()
