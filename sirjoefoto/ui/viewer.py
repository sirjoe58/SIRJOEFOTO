"""Visualizzatore a schermo grande e ritocchi veloci."""
from pathlib import Path

from PIL import Image
from PySide6.QtCore import Qt, QRectF, QPointF, Signal, QRect, QUrl, QSize
from PySide6.QtGui import QPixmap, QImage, QPainter, QPen, QColor, QFont, QKeySequence, QShortcut
from PySide6.QtWidgets import (QDialog, QWidget, QHBoxLayout, QVBoxLayout, QLabel, QPushButton, QScrollArea,
                               QFrame, QCheckBox, QSlider, QGridLayout, QInputDialog, QMenu, QComboBox,
                               QSizePolicy, QListWidget, QListWidgetItem, QToolButton, QStackedWidget)
from PySide6.QtGui import QIcon

try:
    from PySide6.QtMultimedia import QMediaPlayer, QAudioOutput
    from PySide6.QtMultimediaWidgets import QVideoWidget
    HAS_MEDIA = True
except Exception:  # pragma: no cover
    HAS_MEDIA = False

from ..core import tools
from ..core.metadata import open_image
from .common import open_in_explorer, open_file, stars, ask, info


def pil_to_qpixmap(im: Image.Image) -> QPixmap:
    im = im.convert("RGB")
    data = im.tobytes("raw", "RGB")
    qi = QImage(data, im.width, im.height, im.width * 3, QImage.Format_RGB888)
    return QPixmap.fromImage(qi.copy())


class ImageView(QWidget):
    faceClicked = Signal(int, object)  # face_id, posizione globale
    cropChanged = Signal()

    def __init__(self):
        super().__init__()
        self.pm = None
        self.faces = []
        self.show_faces = True
        self.crop_mode = False
        self.crop = None  # (x, y, w, h) 0..1
        self._drag = None
        self.setMinimumSize(400, 300)
        self.setMouseTracking(True)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)

    def set_pixmap(self, pm, faces=()):
        self.pm = pm
        self.faces = list(faces)
        self.update()

    def _target(self):
        if not self.pm:
            return QRectF()
        W, H = self.width(), self.height()
        s = min(W / self.pm.width(), H / self.pm.height())
        w, h = self.pm.width() * s, self.pm.height() * s
        return QRectF((W - w) / 2, (H - h) / 2, w, h)

    def paintEvent(self, e):
        p = QPainter(self)
        p.fillRect(self.rect(), QColor("#111"))
        if not self.pm:
            return
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        t = self._target()
        p.drawPixmap(t, self.pm, QRectF(self.pm.rect()))
        if self.show_faces and not self.crop_mode:
            f = QFont()
            f.setPointSize(10)
            p.setFont(f)
            for fc in self.faces:
                r = QRectF(t.x() + fc["x"] * t.width(), t.y() + fc["y"] * t.height(), fc["w"] * t.width(), fc["h"] * t.height())
                col = QColor("#4ade80") if fc["name"] else QColor("#fbbf24")
                p.setPen(QPen(col, 2))
                p.setBrush(Qt.NoBrush)
                p.drawRoundedRect(r, 4, 4)
                label = fc["name"] or "Chi è?"
                fm = p.fontMetrics()
                lw = fm.horizontalAdvance(label) + 10
                lr = QRectF(r.x(), r.bottom() + 2, lw, fm.height() + 4)
                p.fillRect(lr, QColor(0, 0, 0, 170))
                p.setPen(col)
                p.drawText(lr, Qt.AlignCenter, label)
        if self.crop_mode and self.crop:
            x, y, w, h = self.crop
            r = QRectF(t.x() + x * t.width(), t.y() + y * t.height(), w * t.width(), h * t.height())
            p.setBrush(QColor(0, 0, 0, 140))
            p.setPen(Qt.NoPen)
            for rr in (QRectF(t.x(), t.y(), t.width(), r.y() - t.y()),
                       QRectF(t.x(), r.bottom(), t.width(), t.bottom() - r.bottom()),
                       QRectF(t.x(), r.y(), r.x() - t.x(), r.height()),
                       QRectF(r.right(), r.y(), t.right() - r.right(), r.height())):
                p.drawRect(rr)
            p.setPen(QPen(QColor("white"), 2, Qt.DashLine))
            p.setBrush(Qt.NoBrush)
            p.drawRect(r)

    def _norm(self, pos):
        t = self._target()
        return (min(1, max(0, (pos.x() - t.x()) / t.width())), min(1, max(0, (pos.y() - t.y()) / t.height())))

    def mousePressEvent(self, e):
        if self.crop_mode and e.button() == Qt.LeftButton:
            self._drag = self._norm(e.position())
            self.crop = (*self._drag, 0, 0)
            return
        if self.show_faces and self.faces:
            nx, ny = self._norm(e.position())
            for fc in self.faces:
                if fc["x"] <= nx <= fc["x"] + fc["w"] and fc["y"] <= ny <= fc["y"] + fc["h"] * 1.25:
                    self.faceClicked.emit(fc["id"], e.globalPosition().toPoint())
                    return

    def mouseMoveEvent(self, e):
        if self.crop_mode and self._drag:
            x0, y0 = self._drag
            x1, y1 = self._norm(e.position())
            self.crop = (min(x0, x1), min(y0, y1), abs(x1 - x0), abs(y1 - y0))
            self.update()

    def mouseReleaseEvent(self, e):
        if self.crop_mode and self._drag:
            self._drag = None
            if self.crop and (self.crop[2] < 0.02 or self.crop[3] < 0.02):
                self.crop = None
            self.cropChanged.emit()
            self.update()


class Viewer(QDialog):
    changed = Signal()

    def __init__(self, main, ids, start_id):
        super().__init__(main)
        self.main = main
        self.db = main.db
        self.ids = list(ids)
        self.idx = self.ids.index(start_id) if start_id in self.ids else 0
        self.setWindowTitle("SirJoe Foto – Visualizza")
        self.resize(1300, 850)
        self.setWindowFlag(Qt.WindowMaximizeButtonHint, True)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        left = QVBoxLayout()
        self.view = ImageView()
        self.view.faceClicked.connect(self.face_menu)
        self.stage = QStackedWidget()
        self.stage.addWidget(self.view)
        self.player = None
        if HAS_MEDIA:
            vbox = QWidget()
            vl = QVBoxLayout(vbox)
            vl.setContentsMargins(0, 0, 0, 0)
            self.vw = QVideoWidget()
            self.vw.setStyleSheet("background:#111")
            vl.addWidget(self.vw, 1)
            ctr = QHBoxLayout()
            ctr.setContentsMargins(8, 4, 8, 0)
            self.btn_pp = QPushButton("⏸")
            self.btn_pp.setFixedWidth(48)
            self.btn_pp.clicked.connect(self._toggle_play)
            ctr.addWidget(self.btn_pp)
            self.pos_slider = QSlider(Qt.Horizontal)
            self.pos_slider.sliderMoved.connect(lambda v: self.player.setPosition(v))
            ctr.addWidget(self.pos_slider, 1)
            self.lbl_time = QLabel("0:00 / 0:00")
            ctr.addWidget(self.lbl_time)
            b_frame = QPushButton("📸 Salva questo fotogramma")
            b_frame.setToolTip("Salva l'immagine che vedi ora come foto, accanto al video")
            b_frame.clicked.connect(self._save_frame)
            ctr.addWidget(b_frame)
            vl.addLayout(ctr)
            self.stage.addWidget(vbox)
            self.player = QMediaPlayer(self)
            self.audio = QAudioOutput(self)
            self.player.setAudioOutput(self.audio)
            self.player.setVideoOutput(self.vw)
            self.player.positionChanged.connect(self._pos)
            self.player.durationChanged.connect(lambda d: self.pos_slider.setRange(0, d))
            self.player.playbackStateChanged.connect(
                lambda st: self.btn_pp.setText("⏸" if st == QMediaPlayer.PlayingState else "▶"))
        left.addWidget(self.stage, 1)
        bar = QHBoxLayout()
        bar.setContentsMargins(8, 4, 8, 8)
        def btn(t, fn, tip=""):
            b = QPushButton(t)
            b.setToolTip(tip)
            b.clicked.connect(fn)
            bar.addWidget(b)
            return b
        btn("◀", self.prev, "Foto precedente (freccia sinistra)")
        btn("▶", self.next, "Foto successiva (freccia destra)")
        bar.addStretch()
        self.cb_faces = QCheckBox("Mostra volti")
        self.cb_faces.setChecked(True)
        self.cb_faces.toggled.connect(self._toggle_faces)
        bar.addWidget(self.cb_faces)
        self.btn_play = btn("🎬 Apri con il lettore di Windows", self.play)
        btn("✏ Ritocca", self.edit)
        btn("🖨 Stampa", lambda: main.print_photos([self.pid]))
        btn("📤 Esporta", lambda: main.export_photos([self.pid]))
        btn("📂 Cartella", lambda: open_in_explorer(self.path))
        btn("🗑 Cestino", self.trash)
        left.addLayout(bar)
        lay.addLayout(left, 1)
        # pannello informazioni
        side = QFrame()
        side.setFixedWidth(330)
        side.setStyleSheet("QFrame{background:palette(base);}")
        sl = QVBoxLayout(side)
        self.lbl_info = QLabel()
        self.lbl_info.setWordWrap(True)
        self.lbl_info.setTextInteractionFlags(Qt.TextSelectableByMouse)
        sl.addWidget(self.lbl_info)
        self.lbl_people = QLabel("<b>Persone nel video</b> (clic per dare il nome)")
        sl.addWidget(self.lbl_people)
        self.people_list = QListWidget()
        self.people_list.setViewMode(QListWidget.IconMode)
        self.people_list.setIconSize(QSize(64, 64))
        self.people_list.setGridSize(QSize(84, 96))
        self.people_list.setMaximumHeight(110)
        self.people_list.setMovement(QListWidget.Static)
        self.people_list.itemClicked.connect(lambda it: self.face_menu(it.data(Qt.UserRole), self.cursor().pos()))
        sl.addWidget(self.people_list)
        b_place = QPushButton("📍 Cambia luogo")
        b_place.clicked.connect(lambda: (main.set_place([self.pid]), self.load()))
        sl.addWidget(b_place)
        sl.addWidget(QLabel("<b>Generi</b> (spunta per correggere)"))
        self.genre_list = QListWidget()
        self.genre_list.itemChanged.connect(self._genre_changed)
        sl.addWidget(self.genre_list, 1)
        sl.addWidget(QLabel("<b>Album</b>"))
        self.lbl_albums = QLabel()
        self.lbl_albums.setWordWrap(True)
        sl.addWidget(self.lbl_albums)
        b_alb = QPushButton("➕ Aggiungi ad album")
        b_alb.clicked.connect(lambda: (main.add_to_album_menu([self.pid], b_alb), self.load()))
        sl.addWidget(b_alb)
        lay.addWidget(side)
        for k, fn in ((Qt.Key_Left, self.prev), (Qt.Key_Right, self.next)):
            QShortcut(QKeySequence(k), self, fn)
        QShortcut(QKeySequence(Qt.Key_Delete), self, self.trash)
        self.load()

    @property
    def pid(self):
        return self.ids[self.idx]

    def _toggle_faces(self, v):
        self.view.show_faces = v
        self.view.update()

    def load(self):
        if not self.ids:
            self.close()
            return
        d = tools.photo_info(self.db, self.pid)
        self.path = d.get("path", "")
        self.is_video = bool(d.get("is_video"))
        self.btn_play.setVisible(self.is_video)
        self.lbl_people.setVisible(self.is_video)
        self.cb_faces.setVisible(not self.is_video)
        self.people_list.setVisible(self.is_video)
        if self.player:
            self.player.stop()
        if self.is_video and self.player:
            self.stage.setCurrentIndex(1)
            self.player.setSource(QUrl.fromLocalFile(self.path))
            self.player.play()
        else:
            self.stage.setCurrentIndex(0)
        try:
            if self.is_video:
                from ..core.metadata import video_frame
                rgb, _ = video_frame(self.path)
                im = Image.fromarray(rgb) if rgb is not None else Image.new("RGB", (640, 360))
            else:
                im = open_image(self.path)
                im.thumbnail((2560, 2560))
            pm = pil_to_qpixmap(im)
        except Exception as e:
            pm = QPixmap()
        faces = [dict(r) | {"name": r["name"]} for r in self.db.q(
            "SELECT f.id, f.x, f.y, f.w, f.h, pe.name FROM faces f LEFT JOIN persons pe ON pe.id=f.person_id "
            "WHERE f.photo_id=? AND f.ignored=0", (self.pid,))]
        self.view.set_pixmap(pm, [] if self.is_video else faces)
        self.setWindowTitle(f"{d.get('filename', '')}  ({self.idx + 1} di {len(self.ids)})")
        q = d.get("quality")
        rows = [f"<p style='font-size:13pt'><b>{d.get('filename', '')}</b></p>"]
        if d.get("taken"):
            t = d["taken"]
            rows.append(f"📅 {t[8:10]}/{t[5:7]}/{t[:4]} alle {t[11:16]}")
        rows.append(f"📍 {d.get('place') or '<i>luogo sconosciuto</i>'}")
        if d.get("persons"):
            rows.append("👤 " + ", ".join(d["persons"]))
        if q is not None:
            rows.append(f"⭐ Qualità: <span style='color:#d4a017'>{stars(q)}</span> ({q:.0f}/100)"
                        + ("  <b>Migliore</b>" if d.get("best") else ""))
            det = []
            if d.get("sharp") is not None:
                det.append(f"nitidezza {d['sharp'] * 100:.0f}")
            if d.get("exposure") is not None:
                det.append(f"luce {d['exposure'] * 100:.0f}")
            if d.get("eyes") is not None and d.get("face_count"):
                det.append(f"occhi aperti {d['eyes'] * 100:.0f}")
            if d.get("smile") is not None and d.get("face_count"):
                det.append(f"sorrisi {d['smile'] * 100:.0f}")
            rows.append("<span style='color:gray;font-size:9pt'>" + ", ".join(det) + "</span>")
        if self.is_video:
            from ..core.video import fmt_duration
            v = f"🎬 Durata {fmt_duration(d.get('duration'))}"
            if d.get("shake") is not None:
                v += f" · stabilità {100 - d['shake'] * 100:.0f}/100"
            rows.append(v)
        if d.get("camera"):
            rows.append(f"📷 {d['camera']}")
        if d.get("width"):
            mp = d["width"] * d["height"] / 1e6
            rows.append(f"🖼 {d['width']}×{d['height']} ({mp:.1f} MP) · {(d.get('size') or 0) / 1e6:.1f} MB")
        rows.append(f"<span style='color:gray;font-size:9pt'>{self.path}</span>")
        self.lbl_info.setText("<br>".join(rows))
        self.genre_list.blockSignals(True)
        self.genre_list.clear()
        mine = {r["genre_id"]: r["score"] for r in self.db.q("SELECT genre_id, score FROM photo_genres WHERE photo_id=?", (self.pid,))}
        for g in self.db.q("SELECT id, name FROM genres WHERE enabled=1 ORDER BY name"):
            it = QListWidgetItem(g["name"])
            it.setData(Qt.UserRole, g["id"])
            it.setFlags(it.flags() | Qt.ItemIsUserCheckable)
            it.setCheckState(Qt.Checked if g["id"] in mine else Qt.Unchecked)
            self.genre_list.addItem(it)
        # generi assegnati in cima
        for i in reversed(range(self.genre_list.count())):
            it = self.genre_list.item(i)
            if it.checkState() == Qt.Checked:
                self.genre_list.insertItem(0, self.genre_list.takeItem(i))
        self.genre_list.blockSignals(False)
        self.people_list.clear()
        if self.is_video:
            from .common import face_thumb
            for fc in faces:
                it = QListWidgetItem(QIcon(face_thumb(self.db, fc["id"], 64)), fc["name"] or "Chi è?")
                it.setData(Qt.UserRole, fc["id"])
                self.people_list.addItem(it)
        albums = [r["name"] for r in self.db.q("SELECT a.name FROM album_photos ap JOIN albums a ON a.id=ap.album_id WHERE ap.photo_id=?", (self.pid,))]
        self.lbl_albums.setText(", ".join(albums) or "<i>nessuno</i>")

    def _genre_changed(self, it):
        gid = it.data(Qt.UserRole)
        if it.checkState() == Qt.Checked:
            self.db.ex("INSERT OR REPLACE INTO photo_genres(photo_id,genre_id,score,manual) VALUES(?,?,1,1)", (self.pid, gid))
        else:
            self.db.ex("DELETE FROM photo_genres WHERE photo_id=? AND genre_id=?", (self.pid, gid))
        self.changed.emit()

    def face_menu(self, face_id, gpos):
        m = QMenu(self)
        cur = self.db.one("SELECT f.person_id, pe.name FROM faces f LEFT JOIN persons pe ON pe.id=f.person_id WHERE f.id=?", (face_id,))
        a_name = m.addAction("✏ Scrivi il nome…" if not cur["name"] else f"✏ Cambia nome (ora: {cur['name']})")
        sub = m.addMenu("👤 È una di queste persone")
        for p in self.db.q("SELECT id, name FROM persons WHERE hidden=0 ORDER BY name"):
            act = sub.addAction(p["name"])
            act.setData(p["id"])
        a_not = m.addAction(f"❌ Non è {cur['name']}") if cur["name"] else None
        a_ign = m.addAction("🚫 Ignora questo volto")
        ch = m.exec(gpos)
        if not ch:
            return
        if ch == a_name:
            names = [r["name"] for r in self.db.q("SELECT name FROM persons ORDER BY name")]
            name, ok = QInputDialog.getItem(self, "Chi è?", "Nome della persona:", names, -1, True)
            if ok and name.strip():
                self.main.name_faces([face_id], name.strip())
        elif ch.data():
            self.main.name_faces([face_id], None, person_id=ch.data())
        elif ch == a_not:
            self.db.ex("UPDATE faces SET person_id=NULL, confirmed=0, rejected_person=? WHERE id=?", (cur["person_id"], face_id))
        elif ch == a_ign:
            self.db.ex("UPDATE faces SET ignored=1, person_id=NULL WHERE id=?", (face_id,))
        self.changed.emit()
        self.load()

    def _toggle_play(self):
        if not self.player:
            return
        if self.player.playbackState() == QMediaPlayer.PlayingState:
            self.player.pause()
        else:
            self.player.play()

    def _pos(self, ms):
        from ..core.video import fmt_duration
        if not self.pos_slider.isSliderDown():
            self.pos_slider.setValue(ms)
        tot = self.player.duration()
        self.lbl_time.setText(f"{fmt_duration(ms / 1000) or '0:00'} / {fmt_duration(tot / 1000) or '0:00'}")

    def _save_frame(self):
        from ..core.video import save_frame
        t = self.player.position() / 1000 if self.player else 0
        self.player.pause()
        taken = self.db.val("SELECT taken FROM photos WHERE id=?", (self.pid,)) or ""
        out = save_frame(self.path, t, taken)
        if out:
            self.main.add_files_to_catalog([str(out)])
            info(self, "Fotogramma salvato", f"Salvato come foto:\n{out}")

    def closeEvent(self, e):
        if self.player:
            self.player.stop()
        super().closeEvent(e)

    def done(self, r):
        if self.player:
            self.player.stop()
        super().done(r)

    def prev(self):
        if self.idx > 0:
            self.idx -= 1
            self.load()

    def next(self):
        if self.idx < len(self.ids) - 1:
            self.idx += 1
            self.load()

    def play(self):
        open_file(self.path)

    def edit(self):
        if self.is_video:
            return
        dlg = EditorDialog(self, self.path)
        if dlg.exec() and dlg.saved:
            self.main.add_files_to_catalog([str(dlg.saved)])
            info(self, "Ritocco salvato", f"Copia salvata:\n{dlg.saved}\n\nL'originale non è stato toccato.")

    def trash(self):
        if self.main.trash_photos([self.pid], self):
            del self.ids[self.idx]
            self.idx = min(self.idx, len(self.ids) - 1)
            self.changed.emit()
            self.load()


class EditorDialog(QDialog):
    def __init__(self, parent, path):
        super().__init__(parent)
        self.setWindowTitle("Ritocca foto – il risultato viene salvato come copia")
        self.resize(1100, 780)
        self.path = path
        self.saved = None
        self.src = open_image(path)
        self.preview_src = self.src.copy()
        self.preview_src.thumbnail((1400, 1400))
        self.state = dict(rotate=0, straighten=0.0, crop=None, brightness=1.0, contrast=1.0, saturation=1.0, auto=False, bw=False)
        lay = QHBoxLayout(self)
        self.view = ImageView()
        self.view.show_faces = False
        self.view.cropChanged.connect(self._crop_changed)
        lay.addWidget(self.view, 1)
        side = QVBoxLayout()
        lay.addLayout(side)
        def b(t, fn):
            w = QPushButton(t)
            w.clicked.connect(fn)
            side.addWidget(w)
            return w
        b("⟲ Ruota a sinistra", lambda: self._set(rotate=(self.state["rotate"] - 90) % 360))
        b("⟳ Ruota a destra", lambda: self._set(rotate=(self.state["rotate"] + 90) % 360))
        self.btn_crop = b("✂ Ritaglia (trascina sulla foto)", self._crop_toggle)
        self.btn_crop.setCheckable(True)
        b("✨ Migliora automaticamente", lambda: self._set(auto=not self.state["auto"]))
        b("⚫ Bianco e nero", lambda: self._set(bw=not self.state["bw"]))
        def slider(label, key, lo, hi, scale):
            side.addWidget(QLabel(label))
            s = QSlider(Qt.Horizontal)
            s.setRange(lo, hi)
            s.setValue(int(self.state[key] * scale) if key != "straighten" else 0)
            s.valueChanged.connect(lambda v: self._set(**{key: v / scale}))
            side.addWidget(s)
            return s
        slider("Raddrizza (gradi)", "straighten", -150, 150, 10)
        slider("Luminosità", "brightness", 50, 150, 100)
        slider("Contrasto", "contrast", 50, 150, 100)
        slider("Colori", "saturation", 0, 200, 100)
        side.addStretch()
        b("↺ Annulla tutto", self._reset)
        sv = b("💾 Salva copia", self._save)
        sv.setObjectName("primary")
        self._render()

    def _reset(self):
        self.reject()
        EditorDialog(self.parent(), self.path).exec()

    def _set(self, **kw):
        self.state.update(kw)
        self._render()

    def _crop_toggle(self):
        on = self.btn_crop.isChecked()
        if on:
            # mostro l'immagine senza ritaglio per sceglierlo
            st = dict(self.state, crop=None)
            self.view.set_pixmap(pil_to_qpixmap(tools.apply_edits(self.preview_src, **st)))
            self.view.crop_mode = True
            self.view.crop = self.state["crop"]
            self.view.update()
        else:
            self.view.crop_mode = False
            self.state["crop"] = self.view.crop
            self._render()

    def _crop_changed(self):
        pass

    def _render(self):
        if self.view.crop_mode:
            return
        im = tools.apply_edits(self.preview_src, **self.state)
        self.view.set_pixmap(pil_to_qpixmap(im))

    def _save(self):
        if self.view.crop_mode:
            self.btn_crop.setChecked(False)
            self._crop_toggle()
        im = tools.apply_edits(self.src, **self.state)
        self.saved = tools.save_edited_copy(self.path, im)
        self.accept()
