"""Finestra principale di SirJoe Foto."""
import os
import sys
import shutil
from datetime import datetime, date
from pathlib import Path

import numpy as np
from PySide6.QtCore import Qt, QTimer, QSize
from PySide6.QtGui import QAction, QKeySequence, QFont, QIcon
from PySide6.QtWidgets import (QMainWindow, QWidget, QHBoxLayout, QVBoxLayout, QTreeWidget, QTreeWidgetItem,
                               QSplitter, QStackedWidget, QLineEdit, QComboBox, QCheckBox, QPushButton, QLabel,
                               QToolBar, QStatusBar, QProgressBar, QSlider, QMenu, QInputDialog, QFrame,
                               QFileDialog, QApplication, QDialog, QVBoxLayout as VBox, QMessageBox)

from ..core.config import APP_NAME, APP_VERSION, ALL_EXT
from ..core.db import DB
from ..core.pipeline import Pipeline, ensure_genres
from ..core import tools, pcsearch, onnx_util
from ..core.genres import search_prompt
from .common import (Worker, THUMBS, emoji_icon, ask, info, warn, open_in_explorer, open_file,
                     LIGHT_QSS, DARK_QSS)
from .grid import PhotoBrowser, VIEW_MODES
from .flow import FlowLayout, group
from .people import PeoplePage
from .mapview import MapPage
from . import dialogs as D

def _is_network_path(p):
    """Vero per percorsi di rete (\\\\NAS\\...) e unità di rete (es. Z:), che non hanno Cestino."""
    if p.startswith("\\\\") or p.startswith("//"):
        return True
    if sys.platform.startswith("win") and len(p) > 1 and p[1] == ":":
        try:
            import ctypes
            return ctypes.windll.kernel32.GetDriveTypeW(p[:2] + "\\") == 4
        except Exception:
            return False
    return False


# foto e video di scarsa qualità proposti per l'eliminazione
DISCARD_SQL = ("(p_sharp<0.32 OR p_exposure<0.25 OR (p_face_count>0 AND p_eyes<0.25) "
               "OR (p_is_video=1 AND (p_duration<2 OR p_shake>0.6)))")
DISCARD_SQL_P = DISCARD_SQL.replace("p_", "p.")
DISCARD_SQL = DISCARD_SQL.replace("p_", "")

MESI = ["", "Gennaio", "Febbraio", "Marzo", "Aprile", "Maggio", "Giugno", "Luglio", "Agosto",
        "Settembre", "Ottobre", "Novembre", "Dicembre"]


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.db = DB()
        ensure_genres(self.db)
        onnx_util.set_gpu(self.db.getb("use_gpu", True))
        self.setWindowTitle(f"{APP_NAME} {APP_VERSION}")
        self.resize(1400, 880)
        self.setMinimumSize(760, 520)
        self.view = ("all",)
        self.task = None
        self.queue = []
        self.clip_engine = None
        self._clip_cache = None
        self._build()
        self.apply_theme()
        self.refresh_sidebar()
        self.show_view(("all",))
        self.setup_auto_scan()
        QTimer.singleShot(400, self.startup)

    # ================================================================== costruzione
    def _build(self):
        tb = QToolBar("Principale")
        tb.setIconSize(QSize(22, 22))
        tb.setToolButtonStyle(Qt.ToolButtonTextUnderIcon)
        tb.setMovable(False)
        self.addToolBar(tb)

        def act(emo, text, fn, tip=""):
            a = QAction(emoji_icon(emo), text, self)
            a.setToolTip(tip or text)
            a.triggered.connect(fn)
            tb.addAction(a)
            return a
        act("➕", "Aggiungi", self.add_folder_dialog, "Aggiungi una cartella del PC o del NAS")
        act("🔍", "Cerca nel PC", self.search_whole_pc, "Cerca automaticamente le foto su tutti i dischi del PC")
        act("📥", "Importa", self.import_dialog, "Importa da telefono, scheda SD, chiavetta o NAS")
        act("🔄", "Aggiorna", lambda: self.run_pipeline(), "Cerca foto nuove e completa l'analisi")
        tb.addSeparator()
        act("📤", "Esporta", lambda: self.export_photos(self.target_ids()))
        act("🖨", "Stampa", lambda: self.print_photos(self.target_ids()))
        act("📖", "Fotolibro", lambda: self.photobook(self.target_ids()))
        act("🌐", "Galleria", lambda: self.web_gallery(self.target_ids()))
        act("▶", "Presentazione", lambda: self.slideshow(self.target_ids()))
        tb.addSeparator()
        act("✨", "Album auto", self.auto_album)
        act("🏷", "Generi", lambda: D.GenresDialog(self).exec())
        act("✏", "Rinomina", lambda: self.rename(self.target_ids()))
        act("⚙", "Impostazioni", lambda: D.SettingsDialog(self).exec())
        act("❓", "Guida", self.help)

        central = QWidget()
        self.setCentralWidget(central)
        h = QHBoxLayout(central)
        h.setContentsMargins(0, 0, 0, 0)
        split = QSplitter()
        h.addWidget(split)

        self.sidebar = QTreeWidget()
        self.sidebar.setObjectName("sidebar")
        self.sidebar.setHeaderHidden(True)
        self.sidebar.setIndentation(14)
        self.sidebar.setMinimumWidth(180)
        self.sidebar.itemClicked.connect(self._side_clicked)
        self.sidebar.setContextMenuPolicy(Qt.CustomContextMenu)
        self.sidebar.customContextMenuRequested.connect(self._side_menu)
        split.addWidget(self.sidebar)

        self.stack = QStackedWidget()
        split.addWidget(self.stack)
        split.setSizes([260, 1140])

        # pagina griglia
        page = QWidget()
        v = QVBoxLayout(page)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(0)
        fb = QFrame()
        fb.setObjectName("filterbar")
        fl = QVBoxLayout(fb)
        fl.setContentsMargins(12, 8, 12, 8)
        r1 = QHBoxLayout()
        self.title = QLabel("Tutte le foto")
        self.title.setObjectName("title")
        self.title.setMinimumWidth(120)
        r1.addWidget(self.title, 1)
        self.search = QLineEdit()
        self.search.setPlaceholderText("🔎 Cerca a parole: es. «bambini in spiaggia al tramonto», un nome, un luogo…")
        self.search.setMinimumWidth(200)
        self.search.setMaximumWidth(560)
        self.search.returnPressed.connect(self.do_search)
        r1.addWidget(self.search)
        b = QPushButton("Cerca")
        b.clicked.connect(self.do_search)
        r1.addWidget(b)
        fl.addLayout(r1)
        filt = QWidget()
        r2 = FlowLayout(filt)
        self.f_person = QComboBox()
        self.f_place = QComboBox()
        self.f_genre = QComboBox()
        self.f_year = QComboBox()
        self.f_type = QComboBox()
        self.f_type.addItems(["Foto e video", "Solo foto", "Solo video"])
        self.f_sort = QComboBox()
        self.f_sort.addItems(["Più recenti", "Più vecchie", "Qualità migliore", "Nome file", "Video più lunghi"])
        self.f_best = QCheckBox("⭐ Solo migliori")
        self.f_nodup = QCheckBox("Nascondi doppioni")
        for w in (self.f_person, self.f_place, self.f_genre):
            w.setMaximumWidth(220)
            w.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
            w.setMinimumContentsLength(10)
        for lbl, w in (("Persona", self.f_person), ("Luogo", self.f_place), ("Genere", self.f_genre),
                       ("Anno", self.f_year), ("", self.f_type), ("Ordina", self.f_sort)):
            r2.addWidget(group(QLabel(lbl), w) if lbl else w)
            w.currentIndexChanged.connect(self.reload)
        r2.addWidget(self.f_best)
        r2.addWidget(self.f_nodup)
        self.f_best.toggled.connect(self.reload)
        self.f_nodup.toggled.connect(self.reload)
        br = QPushButton("Azzera filtri")
        br.clicked.connect(self.reset_filters)
        r2.addWidget(br)
        fl.addWidget(filt)
        acts = QWidget()
        self.actionbar = FlowLayout(acts)
        self.lbl_count = QLabel()
        self.lbl_count.setObjectName("hint")
        self.lbl_count.setWordWrap(True)
        self.cb_view = QComboBox()
        self.cb_view.addItems([m[0] for m in VIEW_MODES])
        self.cb_view.setToolTip("Scegli come vedere le foto: icone di varie grandezze, striscia orizzontale o elenco")
        self.actionbar.addWidget(group(QLabel("👁 Vista:"), self.cb_view))
        self.btn_sel_props = QPushButton("✔ Riseleziona tutte le proposte")
        self.btn_sel_props.setObjectName("primary")
        self.btn_sel_props.clicked.connect(self.select_proposals)
        self.btn_sel_all = QPushButton("☑ Seleziona tutto")
        self.btn_sel_all.setToolTip("Seleziona tutte le foto visibili (Ctrl+A)")
        self.btn_sel_all.clicked.connect(lambda: self.grid.selectAll())
        self.btn_desel = QPushButton("☐ Deseleziona")
        self.btn_desel.clicked.connect(lambda: self.grid.clearSelection())
        self.btn_album_sel = QPushButton("📚 Aggiungi ad album")
        self.btn_album_sel.clicked.connect(lambda: self.add_to_album_menu(self.grid.selected_ids(), self.btn_album_sel))
        self.btn_trash_all = QPushButton("🗑 Elimina selezionate")
        self.btn_trash_all.setToolTip("Sposta nel Cestino di Windows le foto selezionate (tasto Canc)")
        self.btn_trash_all.setStyleSheet("QPushButton{background:#dc2626;color:white;border:none}"
                                         "QPushButton:hover{background:#b91c1c}")
        self.btn_trash_all.clicked.connect(self.trash_selected)
        for b in (self.btn_sel_props, self.btn_sel_all, self.btn_desel, self.btn_album_sel, self.btn_trash_all):
            self.actionbar.addWidget(b)
        fl.addWidget(acts)
        fl.addWidget(self.lbl_count)
        v.addWidget(fb)
        self.grid = PhotoBrowser(self.db)
        self.grid.openPhoto.connect(self.open_viewer)
        self.grid.contextMenu.connect(self._grid_menu)
        self.grid.selectionModel().selectionChanged.connect(self._sel_changed)
        self.grid.deletePressed.connect(self.trash_selected)
        v.addWidget(self.grid, 1)
        self.stack.addWidget(page)

        self.people = PeoplePage(self)
        self.people.showPerson.connect(lambda pid: self.show_view(("person", pid)))
        self.people.showCluster.connect(lambda c: self.show_view(("cluster", c)))
        self.people.changed.connect(self.refresh_sidebar)
        self.stack.addWidget(self.people)
        self.mapw = MapPage(self.db)
        self.mapw.placeClicked.connect(lambda pid: self.show_view(("place", pid)))
        self.stack.addWidget(self.mapw)

        sb = QStatusBar()
        self.setStatusBar(sb)
        self.lbl_status = QLabel("Pronto")
        sb.addWidget(self.lbl_status, 1)
        self.pbar = QProgressBar()
        self.pbar.setMaximumWidth(260)
        self.pbar.setVisible(False)
        sb.addPermanentWidget(self.pbar)
        self.btn_stop = QPushButton("⏹ Ferma")
        self.btn_stop.setVisible(False)
        self.btn_stop.clicked.connect(self.stop_task)
        sb.addPermanentWidget(self.btn_stop)
        sb.addPermanentWidget(QLabel("Grandezza:"))
        self.size_slider = QSlider(Qt.Horizontal)
        self.size_slider.setRange(60, 360)
        self.size_slider.setFixedWidth(130)
        self.size_slider.setToolTip("Grandezza delle anteprime")
        self.size_slider.valueChanged.connect(self._size_changed)
        sb.addPermanentWidget(self.size_slider)
        self.cb_view.currentIndexChanged.connect(self._view_mode_changed)
        try:
            self.cb_view.setCurrentIndex(int(self.db.getf("view_mode", 2)))
        except Exception:
            pass
        self._view_mode_changed(self.cb_view.currentIndex())

        sc = QAction(self)
        sc.setShortcut(QKeySequence.Find)
        sc.triggered.connect(lambda: self.search.setFocus())
        self.addAction(sc)

    def _view_mode_changed(self, i):
        name, mode, size = VIEW_MODES[i]
        self.db.set("view_mode", i)
        if mode != "list":
            self.size_slider.blockSignals(True)
            self.size_slider.setValue(size)
            self.size_slider.blockSignals(False)
        self.size_slider.setEnabled(mode != "list")
        self.grid.set_mode(mode, size)

    def _size_changed(self, v):
        self.grid.set_thumb_size(v)

    def apply_theme(self):
        app = QApplication.instance()
        qss = DARK_QSS if self.db.get("theme", "Chiaro") == "Scuro" else LIGHT_QSS
        fs = int(self.db.getf("font_size", 11))
        app.setStyleSheet(qss.replace("font-size: 11pt", f"font-size: {fs}pt"))

    # ================================================================== barra laterale
    def refresh_sidebar(self):
        db = self.db
        expanded = {self.sidebar.topLevelItem(i).text(0).split("  ")[0] for i in range(self.sidebar.topLevelItemCount())
                    if self.sidebar.topLevelItem(i).isExpanded()}
        self.sidebar.clear()
        cnt = lambda sql, a=(): db.val(sql, a, 0)

        def top(text, view, n=None, emo=""):
            it = QTreeWidgetItem([f"{emo}  {text}" + (f"  ({n})" if n is not None else "")])
            it.setData(0, Qt.UserRole, view)
            self.sidebar.addTopLevelItem(it)
            return it

        def child(parent, text, view, n=None):
            it = QTreeWidgetItem([text + (f"  ({n})" if n is not None else "")])
            it.setData(0, Qt.UserRole, view)
            parent.addChild(it)
            return it
        top("Tutte le foto", ("all",), cnt("SELECT COUNT(*) FROM photos WHERE missing=0"), "📷")
        top("Migliori", ("best",), cnt("SELECT COUNT(*) FROM photos WHERE missing=0 AND best=1"), "⭐")
        today = date.today()
        top("Accadde oggi", ("today",), cnt("SELECT COUNT(*) FROM photos WHERE missing=0 AND month=? AND day=? AND year<?",
                                            (today.month, today.day, today.year)), "🎂")
        top("Video", ("video",), cnt("SELECT COUNT(*) FROM photos WHERE missing=0 AND is_video=1"), "🎬")
        top("Doppioni", ("dups",), cnt("SELECT COUNT(*) FROM photos WHERE missing=0 AND dup_best=0"), "🧹")
        top("Da scartare", ("discard",), cnt("SELECT COUNT(*) FROM photos WHERE missing=0 AND dup_best=1 AND " + DISCARD_SQL), "🗑")
        top("Persone", ("people",), cnt("SELECT COUNT(*) FROM persons WHERE hidden=0"), "👤")
        it = top("Luoghi", ("places",), None, "📍")
        for r in db.q("SELECT pl.id, pl.name, COUNT(p.id) n FROM places pl JOIN photos p ON p.place_id=pl.id AND p.missing=0 "
                      "GROUP BY pl.id ORDER BY n DESC"):
            child(it, r["name"], ("place", r["id"]), r["n"])
        n_np = cnt("SELECT COUNT(*) FROM photos WHERE missing=0 AND place_id IS NULL")
        if n_np:
            child(it, "Senza luogo", ("noplace",), n_np)
        top("Mappa", ("map",), None, "🗺")
        it = top("Generi", ("genres",), None, "🏷")
        for r in db.q("SELECT g.id, g.name, COUNT(pg.photo_id) n FROM genres g JOIN photo_genres pg ON pg.genre_id=g.id "
                      "JOIN photos p ON p.id=pg.photo_id AND p.missing=0 WHERE g.enabled=1 GROUP BY g.id ORDER BY g.name"):
            child(it, r["name"], ("genre", r["id"]), r["n"])
        n_ng = cnt("SELECT COUNT(*) FROM photos p WHERE p.missing=0 AND p.id NOT IN (SELECT photo_id FROM photo_genres)")
        if n_ng:
            child(it, "Senza genere", ("nogenre",), n_ng)
        it = top("Eventi", ("events",), None, "🗓")
        for r in db.q("SELECT id, name, count FROM events WHERE count>=3 ORDER BY start DESC LIMIT 500"):
            child(it, r["name"], ("event", r["id"]), r["count"])
        it = top("Linea del tempo", ("timeline",), None, "🕒")
        years = {}
        for r in db.q("SELECT year, month, COUNT(*) n FROM photos WHERE missing=0 AND year IS NOT NULL GROUP BY year, month ORDER BY year DESC, month"):
            if r["year"] not in years:
                years[r["year"]] = child(it, str(r["year"]), ("year", r["year"]), 0)
                years[r["year"]].setData(0, Qt.UserRole + 1, 0)
            yi = years[r["year"]]
            child(yi, MESI[r["month"]], ("month", r["year"], r["month"]), r["n"])
            yi.setData(0, Qt.UserRole + 1, (yi.data(0, Qt.UserRole + 1) or 0) + r["n"])
        for y, yi in years.items():
            yi.setText(0, f"{y}  ({yi.data(0, Qt.UserRole + 1)})")
        self.albums_item = top("Album", ("albums",), cnt("SELECT COUNT(*) FROM albums"), "📚")
        for r in db.q("SELECT a.id, a.name, COUNT(ap.photo_id) n FROM albums a LEFT JOIN album_photos ap ON ap.album_id=a.id GROUP BY a.id ORDER BY a.name"):
            child(self.albums_item, r["name"], ("album", r["id"]), r["n"])
        child(self.albums_item, "➕ Nuovo album…", ("newalbum",))
        it = top("Cartelle", ("folders",), None, "📁")
        for r in db.q("SELECT f.id, f.path, COUNT(p.id) n FROM folders f LEFT JOIN photos p ON p.folder_id=f.id AND p.missing=0 "
                      "WHERE f.enabled=1 GROUP BY f.id ORDER BY f.path"):
            child(it, r["path"], ("folder", r["id"]), r["n"])
        for i in range(self.sidebar.topLevelItemCount()):
            t = self.sidebar.topLevelItem(i)
            if t.text(0).split("  ")[0] in expanded:
                t.setExpanded(True)
        self._fill_filters()

    def _fill_filters(self):
        def fill(cb, rows, all_text):
            cur = cb.currentData()
            cb.blockSignals(True)
            cb.clear()
            cb.addItem(all_text, None)
            for r in rows:
                cb.addItem(str(r[1]), r[0])
            i = cb.findData(cur)
            cb.setCurrentIndex(max(0, i))
            cb.blockSignals(False)
        db = self.db
        fill(self.f_person, db.q("SELECT id, name FROM persons WHERE hidden=0 ORDER BY name"), "Tutte")
        fill(self.f_place, db.q("SELECT id, name FROM places ORDER BY name"), "Tutti")
        fill(self.f_genre, db.q("SELECT id, name FROM genres WHERE enabled=1 ORDER BY name"), "Tutti")
        fill(self.f_year, db.q("SELECT DISTINCT year, year FROM photos WHERE year IS NOT NULL AND missing=0 ORDER BY year DESC"), "Tutti")

    def _side_clicked(self, it):
        v = it.data(0, Qt.UserRole)
        if not v:
            return
        v = tuple(v)
        if v[0] in ("places", "genres", "events", "timeline", "albums", "folders"):
            it.setExpanded(not it.isExpanded())
            return
        if v[0] == "newalbum":
            self.new_album()
            return
        self.show_view(v)

    def _side_menu(self, pos):
        it = self.sidebar.itemAt(pos)
        if not it or not it.data(0, Qt.UserRole):
            return
        v = tuple(it.data(0, Qt.UserRole))
        m = QMenu(self)
        if v[0] == "album":
            aid = v[1]
            ids = lambda: [r[0] for r in self.db.q("SELECT photo_id FROM album_photos WHERE album_id=? ORDER BY pos", (aid,))]
            name = self.db.val("SELECT name FROM albums WHERE id=?", (aid,))
            acts = {
                m.addAction("📤 Esporta album"): lambda: self.export_photos(ids()),
                m.addAction("🖨 Stampa album"): lambda: self.print_photos(ids()),
                m.addAction("📖 Fotolibro PDF"): lambda: self.photobook(ids(), name),
                m.addAction("🌐 Galleria web"): lambda: self.web_gallery(ids(), name),
                m.addAction("▶ Presentazione"): lambda: self.slideshow(ids()),
                m.addAction("✏ Rinomina album"): lambda: self._rename_album(aid, name),
                m.addAction("🗑 Elimina album (le foto restano)"): lambda: self._delete_album(aid, name),
            }
        elif v[0] == "event":
            name = self.db.val("SELECT name FROM events WHERE id=?", (v[1],))
            acts = {m.addAction("✏ Rinomina evento"): lambda: self._rename_event(v[1], name),
                    m.addAction("📚 Crea album da questo evento"): lambda: self._album_from(name, self.query_ids(("event", v[1])))}
        elif v[0] == "place":
            name = self.db.val("SELECT name FROM places WHERE id=?", (v[1],))
            acts = {m.addAction("✏ Rinomina luogo"): lambda: self._rename_place(v[1], name)}
        elif v[0] == "folder":
            path = self.db.val("SELECT path FROM folders WHERE id=?", (v[1],))
            acts = {m.addAction("📂 Apri in Esplora risorse"): lambda: open_file(path),
                    m.addAction("➖ Togli dal catalogo"): lambda: self._remove_folder(v[1], path)}
        else:
            return
        ch = m.exec(self.sidebar.mapToGlobal(pos))
        if ch in acts:
            acts[ch]()

    # ================================================================== viste e filtri
    def reset_filters(self):
        for cb in (self.f_person, self.f_place, self.f_genre, self.f_year, self.f_type):
            cb.blockSignals(True)
            cb.setCurrentIndex(0)
            cb.blockSignals(False)
        self.f_best.blockSignals(True)
        self.f_best.setChecked(False)
        self.f_best.blockSignals(False)
        self.search.clear()
        if self.view[0] == "search":
            self.view = ("all",)
        self.reload()

    def view_title(self, v):
        db = self.db
        k = v[0]
        return {
            "all": "Tutte le foto", "best": "⭐ Migliori per album", "today": "🎂 Accadde oggi",
            "video": "🎬 Video", "dups": "🧹 Doppioni", "discard": "🗑 Foto e video da scartare", "noplace": "Foto senza luogo", "nogenre": "🏷 Foto senza genere (tasto destro → Aggiungi genere)",
            "person": lambda: "👤 " + (db.val("SELECT name FROM persons WHERE id=?", (v[1],), "")),
            "cluster": lambda: "👤 Persona da riconoscere",
            "place": lambda: "📍 " + db.val("SELECT name FROM places WHERE id=?", (v[1],), ""),
            "genre": lambda: "🏷 " + db.val("SELECT name FROM genres WHERE id=?", (v[1],), ""),
            "event": lambda: "🗓 " + db.val("SELECT name FROM events WHERE id=?", (v[1],), ""),
            "year": lambda: f"🕒 {v[1]}", "month": lambda: f"🕒 {MESI[v[2]]} {v[1]}",
            "album": lambda: "📚 " + db.val("SELECT name FROM albums WHERE id=?", (v[1],), ""),
            "folder": lambda: "📁 " + db.val("SELECT path FROM folders WHERE id=?", (v[1],), ""),
            "search": lambda: f"🔎 «{v[1]}»",
        }.get(k, "")

    def show_view(self, v):
        v = tuple(v)
        if v[0] == "people":
            self.view = v
            self.people.refresh()
            self.stack.setCurrentWidget(self.people)
            return
        if v[0] == "map":
            self.view = v
            self.mapw.refresh()
            self.stack.setCurrentWidget(self.mapw)
            return
        self.view = v
        self.stack.setCurrentWidget(self.stack.widget(0))
        t = self.view_title(v)
        self.title.setText(t() if callable(t) else t)
        self.btn_sel_props.setVisible(v[0] in ("dups", "discard"))
        self._preselect = True
        self.grid.show_dup_badges = v[0] == "dups"
        self.reload()

    def query_ids(self, v=None, with_filters=True):
        v = v or self.view
        k = v[0]
        where, args = ["p.missing=0"], []
        order = None
        if k == "best":
            where.append("p.best=1")
        elif k == "today":
            t = date.today()
            where += ["p.month=?", "p.day=?", "p.year<?"]
            args += [t.month, t.day, t.year]
        elif k == "video":
            where.append("p.is_video=1")
        elif k == "dups":
            # tutti i membri dei gruppi, uno accanto all'altro: prima quella da tenere
            where.append("p.dup_group IN (SELECT dup_group FROM photos WHERE missing=0 AND dup_best=0 AND dup_group IS NOT NULL)")
            order = "p.dup_group, p.dup_best DESC, p.taken"
        elif k == "discard":
            where.append("p.dup_best=1 AND " + DISCARD_SQL_P)
            order = "p.quality ASC"
        elif k == "noplace":
            where.append("p.place_id IS NULL")
        elif k == "nogenre":
            where.append("p.id NOT IN (SELECT photo_id FROM photo_genres)")
        elif k == "person":
            where.append("p.id IN (SELECT photo_id FROM faces WHERE person_id=? AND ignored=0)")
            args.append(v[1])
        elif k == "cluster":
            where.append("p.id IN (SELECT photo_id FROM faces WHERE cluster=? AND person_id IS NULL AND ignored=0)")
            args.append(v[1])
        elif k == "place":
            where.append("p.place_id=?")
            args.append(v[1])
        elif k == "genre":
            where.append("p.id IN (SELECT photo_id FROM photo_genres WHERE genre_id=?)")
            args.append(v[1])
        elif k == "event":
            where.append("p.event_id=?")
            args.append(v[1])
        elif k == "year":
            where.append("p.year=?")
            args.append(v[1])
        elif k == "month":
            where += ["p.year=?", "p.month=?"]
            args += [v[1], v[2]]
        elif k == "album":
            where.append("p.id IN (SELECT photo_id FROM album_photos WHERE album_id=?)")
            args.append(v[1])
        elif k == "folder":
            where.append("p.folder_id=?")
            args.append(v[1])
        if with_filters:
            if self.f_person.currentData():
                where.append("p.id IN (SELECT photo_id FROM faces WHERE person_id=? AND ignored=0)")
                args.append(self.f_person.currentData())
            if self.f_place.currentData():
                where.append("p.place_id=?")
                args.append(self.f_place.currentData())
            if self.f_genre.currentData():
                where.append("p.id IN (SELECT photo_id FROM photo_genres WHERE genre_id=?)")
                args.append(self.f_genre.currentData())
            if self.f_year.currentData():
                where.append("p.year=?")
                args.append(self.f_year.currentData())
            if self.f_type.currentIndex() == 1:
                where.append("p.is_video=0")
            elif self.f_type.currentIndex() == 2:
                where.append("p.is_video=1")
            if self.f_best.isChecked():
                where.append("p.best=1")
            if self.f_nodup.isChecked() and k not in ("dups", "discard"):
                where.append("p.dup_best=1")
        if order is None:
            order = {0: "p.taken DESC", 1: "p.taken ASC", 2: "p.quality DESC", 3: "p.filename",
                     4: "COALESCE(p.duration, 0) DESC, p.taken DESC"}[self.f_sort.currentIndex()]
            if k == "album":
                order = "(SELECT pos FROM album_photos WHERE album_id=%d AND photo_id=p.id), p.taken" % v[1]
        sql = f"SELECT p.id FROM photos p WHERE {' AND '.join(where)} ORDER BY {order}"
        return [r[0] for r in self.db.q(sql, args)]

    def reload(self):
        if self.stack.currentIndex() != 0:
            return
        if self.view[0] == "search":
            ids, reasons = self._search_ids(self.view[1]), {}
        else:
            ids = self.query_ids()
            reasons = {}
            if self.view[0] == "dups":
                rows = self.db.q(f"SELECT id, dup_group, dup_best, sha1, width, height, path FROM photos WHERE id IN ({','.join(map(str, ids)) or '0'})")
                keep = {r["dup_group"]: r for r in rows if r["dup_best"]}
                for r in rows:
                    k = keep.get(r["dup_group"])
                    if r["dup_best"]:
                        reasons[r["id"]] = "DA TENERE: è la versione migliore del gruppo"
                    elif k is not None:
                        what = "copia identica" if r["sha1"] == k["sha1"] else (
                            "copia ridotta" if (r["width"] or 0) * (r["height"] or 0) < 0.8 * (k["width"] or 0) * (k["height"] or 0)
                            else "quasi uguale")
                        reasons[r["id"]] = f"DOPPIONE ({what}) di {Path(k['path']).name}"
            elif self.view[0] == "discard":
                for r in self.db.q(f"SELECT id, dup_best, sharp, exposure, eyes, face_count, is_video, duration, shake FROM photos WHERE id IN ({','.join(map(str, ids)) or '0'})"):
                    rs = []
                    if r["sharp"] is not None and r["sharp"] < 0.32:
                        rs.append("sfocata o mossa")
                    if r["exposure"] is not None and r["exposure"] < 0.25:
                        rs.append("troppo scura o chiara")
                    if r["face_count"] and r["eyes"] is not None and r["eyes"] < 0.25:
                        rs.append("occhi chiusi")
                    if r["is_video"] and r["duration"] is not None and r["duration"] < 2:
                        rs.append("video brevissimo (forse partito per sbaglio)")
                    if r["is_video"] and r["shake"] is not None and r["shake"] > 0.6:
                        rs.append("video molto mosso")
                    reasons[r["id"]] = ", ".join(rs)
        self.grid.model_.set_ids(ids, reasons)
        if self.view[0] in ("dups", "discard") and getattr(self, "_preselect", False):
            # appena aperta la pagina le proposte sono già selezionate: si tolgono con un clic sul cerchio
            self.select_proposals()
        self._preselect = False
        self._sel_changed()

    def _sel_changed(self, *a):
        n = len(self.grid.model_.ids)
        s = len(self.grid.selected_rows())
        txt = f"{n} elementi"
        if s:
            txt += f" · {s} selezionati"
        if self.view[0] == "dups":
            txt += (" · Verde = da tenere, rosso = doppione. I doppioni sono già selezionati: "
                    "clic sul cerchio per togliere quelli da conservare, poi «Elimina selezionate».")
        elif self.view[0] == "discard":
            txt += (" · Le proposte sono già selezionate (passa sopra per vedere il motivo): "
                    "clic sul cerchio per togliere quelle da conservare.")
        elif not s:
            txt += " · Clic sul cerchio in alto a sinistra per selezionare più foto"
        self.lbl_count.setText(txt)
        self.btn_trash_all.setText(f"🗑 Elimina selezionate ({s})" if s else "🗑 Elimina selezionate")
        for b in (self.btn_desel, self.btn_album_sel, self.btn_trash_all):
            b.setEnabled(bool(s))

    def select_proposals(self):
        m = self.grid.model_
        rows = [row for row, pid in enumerate(m.ids)
                if not (self.view[0] == "dups" and m.meta.get(pid) and m.meta[pid]["dup_best"])]
        self.grid.select_rows(rows)

    def trash_selected(self):
        ids = self.grid.selected_ids()
        if not ids:
            info(self, "Elimina", "Seleziona prima le foto: clic sul cerchio in alto a sinistra di ogni foto, "
                                  "oppure Ctrl+clic, oppure «Seleziona tutto».")
            return
        note = ""
        if self.view[0] == "discard":
            # le copie identiche di una foto da scartare sono da scartare anche loro,
            # altrimenti dopo l'eliminazione comparirebbe la copia al suo posto
            q = ",".join(map(str, ids))
            # solo copie identiche (stesso contenuto) o copie anch'esse da scartare: mai una versione buona
            copies = [r[0] for r in self.db.q(
                f"SELECT p.id FROM photos p WHERE p.missing=0 AND p.id NOT IN ({q}) AND ("
                f" p.sha1 IN (SELECT sha1 FROM photos WHERE id IN ({q}) AND sha1 IS NOT NULL) OR ("
                f" p.dup_group IN (SELECT dup_group FROM photos WHERE id IN ({q}) AND dup_group IS NOT NULL)"
                f" AND {DISCARD_SQL_P}))")]
            if copies:
                note = f"\n\nAlcune di queste foto hanno anche {len(copies)} copie identiche o quasi: anche quelle sono da scartare e verranno eliminate."
                ids = ids + copies
        if self.trash_photos(ids, self, note):
            self.run_postprocess_quiet()

    def target_ids(self):
        sel = self.grid.selected_ids()
        if sel:
            return sel
        if self.stack.currentIndex() == 0:
            return self.grid.all_ids()
        return []

    # ================================================================== ricerca a parole
    def _clip(self):
        from ..core.clip_ai import clip_available, ClipEngine
        if self.clip_engine is None and clip_available():
            try:
                QApplication.setOverrideCursor(Qt.WaitCursor)
                self.clip_engine = ClipEngine()
            except Exception:
                self.clip_engine = False
            finally:
                QApplication.restoreOverrideCursor()
        return self.clip_engine or None

    def _clip_matrix(self):
        if self._clip_cache is None:
            rows = self.db.q("SELECT id, clip FROM photos WHERE clip IS NOT NULL AND missing=0 AND is_video=0 "
                             "UNION ALL SELECT vf.photo_id, vf.clip FROM video_frames vf JOIN photos p ON p.id=vf.photo_id "
                             "WHERE p.missing=0 AND vf.clip IS NOT NULL "
                             "UNION ALL SELECT id, clip FROM photos WHERE is_video=1 AND clip IS NOT NULL AND missing=0 "
                             "AND id NOT IN (SELECT photo_id FROM video_frames)")
            if not rows:
                return [], None
            ids = [r[0] for r in rows]
            M = np.stack([np.frombuffer(r[1], dtype=np.float16) for r in rows]).astype(np.float32)
            self._clip_cache = (ids, M)
        return self._clip_cache

    def do_search(self):
        t = self.search.text().strip()
        if not t:
            self.reset_filters()
            return
        self.view = ("search", t)
        self.stack.setCurrentIndex(0)
        self.title.setText(f"🔎 «{t}»")
        self.btn_sel_props.setVisible(False)
        self.grid.show_dup_badges = False
        self.reload()

    def _search_ids(self, text):
        db = self.db
        allowed = set(self.query_ids(("all",)))
        exact = []
        like = f"%{text}%"
        for r in db.q("SELECT DISTINCT f.photo_id FROM faces f JOIN persons pe ON pe.id=f.person_id WHERE pe.name LIKE ? AND f.ignored=0", (like,)):
            exact.append(r[0])
        for r in db.q("SELECT p.id FROM photos p JOIN places pl ON pl.id=p.place_id WHERE pl.name LIKE ?", (like,)):
            exact.append(r[0])
        for r in db.q("SELECT pg.photo_id FROM photo_genres pg JOIN genres g ON g.id=pg.genre_id WHERE g.name LIKE ?", (like,)):
            exact.append(r[0])
        for r in db.q("SELECT id FROM photos WHERE filename LIKE ? OR path LIKE ?", (like, like)):
            exact.append(r[0])
        for r in db.q("SELECT p.id FROM photos p JOIN events e ON e.id=p.event_id WHERE e.name LIKE ?", (like,)):
            exact.append(r[0])
        out = list(dict.fromkeys(i for i in exact if i in allowed))
        clip = self._clip()
        if clip:
            ids, M = self._clip_matrix()
            if M is not None:
                q = clip.encode_text([search_prompt(text)])[0]
                s = M @ q
                order = np.argsort(-s)
                top = s[order[0]] if len(order) else 0
                seen = set(out)
                for j in order[:600]:
                    if s[j] < max(0.20, top - 0.07):
                        break
                    if ids[j] in allowed and ids[j] not in seen:
                        out.append(ids[j])
        return out

    # ================================================================== menu sulle foto
    def _grid_menu(self, gpos, pid_under):
        ids = self.grid.selected_ids()
        if not ids or (pid_under is not None and pid_under not in ids):
            if pid_under is None:
                return
            ids = [pid_under]
        m = QMenu(self)
        a = {}
        a[m.addAction(f"🔍 Apri ({len(ids)} selezionate)" if len(ids) > 1 else "🔍 Apri")] = lambda: self.open_viewer(ids[0])
        sub = m.addMenu("📚 Aggiungi ad album")
        for r in self.db.q("SELECT id, name FROM albums ORDER BY name"):
            a[sub.addAction(r["name"])] = (lambda aid=r["id"]: self.add_to_album(ids, aid))
        sub.addSeparator()
        a[sub.addAction("➕ Nuovo album con queste foto…")] = lambda: self.new_album(ids)
        if self.view[0] == "album":
            a[m.addAction("➖ Togli dall'album")] = lambda: self.remove_from_album(ids, self.view[1])
        m.addSeparator()
        a[m.addAction("📤 Esporta…")] = lambda: self.export_photos(ids)
        a[m.addAction("🖨 Stampa…")] = lambda: self.print_photos(ids)
        a[m.addAction("📖 Fotolibro PDF…")] = lambda: self.photobook(ids)
        a[m.addAction("▶ Presentazione")] = lambda: self.slideshow(ids)
        m.addSeparator()
        a[m.addAction("📍 Imposta luogo…")] = lambda: self.set_place(ids)
        gsub = m.addMenu("🏷 Aggiungi genere")
        for r in self.db.q("SELECT id, name FROM genres WHERE enabled=1 ORDER BY name"):
            a[gsub.addAction(r["name"])] = (lambda gid=r["id"]: self.add_genre(ids, gid))
        if self.view[0] == "genre":
            a[m.addAction("🏷 Togli da questo genere")] = lambda: self.remove_genre(ids, self.view[1])
        a[m.addAction("✏ Rinomina file…")] = lambda: self.rename(ids)
        if len(ids) == 1:
            def _edit():
                from .viewer import EditorDialog
                p = self.db.val("SELECT path FROM photos WHERE id=?", (ids[0],))
                dlg = EditorDialog(self, p)
                if dlg.exec() and dlg.saved:
                    self.add_files_to_catalog([str(dlg.saved)])
            a[m.addAction("✨ Ritocca…")] = _edit
            a[m.addAction("📂 Mostra nella cartella")] = lambda: open_in_explorer(self.db.val("SELECT path FROM photos WHERE id=?", (ids[0],)))
        vids = [i for i in ids if self.db.val("SELECT is_video FROM photos WHERE id=?", (i,))]
        if vids:
            a[m.addAction(f"🎞 Estrai i fotogrammi migliori come foto ({len(vids)} video)")] = lambda: self.extract_frames(vids)
        a[m.addAction("📝 Scrivi file XMP (etichette per altri programmi)")] = lambda: self.write_xmp(ids)
        m.addSeparator()
        a[m.addAction("🗑 Sposta nel Cestino")] = lambda: self.trash_photos(ids, self) and self.reload()
        ch = m.exec(gpos)
        if ch in a:
            a[ch]()

    def open_viewer(self, pid):
        from .viewer import Viewer
        ids = self.grid.all_ids()
        v = Viewer(self, ids, pid)
        v.changed.connect(lambda: setattr(self, "_dirty", True))
        self._dirty = False
        v.exec()
        if self._dirty:
            self.refresh_sidebar()
            self.reload()

    # ================================================================== album
    def new_album(self, ids=None):
        name, ok = QInputDialog.getText(self, "Nuovo album", "Nome dell'album:")
        if not ok or not name.strip():
            return None
        name = name.strip()
        self.db.ex("INSERT OR IGNORE INTO albums(name) VALUES(?)", (name,))
        aid = self.db.val("SELECT id FROM albums WHERE name=?", (name,))
        if ids:
            self.add_to_album(ids, aid)
        self.refresh_sidebar()
        self.albums_item.setExpanded(True)
        return aid

    def _album_from(self, name, ids):
        n = name
        k = 2
        while self.db.val("SELECT 1 FROM albums WHERE name=?", (n,)):
            n = f"{name} ({k})"
            k += 1
        self.db.ex("INSERT INTO albums(name) VALUES(?)", (n,))
        aid = self.db.val("SELECT id FROM albums WHERE name=?", (n,))
        self.add_to_album(ids, aid)
        self.refresh_sidebar()
        self.show_view(("album", aid))

    def add_to_album(self, ids, aid):
        pos = self.db.val("SELECT MAX(pos) FROM album_photos WHERE album_id=?", (aid,), 0)
        self.db.exmany("INSERT OR IGNORE INTO album_photos(album_id,photo_id,pos) VALUES(?,?,?)",
                       [(aid, pid, pos + i + 1) for i, pid in enumerate(ids)])
        self.refresh_sidebar()
        self.statusBar().showMessage(f"{len(ids)} foto aggiunte all'album", 4000)

    def add_to_album_menu(self, ids, widget):
        m = QMenu(self)
        for r in self.db.q("SELECT id, name FROM albums ORDER BY name"):
            act = m.addAction(r["name"])
            act.setData(r["id"])
        m.addSeparator()
        new = m.addAction("➕ Nuovo album…")
        ch = m.exec(widget.mapToGlobal(widget.rect().bottomLeft()))
        if ch == new:
            self.new_album(ids)
        elif ch:
            self.add_to_album(ids, ch.data())

    def remove_from_album(self, ids, aid):
        self.db.exmany("DELETE FROM album_photos WHERE album_id=? AND photo_id=?", [(aid, i) for i in ids])
        self.refresh_sidebar()
        self.reload()

    def _rename_album(self, aid, name):
        new, ok = QInputDialog.getText(self, "Rinomina album", "Nuovo nome:", text=name)
        if ok and new.strip():
            try:
                self.db.ex("UPDATE albums SET name=? WHERE id=?", (new.strip(), aid))
            except Exception:
                warn(self, "Album", "Esiste già un album con questo nome.")
            self.refresh_sidebar()

    def _delete_album(self, aid, name):
        if ask(self, "Elimina album", f"Eliminare l'album «{name}»?\nLe foto NON vengono cancellate."):
            self.db.ex("DELETE FROM album_photos WHERE album_id=?", (aid,))
            self.db.ex("DELETE FROM albums WHERE id=?", (aid,))
            self.refresh_sidebar()
            if self.view == ("album", aid):
                self.show_view(("all",))

    def auto_album(self):
        dlg = D.AutoAlbumDialog(self)
        if not dlg.exec():
            return
        ids = dlg.pick()
        if not ids:
            info(self, "Album automatico", "Nessuna foto corrisponde alle scelte fatte.")
            return
        self._album_from(dlg.name.text().strip() or f"Album automatico {datetime.now():%d-%m-%Y}", ids)

    def _rename_event(self, eid, name):
        new, ok = QInputDialog.getText(self, "Rinomina evento", "Nome dell'evento:", text=name)
        if ok and new.strip():
            self.db.ex("UPDATE events SET name=?, custom_name=1 WHERE id=?", (new.strip(), eid))
            self.refresh_sidebar()

    def _rename_place(self, plid, name):
        new, ok = QInputDialog.getText(self, "Rinomina luogo", "Nome del luogo:", text=name)
        if ok and new.strip():
            other = self.db.val("SELECT id FROM places WHERE name=? AND id<>?", (new.strip(), plid))
            if other:
                self.db.ex("UPDATE photos SET place_id=? WHERE place_id=?", (other, plid))
                self.db.ex("DELETE FROM places WHERE id=?", (plid,))
            else:
                self.db.ex("UPDATE places SET name=?, city=? WHERE id=?", (new.strip(), new.strip(), plid))
            self.refresh_sidebar()

    def _remove_folder(self, fid, path):
        if ask(self, "Togli cartella", f"Togliere dal catalogo:\n{path}\n\nLe foto sul disco NON vengono cancellate."):
            self.db.ex("UPDATE folders SET enabled=0 WHERE id=?", (fid,))
            self.db.ex("UPDATE photos SET missing=1 WHERE folder_id=?", (fid,))
            self.refresh_sidebar()
            self.show_view(("all",))

    # ================================================================== azioni sulle foto
    def set_place(self, ids):
        dlg = D.PlaceDialog(self, self.db, len(ids))
        if not dlg.exec():
            return
        if dlg.clear.isChecked():
            self.db.exmany("UPDATE photos SET place_id=NULL, place_manual=1 WHERE id=?", [(i,) for i in ids])
        else:
            name = dlg.cb.currentText().strip()
            if not name:
                return
            self.db.ex("INSERT OR IGNORE INTO places(name, city) VALUES(?,?)", (name, name.split(" (")[0].split(",")[0]))
            plid = self.db.val("SELECT id FROM places WHERE name=?", (name,))
            self.db.exmany("UPDATE photos SET place_id=?, place_manual=1 WHERE id=?", [(plid, i) for i in ids])
        self._after_tag_change(ids)

    def add_genre(self, ids, gid):
        self.db.exmany("INSERT OR REPLACE INTO photo_genres(photo_id,genre_id,score,manual) VALUES(?,?,1,1)", [(i, gid) for i in ids])
        self._after_tag_change(ids)

    def remove_genre(self, ids, gid):
        self.db.exmany("DELETE FROM photo_genres WHERE photo_id=? AND genre_id=?", [(i, gid) for i in ids])
        self._after_tag_change(ids)

    def _after_tag_change(self, ids):
        if self.db.getb("xmp_auto", False):
            self.write_xmp(ids, quiet=True)
        self.refresh_sidebar()
        self.reload()

    def name_faces(self, face_ids, name, person_id=None):
        if person_id is None:
            self.db.ex("INSERT OR IGNORE INTO persons(name) VALUES(?)", (name,))
            person_id = self.db.val("SELECT id FROM persons WHERE name=?", (name,))
            self.db.ex("UPDATE persons SET hidden=0 WHERE id=?", (person_id,))
        self.db.exmany("UPDATE faces SET person_id=?, confirmed=1, cluster=NULL WHERE id=?", [(person_id, f) for f in face_ids])
        # riconosco la stessa persona nelle altre foto
        self.run_task(lambda w: Pipeline(DB(), progress=w.progress.emit, cancelled=w.is_cancelled).cluster_faces(),
                      "Cerco la stessa persona nelle altre foto…", lambda _: (self.refresh_sidebar(),
                                                                             self.people.refresh() if self.view[0] == "people" else self.reload()))
        if self.db.getb("xmp_auto", False):
            ph = [r[0] for r in self.db.q(f"SELECT DISTINCT photo_id FROM faces WHERE id IN ({','.join(map(str, face_ids))})")]
            self.write_xmp(ph, quiet=True)

    def extract_frames(self, vids):
        n, ok = QInputDialog.getInt(self, "Fotogrammi dai video",
                                    "Quanti fotogrammi salvare per ogni video?\n"
                                    "Verranno scelti i più nitidi e salvati come foto in una cartella accanto al video.",
                                    5, 1, 30)
        if not ok:
            return
        from ..core import video as vd

        def job(w):
            db = DB()
            out = []
            for k, pid in enumerate(vids, 1):
                if w.is_cancelled():
                    break
                r = db.one("SELECT path, taken FROM photos WHERE id=?", (pid,))
                w.progress.emit(f"Estraggo i fotogrammi dal video {k} di {len(vids)}…", k, len(vids))
                out += vd.extract_best_frames(r["path"], r["taken"] or "", n=n)
            return out

        def done(files):
            if files:
                self.add_files_to_catalog([str(f) for f in files])
                self._done_open(f"Salvati {len(files)} fotogrammi come foto.\nLi trovi anche nel catalogo.", str(Path(files[0]).parent))
            else:
                info(self, "Fotogrammi", "Non ho trovato fotogrammi abbastanza nitidi.")
        self.run_task(job, "Estraggo i fotogrammi migliori…", done)

    def write_xmp(self, ids, quiet=False):
        n = 0
        for pid in ids:
            try:
                tools.write_xmp(self.db, pid)
                n += 1
            except Exception:
                pass
        if not quiet:
            info(self, "XMP", f"Scritti {n} file XMP accanto alle foto.\nWindows, Lightroom e digiKam potranno leggere persone, luogo e generi.")

    def trash_photos(self, ids, parent=None, extra_note=""):
        """Sposta i file nel Cestino (o, per il NAS, nella cartella «_da_eliminare», che non viene catalogata).
        Controlla che ogni file sia davvero sparito e avvisa se qualcosa non è andato."""
        ids = list(dict.fromkeys(ids))
        if not ids:
            return False
        if not ask(parent or self, "Elimina",
                   f"Spostare {len(ids)} file nel Cestino di Windows?{extra_note}\n\n"
                   "(Le foto sul NAS, che non ha Cestino, vanno nella cartella «_da_eliminare» accanto alla foto.)"):
            return False
        try:
            from send2trash import send2trash
        except Exception:
            send2trash = None
        done, moved, failed = 0, 0, []
        QApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            for k, pid in enumerate(ids):
                if k % 20 == 0:
                    self.lbl_status.setText(f"Elimino {k + 1} di {len(ids)}…")
                    QApplication.processEvents()
                p = self.db.val("SELECT path FROM photos WHERE id=?", (pid,))
                if not p:
                    continue
                p = os.path.normpath(p)
                err = None
                if os.path.exists(p):
                    if send2trash and not _is_network_path(p):
                        try:
                            send2trash(p)
                        except Exception as e:
                            err = e
                    if os.path.exists(p):
                        # NAS o Cestino non disponibile: sposto in «_da_eliminare»
                        try:
                            d = Path(p).parent / "_da_eliminare"
                            d.mkdir(exist_ok=True)
                            shutil.move(p, str(tools.unique_path(d / Path(p).name)))
                            moved += 1
                        except Exception as e:
                            err = e
                if os.path.exists(p):
                    failed.append((p, str(err) if err else "file in uso o senza permesso"))
                    continue
                self.db.ex("UPDATE photos SET missing=1 WHERE id=?", (pid,))
                self.db.ex("DELETE FROM album_photos WHERE photo_id=?", (pid,))
                done += 1
        finally:
            QApplication.restoreOverrideCursor()
            self.lbl_status.setText("Pronto")
        self._clip_cache = None
        # tolgo subito dalla vista le foto eliminate
        gone = set(ids) - {pid for pid in ids if self.db.val("SELECT missing FROM photos WHERE id=?", (pid,)) == 0}
        m = self.grid.model_
        keep_sel = [pid for pid in self.grid.selected_ids() if pid not in gone]
        m.set_ids([pid for pid in m.ids if pid not in gone], m.reasons)
        self.grid.select_ids(keep_sel)
        self.refresh_sidebar()
        msg = f"Eliminati {done} file."
        if moved:
            msg += f"\n{moved} erano sul NAS e sono stati messi nelle cartelle «_da_eliminare» (non entrano nel catalogo): puoi svuotarle quando vuoi."
        if failed:
            msg += f"\n\nNon è stato possibile eliminare {len(failed)} file:\n" + "\n".join(
                f"• {Path(p).name} – {e[:120]}" for p, e in failed[:10])
            if len(failed) > 10:
                msg += f"\n… e altri {len(failed) - 10}"
            msg += "\n\nSuccede se il file è aperto in un altro programma o se la cartella è protetta."
            warn(parent or self, "Elimina", msg)
        else:
            self.statusBar().showMessage(msg.replace("\n", " "), 8000)
        return True

    def export_photos(self, ids):
        if not ids:
            return info(self, "Esporta", "Seleziona prima delle foto (o apri un album).")
        dlg = D.ExportDialog(self, len(ids))
        if not dlg.exec():
            return
        self.db.set("export_dest", dlg.dst.text())
        args = dict(dest=dlg.dst.text(), max_side=dlg.max_side(), as_zip=dlg.zip.isChecked(),
                    pattern=dlg.pattern.text().strip(), watermark=dlg.wm.text().strip(), with_xmp=dlg.xmp.isChecked())
        self.run_task(lambda w: tools.export_photos(DB(), ids, progress=w.progress.emit, cancelled=w.is_cancelled, **args),
                      "Esporto le foto…", lambda res: self._done_open(f"Esportati {len(res)} file.", args["dest"]))

    def _done_open(self, msg, folder):
        if ask(self, "Fatto", msg + "\n\nAprire la cartella?"):
            open_file(folder)

    def print_photos(self, ids):
        if not ids:
            return info(self, "Stampa", "Seleziona prima delle foto.")
        D.print_photos(self, self.db, ids)

    def photobook(self, ids, title=""):
        if not ids:
            return info(self, "Fotolibro", "Seleziona prima delle foto o apri un album.")
        if not title and self.view[0] == "album":
            title = self.db.val("SELECT name FROM albums WHERE id=?", (self.view[1],), "")
        dlg = D.PhotobookDialog(self, len(ids), title)
        if not dlg.exec():
            return
        out, _ = QFileDialog.getSaveFileName(self, "Salva il fotolibro",
                                             str(Path(self.db.get("export_dest", str(Path.home() / "Desktop"))) / f"{tools.safe_name(dlg.title.text())}.pdf"),
                                             "PDF (*.pdf)")
        if not out:
            return
        from ..core.photobook import make_photobook
        args = dict(title=dlg.title.text(), subtitle=dlg.sub.text(), theme=dlg.theme.currentText(),
                    orientation=dlg.orient.currentText(), captions=dlg.cap.currentText(), per_page=dlg.per.currentText())
        self.run_task(lambda w: make_photobook(DB(), ids, out, progress=w.progress.emit, cancelled=w.is_cancelled, **args),
                      "Creo il fotolibro…", lambda res: ask(self, "Fotolibro pronto", f"Creato:\n{out}\n\nAprirlo?") and open_file(out))

    def web_gallery(self, ids, title=""):
        if not ids:
            return info(self, "Galleria", "Seleziona prima delle foto o apri un album.")
        dlg = D.GalleryDialog(self, self.db, title)
        if not dlg.exec():
            return
        t, dst = dlg.title.text(), dlg.dst.text()
        self.run_task(lambda w: tools.web_gallery(DB(), ids, dst, t, progress=w.progress.emit),
                      "Creo la galleria web…", lambda res: ask(self, "Galleria pronta", f"Creata:\n{res}\n\nAprirla nel browser?") and open_file(str(res)))

    def slideshow(self, ids):
        if not ids:
            return info(self, "Presentazione", "Non ci sono foto da mostrare.")
        dlg = D.SlideshowDialog(self, self.db, len(ids))
        if not dlg.exec():
            return
        self.db.set("slide_sec", dlg.sec.value())
        self.db.set("slide_music", dlg.music.text())
        from .slideshow import Slideshow
        self._show = Slideshow(self.db, ids, dlg.sec.value(), dlg.music.text(), dlg.shuffle.isChecked(), dlg.caps.isChecked())
        self._show.showFullScreen()

    def rename(self, ids):
        ids = [i for i in ids]
        if not ids:
            return info(self, "Rinomina", "Seleziona prima i file da rinominare.")
        if len(ids) > 2000:
            return warn(self, "Rinomina", "Seleziona al massimo 2000 file alla volta.")
        dlg = D.RenameDialog(self, ids)
        if dlg.exec():
            n = tools.rename_apply(self.db, dlg.plan)
            info(self, "Rinomina", f"Rinominati {n} file.")
            self.reload()

    # ================================================================== cartelle, PC, importazione
    def add_folder_dialog(self):
        m = QMenu(self)
        a1 = m.addAction("📁 Cartella del PC…")
        a2 = m.addAction("🌐 Cartella sul NAS…")
        a3 = m.addAction("🔍 Cerca automaticamente in tutto il PC")
        ch = m.exec(self.cursor().pos())
        if ch == a1:
            d = D.pick_dir(self, "Scegli una cartella di foto")
            if d:
                self.add_folders([d])
        elif ch == a2:
            p, ok = QInputDialog.getText(self, "Cartella sul NAS",
                                         "Percorso di rete (es. \\\\192.168.1.198\\FRITZ.NAS\\Foto)\no lettera di unità (es. Z:\\Foto):")
            if ok and p.strip():
                self.add_folders([p.strip()])
        elif ch == a3:
            self.search_whole_pc()

    def add_folders(self, paths, run=True):
        existing = [r[0] for r in self.db.q("SELECT path FROM folders WHERE enabled=1")]
        for p in paths:
            p = os.path.normpath(p)
            if any(os.path.normcase(p).startswith(os.path.normcase(e.rstrip("\\/")) + os.sep) or os.path.normcase(p) == os.path.normcase(e)
                   for e in existing):
                continue
            self.db.ex("INSERT INTO folders(path, enabled) VALUES(?,1) ON CONFLICT(path) DO UPDATE SET enabled=1", (p,))
            # le sottocartelle già presenti vengono assorbite
            for e in existing:
                if os.path.normcase(e).startswith(os.path.normcase(p) + os.sep):
                    fid_new = self.db.val("SELECT id FROM folders WHERE path=?", (p,))
                    fid_old = self.db.val("SELECT id FROM folders WHERE path=?", (e,))
                    self.db.ex("UPDATE photos SET folder_id=? WHERE folder_id=?", (fid_new, fid_old))
                    self.db.ex("DELETE FROM folders WHERE id=?", (fid_old,))
            existing.append(p)
        self.refresh_sidebar()
        if run:
            self.run_pipeline()

    def add_files_to_catalog(self, paths):
        for p in paths:
            d = str(Path(p).parent)
            if not self.db.val("SELECT 1 FROM folders WHERE enabled=1 AND (? = path OR ? LIKE path || '%')", (d, d)):
                self.add_folders([d], run=False)
        self.run_pipeline()

    def search_whole_pc(self, auto=False):
        net = self.db.getb("pc_network", False)

        def job(w):
            return pcsearch.scan_pc(include_network=net, progress=lambda t, n: w.progress.emit(t, 0, 0),
                                    cancelled=w.is_cancelled)

        def done(found):
            self.db.set("pc_last_search", datetime.now().isoformat(timespec="seconds"))
            cat = [r[0] for r in self.db.q("SELECT path FROM folders WHERE enabled=1")]
            ignored = set(filter(None, self.db.get("pc_ignored", "").split("|")))
            found = [f for f in pcsearch.collapse_to_parents(found, cat) if f[0] not in ignored]
            if not found:
                if not auto:
                    info(self, "Ricerca nel PC", "Non ho trovato nuove cartelle di foto: è già tutto nel catalogo.")
                return
            dlg = D.PCResultsDialog(self, found)
            if dlg.exec():
                sel = dlg.selected()
                not_sel = [f[0] for f in found if f[0] not in sel]
                self.db.set("pc_ignored", "|".join(list(ignored) + not_sel))
                if sel:
                    self.add_folders(sel)
        self.run_task(job, "Cerco le foto in tutto il PC…", done)

    def import_dialog(self):
        dlg = D.ImportDialog(self)
        if not dlg.exec() or not dlg.src.text():
            return
        self.db.set("import_dest", dlg.dst.text())
        src, dst, st, mv = dlg.src.text(), dlg.dst.text(), dlg.struct.currentText(), dlg.move.isChecked()
        self.run_task(lambda w: tools.import_from(DB(), src, dst, st, mv, progress=w.progress.emit, cancelled=w.is_cancelled),
                      "Importo le foto…",
                      lambda res: (info(self, "Importazione", f"Importate {res[0]} foto.\nSaltate {res[1]} perché già presenti."),
                                   self.refresh_sidebar(), self.run_pipeline()))

    # ================================================================== lavori in background
    def run_task(self, fn, label, on_done=None, quiet=False):
        if self.task and self.task.isRunning():
            self.queue.append((fn, label, on_done, quiet))
            self.statusBar().showMessage("Operazione messa in coda…", 3000)
            return
        w = Worker(fn)
        self.task = w
        self.lbl_status.setText(label)
        self.pbar.setVisible(True)
        self.pbar.setRange(0, 0)
        self.btn_stop.setVisible(True)
        w.progress.connect(self._progress)
        w.log.connect(self._log)

        def ok(res):
            self._task_end()
            if on_done:
                on_done(res)
            self._next_task()

        def fail(msg):
            self._task_end()
            warn(self, "Errore", msg[:1500])
            self._next_task()
        w.finished_ok.connect(ok)
        w.failed.connect(fail)
        w.start()

    def _next_task(self):
        if self.queue:
            self.run_task(*self.queue.pop(0))

    def _progress(self, text, i, n):
        self.lbl_status.setText(text)
        if n:
            self.pbar.setRange(0, n)
            self.pbar.setValue(i)
        else:
            self.pbar.setRange(0, 0)

    def _log(self, msg):
        if msg == "__refresh__":
            if not self.grid.selected_ids() and self.stack.currentIndex() == 0:
                self.refresh_sidebar()
                self.reload()
        else:
            print(msg)

    def _task_end(self):
        self.pbar.setVisible(False)
        self.btn_stop.setVisible(False)
        self.lbl_status.setText("Pronto")

    def stop_task(self):
        if self.task:
            self.task.cancel()
            self.lbl_status.setText("Mi fermo appena possibile…")

    def run_pipeline(self, discover=True):
        def job(w):
            db = DB()
            onnx_util.set_gpu(db.getb("use_gpu", True))
            p = Pipeline(db, progress=w.progress.emit, cancelled=w.is_cancelled, log=w.log.emit)
            if discover:
                p.discover()
                w.log.emit("__refresh__")
            total = [0]
            orig = p.progress

            def prog(t, i, n):
                orig(t, i, n)
                if n and i and i % 150 == 0:
                    w.log.emit("__refresh__")
            p.progress = prog
            n = p.analyze()
            p.postprocess()
            return n

        def done(n):
            self._clip_cache = None
            self.refresh_sidebar()
            if self.view[0] == "people":
                self.people.refresh()
            else:
                self.reload()
            if n:
                self.statusBar().showMessage(f"Catalogo aggiornato: {n} foto analizzate", 8000)
        # evito di accodare più aggiornamenti uguali
        if any(q[1].startswith("Aggiorno il catalogo") for q in self.queue):
            return
        self.run_task(job, "Aggiorno il catalogo…", done)

    def run_postprocess(self):
        self.run_task(lambda w: Pipeline(DB(), progress=w.progress.emit, cancelled=w.is_cancelled).postprocess(),
                      "Ricalcolo migliori, doppioni ed eventi…", lambda _: (self.refresh_sidebar(), self.reload()))

    def run_postprocess_quiet(self):
        """Dopo un'eliminazione ricalcolo doppioni e migliori (veloce)."""
        def job(w):
            p = Pipeline(DB(), progress=w.progress.emit, cancelled=w.is_cancelled)
            p.find_duplicates()
            p.mark_best()
        self.run_task(job, "Aggiorno doppioni e migliori…", lambda _: (self.refresh_sidebar(), self.reload()))

    def run_reclassify(self):
        self.run_task(lambda w: Pipeline(DB(), progress=w.progress.emit, cancelled=w.is_cancelled).reclassify_genres(),
                      "Ricalcolo i generi di tutte le foto…", lambda _: (self.refresh_sidebar(), self.reload()))

    def download_models(self):
        from ..core import models

        def job(w):
            def prog(label, done, total):
                if total:
                    w.progress.emit(f"Scarico {label}: {done // 1_000_000} di {total // 1_000_000} MB", done // 1000, total // 1000)
                else:
                    w.progress.emit(f"Scarico {label}: {done // 1_000_000} MB", 0, 0)
            errs = []
            from ..core.faces import faces_available
            from ..core.clip_ai import clip_available
            if not faces_available():
                try:
                    models.download_faces(prog)
                except Exception as e:
                    errs.append(str(e))
            if not clip_available():
                try:
                    models.download_clip(prog)
                except Exception as e:
                    errs.append(str(e))
            return errs

        def done(errs):
            if errs:
                warn(self, "Modelli", "Alcuni modelli non sono stati scaricati:\n\n" + "\n".join(errs) +
                     "\n\nControlla la connessione a internet e riprova da Impostazioni.")
            else:
                self.statusBar().showMessage("Modelli installati: ora analizzo le foto", 8000)
            self.clip_engine = None
            self.run_pipeline(discover=False)
        self.run_task(job, "Scarico i modelli di intelligenza artificiale…", done)

    def setup_auto_scan(self):
        if not hasattr(self, "auto_timer"):
            self.auto_timer = QTimer(self)
            self.auto_timer.timeout.connect(self._auto_scan)
        m = int(self.db.getf("auto_scan_min", 15))
        self.auto_timer.stop()
        if m > 0:
            self.auto_timer.start(m * 60 * 1000)

    def _auto_scan(self):
        if not (self.task and self.task.isRunning()):
            self.run_pipeline()

    # ================================================================== avvio
    def startup(self):
        db = self.db
        from ..core.faces import faces_available
        from ..core.clip_ai import clip_available
        first = not db.val("SELECT COUNT(*) FROM folders WHERE enabled=1")
        if first:
            self.welcome()
            return
        # backup automatico
        bd = db.get("backup_dir", "")
        if bd and db.getb("backup_auto", True):
            last = db.get("last_backup", "")
            try:
                old = (datetime.now() - datetime.fromisoformat(last)).days >= 1 if last else True
            except Exception:
                old = True
            if old and os.path.isdir(bd):
                try:
                    tools.backup_catalog(db, bd)
                except Exception:
                    pass
        if not (faces_available() and clip_available()) and not db.getb("models_declined", False):
            if ask(self, "Intelligenza artificiale", "Per riconoscere persone e generi e scegliere le foto migliori servono i modelli "
                                                     "di intelligenza artificiale (circa 450 MB, si scaricano una volta sola).\n\nScaricarli adesso?"):
                self.download_models()
            else:
                db.set("models_declined", 1)
        self.run_pipeline()
        # ricerca settimanale di nuove cartelle nel PC
        if db.getb("pc_auto", True):
            last = db.get("pc_last_search", "")
            try:
                due = (datetime.now() - datetime.fromisoformat(last)).days >= 7 if last else True
            except Exception:
                due = True
            if due:
                self.search_whole_pc(auto=True)

    def welcome(self):
        dlg = QDialog(self)
        dlg.setWindowTitle("Benvenuto in SirJoe Foto")
        dlg.resize(620, 420)
        v = VBox(dlg)
        t = QLabel("Benvenuto in SirJoe Foto!")
        t.setObjectName("title")
        v.addWidget(t)
        v.addWidget(QLabel("Come prima cosa dimmi dove sono le tue foto. Le foto non vengono spostate né modificate: "
                           "l'app crea solo un catalogo."))
        choice = {"v": None}

        def big(text, key):
            b = QPushButton(text)
            b.setMinimumHeight(54)
            b.clicked.connect(lambda: (choice.__setitem__("v", key), dlg.accept()))
            v.addWidget(b)
        big("🔍  Cerca le foto automaticamente su tutto il PC (consigliato)", "pc")
        big("📁  Scelgo io una cartella del PC", "folder")
        big("🌐  Aggiungo una cartella del NAS", "nas")
        cb = QCheckBox("Scarica anche i modelli di intelligenza artificiale (circa 450 MB, consigliato)")
        cb.setChecked(True)
        v.addWidget(cb)
        v.addStretch()
        dlg.exec()
        if cb.isChecked():
            self.download_models()
        else:
            self.db.set("models_declined", 1)
        if choice["v"] == "pc":
            self.search_whole_pc()
        elif choice["v"] == "folder":
            d = D.pick_dir(self, "Scegli la cartella delle foto")
            if d:
                self.add_folders([d])
        elif choice["v"] == "nas":
            p, ok = QInputDialog.getText(self, "Cartella sul NAS", "Percorso (es. \\\\192.168.1.198\\FRITZ.NAS\\Foto):")
            if ok and p.strip():
                self.add_folders([p.strip()])

    def help(self):
        info(self, "Guida rapida", (
            "• Barra a sinistra: tutte le foto, migliori, persone, luoghi, generi, eventi, linea del tempo, album e cartelle.\n"
            "• Doppio clic su una foto per aprirla; frecce per scorrere. Clic su un volto per dargli un nome.\n"
            "• Selezione multipla: Ctrl+clic o Maiusc+clic. Tasto destro per aggiungere ad album, esportare, stampare…\n"
            "• Ricerca a parole: scrivi cosa c'è nella foto, ad esempio «cane sulla spiaggia» o «torta di compleanno».\n"
            "• Persone: dai il nome a un volto una volta e l'app lo riconoscerà nelle altre foto.\n"
            "• Doppioni e da scartare: controlla le proposte e spostale nel Cestino.\n"
            "• Album automatico: scegli persona, luogo, genere o anni e l'app prende le foto più belle.\n"
            "• Le foto originali non vengono mai modificate: i ritocchi sono salvati come copia.\n\n"
            f"{APP_NAME} {APP_VERSION}"))

    def closeEvent(self, e):
        if self.task and self.task.isRunning():
            self.task.cancel()
            self.task.wait(5000)
        super().closeEvent(e)
