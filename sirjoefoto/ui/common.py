"""Elementi comuni dell'interfaccia: lavori in background, miniature, utilità."""
import os
import subprocess
import sys
import traceback
from collections import OrderedDict
from pathlib import Path

from PySide6.QtCore import QObject, QThread, Signal, Qt, QSize
from PySide6.QtGui import QPixmap, QImage, QIcon, QPainter, QColor, QFont
from PySide6.QtWidgets import QMessageBox

from ..core.metadata import thumb_path
from ..core.config import thumbs_dir


class Worker(QThread):
    progress = Signal(str, int, int)
    finished_ok = Signal(object)
    failed = Signal(str)
    log = Signal(str)

    def __init__(self, fn, *args, **kwargs):
        super().__init__()
        self.fn, self.args, self.kwargs = fn, args, kwargs
        self._cancel = False

    def cancel(self):
        self._cancel = True

    def is_cancelled(self):
        return self._cancel

    def run(self):
        try:
            res = self.fn(self, *self.args, **self.kwargs)
            self.finished_ok.emit(res)
        except Exception as e:
            self.failed.emit(f"{e}\n\n{traceback.format_exc()}")


class ThumbCache:
    def __init__(self, size=1500):
        self.cache = OrderedDict()
        self.size = size

    def get(self, pid) -> QPixmap | None:
        pm = self.cache.get(pid)
        if pm is not None:
            self.cache.move_to_end(pid)
            return pm
        p = thumb_path(pid)
        if not p.exists():
            return None
        pm = QPixmap(str(p))
        if pm.isNull():
            return None
        self.cache[pid] = pm
        if len(self.cache) > self.size:
            self.cache.popitem(last=False)
        return pm

    def drop(self, pid):
        self.cache.pop(pid, None)


THUMBS = ThumbCache()


def face_thumb(db, face_id, size=128) -> QPixmap:
    """Ritaglio del volto (con cache su disco)."""
    d = thumbs_dir() / "faces"
    d.mkdir(exist_ok=True)
    p = d / f"{face_id}.jpg"
    if not p.exists():
        r = db.one("SELECT f.*, ph.path, ph.is_video FROM faces f JOIN photos ph ON ph.id=f.photo_id WHERE f.id=?", (face_id,))
        if not r:
            return QPixmap()
        try:
            from ..core.metadata import open_image
            if r["is_video"]:
                from PIL import Image
                from ..core.video import frame_at
                rgb = frame_at(r["path"], r["t"] or 0)
                if rgb is None:
                    return QPixmap()
                im = Image.fromarray(rgb)
            else:
                im = open_image(r["path"])
            W, H = im.size
            cx, cy = (r["x"] + r["w"] / 2) * W, (r["y"] + r["h"] / 2) * H
            s = max(r["w"] * W, r["h"] * H) * 1.6
            box = (int(max(0, cx - s / 2)), int(max(0, cy - s / 2)), int(min(W, cx + s / 2)), int(min(H, cy + s / 2)))
            im = im.crop(box)
            im.thumbnail((256, 256))
            im.save(p, "JPEG", quality=88)
        except Exception:
            return QPixmap()
    pm = QPixmap(str(p))
    return round_pixmap(pm.scaled(size, size, Qt.KeepAspectRatioByExpanding, Qt.SmoothTransformation), size)


def round_pixmap(pm: QPixmap, size: int) -> QPixmap:
    out = QPixmap(size, size)
    out.fill(Qt.transparent)
    p = QPainter(out)
    p.setRenderHint(QPainter.Antialiasing)
    from PySide6.QtGui import QPainterPath
    path = QPainterPath()
    path.addEllipse(0, 0, size, size)
    p.setClipPath(path)
    x = (pm.width() - size) // 2
    y = (pm.height() - size) // 2
    p.drawPixmap(-x, -y, pm)
    p.end()
    return out


def emoji_icon(ch: str, size=32) -> QIcon:
    pm = QPixmap(size, size)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    f = QFont("Segoe UI Emoji")
    f.setPixelSize(int(size * 0.8))
    p.setFont(f)
    p.drawText(pm.rect(), Qt.AlignCenter, ch)
    p.end()
    return QIcon(pm)


def open_in_explorer(path: str):
    if sys.platform.startswith("win"):
        subprocess.Popen(["explorer", "/select,", os.path.normpath(path)])
    elif sys.platform == "darwin":
        subprocess.Popen(["open", "-R", path])
    else:
        subprocess.Popen(["xdg-open", str(Path(path).parent)])


def open_file(path: str):
    if sys.platform.startswith("win"):
        os.startfile(path)  # noqa
    elif sys.platform == "darwin":
        subprocess.Popen(["open", path])
    else:
        subprocess.Popen(["xdg-open", path])


def ask(parent, title, text) -> bool:
    return QMessageBox.question(parent, title, text, QMessageBox.Yes | QMessageBox.No) == QMessageBox.Yes


def info(parent, title, text):
    QMessageBox.information(parent, title, text)


def warn(parent, title, text):
    QMessageBox.warning(parent, title, text)


def stars(q) -> str:
    if q is None:
        return ""
    n = 5 if q >= 80 else 4 if q >= 68 else 3 if q >= 55 else 2 if q >= 40 else 1
    return "★" * n + "☆" * (5 - n)


LIGHT_QSS = """
QWidget { font-size: 11pt; }
QMainWindow, QDialog { background: #f6f7f9; }
QTreeWidget#sidebar { background: #ffffff; border: none; border-right: 1px solid #e3e5e8; padding: 6px; }
QTreeWidget#sidebar::item { padding: 5px 4px; border-radius: 6px; }
QTreeWidget#sidebar::item:selected { background: #dbe8ff; color: #0b3d91; }
QListView#grid { background: #ffffff; border: none; }
QToolBar { background: #ffffff; border-bottom: 1px solid #e3e5e8; spacing: 4px; padding: 4px; }
QToolButton { padding: 4px 8px; border-radius: 6px; }
QToolButton:hover { background: #eef2f8; }
QPushButton { padding: 6px 14px; border-radius: 6px; border: 1px solid #c9ced6; background: #ffffff; }
QPushButton:hover { background: #eef2f8; }
QPushButton#primary { background: #1f6feb; color: white; border: none; }
QPushButton#primary:hover { background: #1a5fd0; }
QLineEdit, QComboBox, QSpinBox, QDoubleSpinBox { padding: 5px; border: 1px solid #c9ced6; border-radius: 6px; background: white; }
QLabel#title { font-size: 15pt; font-weight: 600; }
QLabel#hint { color: #6b7280; }
QFrame#filterbar { background: #ffffff; border-bottom: 1px solid #e3e5e8; }
"""

DARK_QSS = """
QWidget { font-size: 11pt; color: #e6e6e6; background: #1e1f22; }
QTreeWidget#sidebar { background: #232428; border: none; padding: 6px; }
QTreeWidget#sidebar::item { padding: 5px 4px; border-radius: 6px; }
QTreeWidget#sidebar::item:selected { background: #2f4a7a; color: white; }
QListView#grid { background: #1a1b1e; border: none; }
QToolBar { background: #232428; border-bottom: 1px solid #333; spacing: 4px; padding: 4px; }
QToolButton { padding: 4px 8px; border-radius: 6px; }
QToolButton:hover { background: #33353a; }
QPushButton { padding: 6px 14px; border-radius: 6px; border: 1px solid #444; background: #2b2d31; }
QPushButton:hover { background: #3a3c42; }
QPushButton#primary { background: #1f6feb; color: white; border: none; }
QLineEdit, QComboBox, QSpinBox, QDoubleSpinBox { padding: 5px; border: 1px solid #444; border-radius: 6px; background: #2b2d31; }
QLabel#title { font-size: 15pt; font-weight: 600; }
QLabel#hint { color: #9aa0a6; }
QFrame#filterbar { background: #232428; border-bottom: 1px solid #333; }
QMenu { background: #2b2d31; } QMenu::item:selected { background: #2f4a7a; }
"""
