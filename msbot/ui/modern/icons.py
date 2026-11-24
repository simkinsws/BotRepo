"""Lucide icons (ISC licence, lucide-static 0.469.0, msbot/assets/icons/lucide) rendered in any theme colour.
One icon set for the whole modern UI."""
from functools import lru_cache
from pathlib import Path

from PySide6.QtCore import QByteArray, QRectF, Qt
from PySide6.QtGui import QIcon, QPainter, QPixmap
from PySide6.QtSvg import QSvgRenderer

DIR = Path(__file__).resolve().parent.parent.parent / "assets" / "icons" / "lucide"


@lru_cache(maxsize=None)
def _svg(name):
    f = DIR / f"{name}.svg"
    if not f.exists():
        raise FileNotFoundError(f"Lucide icon {name!r} is not bundled ({f})")
    return f.read_text(encoding="utf-8")


@lru_cache(maxsize=512)
def pixmap(name, color, size, dpr=2.0, stroke=2.0):
    data = _svg(name).replace("currentColor", color).replace('stroke-width="2"', f'stroke-width="{stroke}"')
    r = QSvgRenderer(QByteArray(data.encode("utf-8")))
    pm = QPixmap(int(size * dpr), int(size * dpr)); pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm); r.render(p, QRectF(0, 0, size * dpr, size * dpr)); p.end()
    pm.setDevicePixelRatio(dpr)
    return pm


def icon(name, color, size=18, disabled=None):
    ic = QIcon(pixmap(name, color, size))
    if disabled:
        ic.addPixmap(pixmap(name, disabled, size), QIcon.Mode.Disabled)
    return ic
