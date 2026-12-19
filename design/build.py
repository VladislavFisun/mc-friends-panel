"""Bundle the visual prototype into a local page. Python standard library only."""
import base64
from pathlib import Path

root = Path(__file__).parent
assets = root / "assets"
src = root / "src"


def read(path):
    return path.read_text("utf-8")


html = read(src / "template.html")
for token, file in [
    ("STYLE", src / "style.css"),
    ("COMMON", src / "common.js"),
    ("APP", src / "app.js"),
    ("ICONS", assets / "icons.json"),
    ("INTER", assets / "inter.LICENSE"),
    ("LUCIDE", assets / "lucide.LICENSE"),
]:
    html = html.replace("__" + token + "__", read(file))
for filename in ("latin.woff2", "cyrillic.woff2", "valley.png", "worlds.png"):
    data = base64.b64encode((assets / filename).read_bytes()).decode("ascii")
    mime = "image/png" if filename.endswith(".png") else "font/woff2"
    html = html.replace("__" + filename + "__", "data:" + mime + ";base64," + data)

(root / "F.K.A.E.html").write_text(html, "utf-8")
