"""Presentazione a schermo intero con dissolvenza e musica."""
import random
from pathlib import Path

from PySide6.QtCore import Qt, QTimer, QUrl, QRectF
from PySide6.QtGui import QPainter, QColor, QFont, QPixmap
from PySide6.QtWidgets import QWidget

from ..core.metadata import open_image
from ..core import tools
from .viewer import pil_to_qpixmap


class Slideshow(QWidget):
    def __init__(self, db, ids, seconds=5, music_dir="", shuffle=False, captions=True):
        super().__init__()
        self.db = db
        self.ids = [i for i in ids if not db.val("SELECT is_video FROM photos WHERE id=?", (i,))]
        if shuffle:
            random.shuffle(self.ids)
        self.seconds = seconds
        self.captions = captions
        self.i = 0
        self.cur = None
        self.prev = None
        self.alpha = 1.0
        self.caption = ""
        self.paused = False
        self.setWindowTitle("Presentazione")
        self.setStyleSheet("background:black")
        self.setCursor(Qt.BlankCursor)
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.next)
        self.fade = QTimer(self)
        self.fade.timeout.connect(self._fade_step)
        self.player = None
        if music_dir:
            self._start_music(music_dir)
        self._show(0)
        self.timer.start(int(seconds * 1000))

    def _start_music(self, folder):
        try:
            from PySide6.QtMultimedia import QMediaPlayer, QAudioOutput
        except Exception:
            return
        files = [p for p in Path(folder).rglob("*") if p.suffix.lower() in (".mp3", ".m4a", ".wav", ".flac", ".ogg", ".wma")]
        if not files:
            return
        random.shuffle(files)
        self.music = files
        self.mi = 0
        self.player = QMediaPlayer(self)
        self.audio = QAudioOutput(self)
        self.audio.setVolume(0.6)
        self.player.setAudioOutput(self.audio)
        self.player.mediaStatusChanged.connect(self._music_status)
        self.player.setSource(QUrl.fromLocalFile(str(files[0])))
        self.player.play()

    def _music_status(self, st):
        from PySide6.QtMultimedia import QMediaPlayer
        if st == QMediaPlayer.EndOfMedia:
            self.mi = (self.mi + 1) % len(self.music)
            self.player.setSource(QUrl.fromLocalFile(str(self.music[self.mi])))
            self.player.play()

    def _load(self, pid):
        try:
            im = open_image(self.db.val("SELECT path FROM photos WHERE id=?", (pid,)))
            scr = self.screen().size() if self.screen() else None
            im.thumbnail((scr.width(), scr.height()) if scr else (1920, 1080))
            return pil_to_qpixmap(im)
        except Exception:
            return QPixmap()

    def _show(self, i):
        if not self.ids:
            return
        self.i = i % len(self.ids)
        self.prev = self.cur
        self.cur = self._load(self.ids[self.i])
        if self.captions:
            d = tools.photo_info(self.db, self.ids[self.i])
            parts = []
            if d.get("taken"):
                t = d["taken"]
                parts.append(f"{t[8:10]}/{t[5:7]}/{t[:4]}")
            if d.get("city"):
                parts.append(d["city"])
            if d.get("persons"):
                parts.append(", ".join(d["persons"]))
            self.caption = "  ·  ".join(parts)
        self.alpha = 0.0 if self.prev else 1.0
        self.fade.start(30)

    def _fade_step(self):
        self.alpha = min(1.0, self.alpha + 0.05)
        if self.alpha >= 1.0:
            self.fade.stop()
            self.prev = None
        self.update()

    def _draw(self, p, pm, opacity):
        if not pm or pm.isNull():
            return
        W, H = self.width(), self.height()
        s = min(W / pm.width(), H / pm.height())
        w, h = pm.width() * s, pm.height() * s
        p.setOpacity(opacity)
        p.drawPixmap(QRectF((W - w) / 2, (H - h) / 2, w, h), pm, QRectF(pm.rect()))

    def paintEvent(self, e):
        p = QPainter(self)
        p.fillRect(self.rect(), Qt.black)
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        if self.prev:
            self._draw(p, self.prev, 1 - self.alpha)
        self._draw(p, self.cur, self.alpha)
        p.setOpacity(1)
        if self.caption:
            f = QFont()
            f.setPointSize(16)
            p.setFont(f)
            r = self.rect().adjusted(0, 0, 0, -30)
            p.setPen(QColor(0, 0, 0, 200))
            p.drawText(r.translated(2, 2), Qt.AlignHCenter | Qt.AlignBottom, self.caption)
            p.setPen(QColor(255, 255, 255, 230))
            p.drawText(r, Qt.AlignHCenter | Qt.AlignBottom, self.caption)
        if self.paused:
            p.setPen(QColor("white"))
            p.drawText(self.rect().adjusted(20, 20, 0, 0), Qt.AlignLeft | Qt.AlignTop, "⏸ Pausa (spazio per riprendere)")

    def next(self):
        self._show(self.i + 1)

    def keyPressEvent(self, e):
        k = e.key()
        if k == Qt.Key_Escape:
            self.close()
        elif k in (Qt.Key_Right, Qt.Key_PageDown):
            self.next()
            self.timer.start()
        elif k in (Qt.Key_Left, Qt.Key_PageUp):
            self._show(self.i - 1)
            self.timer.start()
        elif k == Qt.Key_Space:
            self.paused = not self.paused
            self.timer.stop() if self.paused else self.timer.start()
            if self.player:
                self.player.pause() if self.paused else self.player.play()
            self.update()

    def mousePressEvent(self, e):
        self.close()

    def closeEvent(self, e):
        if self.player:
            self.player.stop()
        self.timer.stop()
        super().closeEvent(e)
