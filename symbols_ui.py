"""Small line icons and isometric blocks for the desktop shell."""

from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QColor, QIcon, QPainter, QPixmap, QPolygonF
from PySide6.QtSvg import QSvgRenderer

SHAPES = {
    "network": "M9 5a3 3 0 1 0 6 0 3 3 0 1 0-6 0M2 18a3 3 0 1 0 6 0 3 3 0 1 0-6 0M16 18a3 3 0 1 0 6 0 3 3 0 1 0-6 0M10 8l-4 7m8-7 4 7M8 18h8",
    "home": "M3 10 12 3 21 10V20H15V14H9V20H3Z",
    "people": "M15 20v-1a6 5 0 0 0-12 0v1M9 4a3.5 3.5 0 1 1 0 7 3.5 3.5 0 1 1 0-7M15 4a3.5 3.5 0 0 1 0 7M17 14q4 1 4 6",
    "cube": "M12 2 21 7 21 17 12 22 3 17 3 7ZM3 7 12 12 21 7M12 12V22M7.5 4.5l9 5",
    "archive": "M3 4H21V9H3ZM5 9V20H19V9M10 13H14",
    "term": "M4 5h16q1 0 1 1v12q0 1-1 1H4q-1 0-1-1V6q0-1 1-1M7 9l3 3-3 3M13 15h4",
    "cloud": "M7 19a5 5 0 0 1-1-10 6.5 6.5 0 0 1 12.6 1A4.5 4.5 0 0 1 18 19Z",
    "copy": "M9 9H20V21H9ZM5 15H3V3H15V5",
    "external": "M13 4h7v7M20 4l-10 10M9 5H4v15h15v-5",
    "refresh": "M20 10a8 8 0 0 0-14-3L3 10m0-5v5h5m-4 4a8 8 0 0 0 14 3l3-3m0 5v-5h-5",
    "learn": "M2 9l10-5 10 5-10 5ZM6 12v5q5.5 4.5 12 0v-5M22 9v8",
    "book": "M12 6Q8 3 2 5v14q6-2 10 1 4-3 10-1V5q-6-2-10 1v14",
    "play": "M6 4l13 8L6 20Z",
    "stop": "M5 5h14v14H5Z",
    "clock": "M4 9a9 9 0 1 1 0 6M4 4v5h5M12 7v5l3 2",
    "folder": "M3 6q0-1 1-1h5l2 2h9q1 0 1 1v10q0 1-1 1H4q-1 0-1-1ZM3 10h18",
    "settings": "M4 7h5m5 0h6M4 17h8m5 0h3M9 7a2.5 2.5 0 1 0 5 0 2.5 2.5 0 1 0-5 0M12 17a2.5 2.5 0 1 0 5 0 2.5 2.5 0 1 0-5 0",
    "panel": "M3 5H21V19H3ZM9 5v14",
    "download": "M12 3v12m-5-5 5 5 5-5M4 16v4h16v-4",
}


def icon(key, color="#acabb6"):
    def draw(ink):
        svg = f'<svg xmlns="http://www.w3.org/2000/svg" width="24" height="24" viewBox="0 0 24 24"><path d="{SHAPES[key]}" fill="none" stroke="{ink}" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"/></svg>'
        pm = QPixmap(48, 48)
        pm.fill(Qt.transparent)
        painter = QPainter(pm)
        QSvgRenderer(svg.encode()).render(painter)
        painter.end()
        return pm

    result = QIcon(draw(color))
    result.addPixmap(draw("#c3bcff"), QIcon.Normal, QIcon.On)
    return result


def block(active=True):
    """Grass and stone blocks, drawn from textured faces."""
    pm = QPixmap(72, 72)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setPen(Qt.NoPen)

    def point(a, b, h):
        return QPointF(36 + 4 * (a - b), 2 + 2 * (a + b) + 4.25 * h)

    def tile(origin, da, db, color):
        p.setBrush(QColor(color))
        p.drawPolygon(QPolygonF([origin, origin + da, origin + da + db, origin + db]))

    for side in range(3):
        for i in range(8):
            for j in range(8):
                if side == 0:
                    org = point(i, j, 0)
                    da, db = QPointF(4, 2), QPointF(-4, 2)
                    color = "#94d769" if active else "#a8a9b5"
                else:
                    org = point(i, 8, j) if side == 1 else point(8, i, j)
                    da, db = QPointF(4 if side == 1 else -4, 2), QPointF(0, 4.25)
                    turf = j < (2, 3, 2, 2, 3, 4, 2, 3)[i]
                    if active:
                        color = (
                            ("#68b446" if turf else "#976449")
                            if side == 1
                            else ("#438638" if turf else "#684636")
                        )
                    else:
                        color = "#797b89" if side == 1 else "#51535f"
                tint = QColor(color).lighter(
                    (91, 100, 107, 86, 115, 98, 105)[(i * 9 + j * 3 + i * j + side) % 7]
                )
                tile(org, da, db, tint)
    p.end()
    return QIcon(pm)
