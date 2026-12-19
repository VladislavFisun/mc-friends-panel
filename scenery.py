"""Small, scalable pixel landscape drawn directly into the dashboard."""

from math import sin
from random import Random

from PySide6.QtCore import QRectF
from PySide6.QtGui import (
    QColor,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPixmap,
)
from PySide6.QtWidgets import QFrame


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
    def __init__(self, cloud=False):
        super().__init__()
        self.art = sky_island() if cloud else landscape()
        self.setFixedHeight(156 if cloud else 178)

    def paintEvent(self, event):
        p = QPainter(self)
        path = QPainterPath()
        path.addRoundedRect(QRectF(self.rect()), 10, 10)
        p.setClipPath(path)
        p.drawPixmap(self.rect(), self.art)
        p.end()


def sky_island():
    """A dusk panorama with a grove and a waterfall on a floating island."""
    rng = Random(23)
    image = QPixmap(432, 84)
    p = QPainter(image)

    def r(x, y, w, h, c):
        p.fillRect(int(x), int(y), int(w), int(h), QColor(c))

    sky = QLinearGradient(0, 0, 0, 84)
    for t, col in [(0, "#2c2d62"), (0.43, "#7864b5"), (0.75, "#df90ab"), (1, "#ffb782")]:
        sky.setColorAt(t, QColor(col))
    p.fillRect(image.rect(), sky)
    for _ in range(94):
        x, y = rng.randint(140, 432), rng.randint(0, 38)
        r(x, y, 1, 1, "#9bfffedf")
        if x % 13 == 0:
            r(x - 1, y, 3, 1, "#affffedf")
            r(x, y - 1, 1, 3, "#affffedf")
    for s, a in [(44, "#0dffe6bd"), (32, "#15ffe6bd"), (24, "#25ffe6bd"), (18, "#ffefcc")]:
        r(378 - s // 2, 33 - s // 2, s, s, a)

    def cloud(x, y, size, ink, low):
        for dx, dy, w, h in [
            (-7, 0, 28, 2),
            (0, -2, 15, 2),
            (6, -4, 7, 2),
            (22, 0, 6, 1),
            (-13, 3, 11, 1),
        ]:
            r(x + dx * size, y + dy * size, w * size, h * size, ink if dy <= 0 else low)
        r(x - 3 * size, y + 2 * size, 20 * size, size, low)

    for x, y, s in [
        (209, 36, 1),
        (257, 18, 1),
        (395, 43, 1),
        (363, 54, 1),
        (196, 56, 2),
        (404, 22, 2),
        (278, 48, 1),
    ]:
        cloud(x, y, s, "#6dad96d9", "#89feb4bc")
    for j, col in enumerate(["#78649e", "#504d85", "#383863"]):
        for x in range(134, 432, 2):
            h = round(58 + 9 * j + 5 * sin(x * 0.13) + 7 * sin(x * 0.065 + j * 1.6) + rng.randint(-1, 1))
            r(x, h, 2, 84 - h, col)
    for x, y, s in [(224, 64, 2), (371, 68, 2), (413, 61, 1), (276, 72, 1)]:
        cloud(x, y, s, "#957a71b4", "#868374ae")

    def land(x, y, w, depth):
        for i in range(-w, w, 3):
            off = abs(i) / w
            h = int((1 - off**1.5) * depth * rng.uniform(0.68, 1.08)) + 3
            col = rng.choice(
                ["#42345c", "#513d63", "#3c3657", "#343053"]
                if i < 0
                else ["#222439", "#2d2745", "#292846"]
            )
            r(x + i, y, 3, h, col)
            r(x + i, y, 3, rng.randint(3, 6), "#76505c" if i < 0 else "#462e45")
            r(x + i, y - 1, 3, rng.choice([2, 3, 4]), "#459679" if i < 0 else "#2c7058")
            r(x + i, y - 2, 3, 1, "#96cc74" if i < 0 else "#6caf66")
            if h > 10:
                r(x + i + 1, y + 7, 2, 2, rng.choice(["#605473", "#443858", "#332f51"]))
            if i % 2 == 0:
                r(x + i, y - 4, 1, 2, "#90bc67")

    def tree(x, y, h):
        r(x - 2, y - h, 4, h, "#4e3439")
        r(x - 2, y - h, 1, h, "#8e5852")
        for dx, dy, w, k in [(-9, 0, 17, 6), (-12, -5, 24, 7), (-8, -10, 17, 6), (-5, -13, 10, 5)]:
            r(x + dx, y - h + dy, w, k, "#145354")
            r(x + dx, y - h + dy, w - 5, k - 2, "#267054")
            r(x + dx, y - h + dy, w, 2, "#55a763")
            r(x + dx + w - 4, y - h + dy, 4, k - 1, "#478a5a")
            r(x + dx + w - 4, y - h + dy, 4, 2, "#95c56b")
            for _ in range(6):
                r(
                    x + dx + rng.randrange(w - 1),
                    y - h + dy + rng.randrange(k - 1),
                    2,
                    2,
                    rng.choice(["#244e4a", "#368359", "#579456"]),
                )

    land(247, 46, 16, 12)
    land(407, 47, 19, 15)
    tree(409, 45, 7)
    land(322, 46, 39, 30)
    r(291, 40, 44, 4, "#644355")
    r(291, 38, 44, 3, "#4f965c")
    r(291, 38, 44, 1, "#b1ce66")
    tree(301, 38, 10)
    tree(319, 38, 17)
    tree(344, 44, 9)
    for x, y in [(289, 44), (310, 38), (328, 38), (351, 44), (356, 44), (337, 44)]:
        r(x, y - 3, 1, 3, "#266451")
        r(x - 1, y - 3, 2, 1, "#ffd28f")
    for i, c in enumerate(["#376fb1", "#3689c3", "#69c5df", "#509ad5", "#3872ac", "#2d5a9e"]):
        r(329 + i, 43, 1, 42, c)
        for k in range(2):
            r(329 + i, rng.randint(44, 76), 1, 3, "#ab8ae2ff")
    for y in range(68, 84):
        r(310, y, 44, 1, QColor(70, 65, 112, (y - 68) * 12))
    for x, y in [(276, 55), (353, 65), (290, 66), (366, 53), (280, 63)]:
        r(x, y, 3, 3, "#372e56")
        r(x, y, 3, 1, "#66577a")
    fade = QLinearGradient(0, 0, 432, 0)
    for t, c in [(0, "#19191f"), (0.26, "#1c1c25"), (0.45, "#eb28253a"), (0.68, "#0028253a")]:
        fade.setColorAt(t, QColor(c))
    p.fillRect(image.rect(), fade)
    p.end()
    return image
