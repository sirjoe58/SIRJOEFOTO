"""Visualizzazione delle foto: icone di varie grandezze, striscia orizzontale, elenco dettagliato."""
from pathlib import Path

from PySide6.QtCore import (Qt, QAbstractTableModel, QModelIndex, QSize, QRect, Signal, QItemSelectionModel,
                            QItemSelection, QPoint)
from PySide6.QtGui import QPainter, QColor, QPen
from PySide6.QtWidgets import (QListView, QStyledItemDelegate, QStyle, QAbstractItemView, QTableView,
                               QStackedWidget, QHeaderView)

from .common import THUMBS, stars

COLS = ["", "Nome", "Data", "Luogo", "Persone", "Generi", "Qualità", "Tipo", "Dimensioni", "Peso", "Cartella", "Note"]
COL_WIDTHS = [64, 220, 130, 170, 180, 200, 110, 90, 110, 80, 320, 300]


class PhotoModel(QAbstractTableModel):
    def __init__(self, db):
        super().__init__()
        self.db = db
        self.ids = []
        self.meta = {}
        self.reasons = {}

    def set_ids(self, ids, reasons=None):
        self.beginResetModel()
        self.ids = list(ids)
        self.reasons = reasons or {}
        self.meta = {}
        self._load_meta()
        self.endResetModel()

    def _load_meta(self):
        if not self.ids:
            return
        for s in range(0, len(self.ids), 900):
            chunk = self.ids[s:s + 900]
            q = ",".join("?" * len(chunk))
            for r in self.db.q(
                    "SELECT p.id, p.taken, p.quality, p.best, p.is_video, p.filename, p.face_count, p.duration, "
                    "p.dup_group, p.dup_best, p.width, p.height, p.size, p.path, pl.city, pl.name AS place, "
                    "(SELECT group_concat(name, ', ') FROM (SELECT DISTINCT pe.name FROM faces f JOIN persons pe "
                    " ON pe.id=f.person_id WHERE f.photo_id=p.id AND f.ignored=0)) AS persons, "
                    "(SELECT group_concat(g.name, ', ') FROM photo_genres pg JOIN genres g ON g.id=pg.genre_id "
                    " WHERE pg.photo_id=p.id) AS genres "
                    f"FROM photos p LEFT JOIN places pl ON pl.id=p.place_id WHERE p.id IN ({q})", chunk):
                self.meta[r["id"]] = r

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.ids)

    def columnCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(COLS)

    def headerData(self, section, orientation, role=Qt.DisplayRole):
        if orientation == Qt.Horizontal and role == Qt.DisplayRole:
            return COLS[section]
        return None

    def index(self, row, column=0, parent=QModelIndex()):
        return super().index(row, column, parent)

    def _text(self, m, pid, col):
        if col == 1:
            return m["filename"]
        if col == 2:
            t = m["taken"] or ""
            return f"{t[8:10]}/{t[5:7]}/{t[:4]} {t[11:16]}" if t else ""
        if col == 3:
            return m["place"] or ""
        if col == 4:
            return m["persons"] or ""
        if col == 5:
            return m["genres"] or ""
        if col == 6:
            return f"{stars(m['quality'])} {m['quality']:.0f}" if m["quality"] is not None else ""
        if col == 7:
            if m["is_video"]:
                from ..core.video import fmt_duration
                return f"Video {fmt_duration(m['duration'])}"
            return "Foto"
        if col == 8:
            return f"{m['width']}×{m['height']}" if m["width"] else ""
        if col == 9:
            return f"{(m['size'] or 0) / 1e6:.1f} MB" if m["size"] else ""
        if col == 10:
            return str(Path(m["path"]).parent) if m["path"] else ""
        if col == 11:
            return self.reasons.get(pid, "")
        return ""

    def _sort_key(self, m, pid, col):
        if col == 2:
            return m["taken"] or ""
        if col == 6:
            return m["quality"] or 0
        if col == 8:
            return (m["width"] or 0) * (m["height"] or 0)
        if col == 9:
            return m["size"] or 0
        if col == 7:
            return (m["is_video"], m["duration"] or 0)
        return (self._text(m, pid, col) or "").lower()

    def sort(self, column, order=Qt.AscendingOrder):
        if column <= 0:
            return
        self.layoutAboutToBeChanged.emit()
        self.ids.sort(key=lambda pid: self._sort_key(self.meta[pid], pid, column) if pid in self.meta else "",
                      reverse=order == Qt.DescendingOrder)
        self.layoutChanged.emit()

    def data(self, index, role=Qt.DisplayRole):
        if not index.isValid():
            return None
        pid = self.ids[index.row()]
        m = self.meta.get(pid)
        col = index.column()
        if role == Qt.UserRole:
            return pid
        if role == Qt.UserRole + 1:
            return m
        if role == Qt.DecorationRole and col == 0:
            return THUMBS.get(pid)
        if role == Qt.DisplayRole and m and col > 0:
            return self._text(m, pid, col)
        if role == Qt.ForegroundRole and col == 11 and pid in self.reasons:
            return QColor("#16a34a") if self.reasons[pid].startswith("DA TENERE") else QColor("#c0392b")
        if role == Qt.ToolTipRole and m:
            t = f"<b>{m['filename']}</b><br>{(m['taken'] or '')[:16]}"
            if m["is_video"] and m["duration"]:
                from ..core.video import fmt_duration
                t += f"<br>🎬 Video di {fmt_duration(m['duration'])}"
            if m["city"]:
                t += f"<br>📍 {m['city']}"
            if m["quality"] is not None:
                t += f"<br>Qualità: {stars(m['quality'])} ({m['quality']:.0f})"
            if pid in self.reasons:
                t += f"<br><span style='color:#c0392b'>{self.reasons[pid]}</span>"
            return t
        return None

    def refresh_thumb(self, pid):
        THUMBS.drop(pid)
        if pid in self.ids:
            i = self.index(self.ids.index(pid), 0)
            self.dataChanged.emit(i, i)


def draw_check(p, cb, sel):
    p.setPen(QPen(QColor("white"), 2))
    p.setBrush(QColor("#1f6feb") if sel else QColor(0, 0, 0, 90))
    p.drawEllipse(cb)
    if sel:
        k = cb.width() / 24
        p.setPen(QPen(QColor("white"), 2.5 * k))
        p.drawLine(int(cb.left() + 6 * k), cb.center().y(), int(cb.left() + 10 * k), int(cb.bottom() - 6 * k))
        p.drawLine(int(cb.left() + 10 * k), int(cb.bottom() - 6 * k), int(cb.right() - 5 * k), int(cb.top() + 7 * k))


class ThumbDelegate(QStyledItemDelegate):
    def __init__(self, view):
        super().__init__(view)
        self.view = view

    def sizeHint(self, option, index):
        s = self.view.thumb_size
        return QSize(s + 12, s + (34 if self.view.show_caption() else 12))

    def paint(self, p: QPainter, opt, index):
        p.save()
        p.setRenderHint(QPainter.Antialiasing)
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        r = opt.rect.adjusted(3, 3, -3, -3)
        dark = self.view.palette().base().color().lightness() < 100
        sel = bool(opt.state & QStyle.State_Selected)
        if sel:
            p.setBrush(QColor("#2f6feb" if not dark else "#3b6fd1"))
            p.setPen(Qt.NoPen)
            p.drawRoundedRect(r, 8, 8)
        elif opt.state & QStyle.State_MouseOver:
            p.setBrush(QColor(0, 0, 0, 18) if not dark else QColor(255, 255, 255, 20))
            p.setPen(Qt.NoPen)
            p.drawRoundedRect(r, 8, 8)
        s = self.view.thumb_size
        img_rect = QRect(r.x() + 3, r.y() + 3, r.width() - 6, s - 2)
        pm = index.data(Qt.DecorationRole)
        if pm is not None:
            sc = pm.scaled(img_rect.size(), Qt.KeepAspectRatio, Qt.SmoothTransformation)
            x = img_rect.x() + (img_rect.width() - sc.width()) // 2
            y = img_rect.y() + (img_rect.height() - sc.height()) // 2
            p.drawPixmap(x, y, sc)
            img_rect = QRect(x, y, sc.width(), sc.height())
        else:
            p.setBrush(QColor("#d9dce1") if not dark else QColor("#333"))
            p.setPen(Qt.NoPen)
            p.drawRoundedRect(img_rect, 6, 6)
        m = index.data(Qt.UserRole + 1)
        draw_check(p, self.view.check_rect(opt.rect), sel)
        small = s < 120
        if m and self.view.show_dup_badges and m["dup_group"]:
            keep = bool(m["dup_best"])
            txt = ("TIENI" if small else "DA TENERE") if keep else ("DOPPIO" if small else "DOPPIONE")
            f = p.font()
            f.setPointSize(7 if small else 8)
            f.setBold(True)
            p.setFont(f)
            w = p.fontMetrics().horizontalAdvance(txt) + 10
            h = 15 if small else 18
            br = QRect(img_rect.left() + (img_rect.width() - w) // 2, img_rect.bottom() - h - 3, w, h)
            p.setPen(Qt.NoPen)
            p.setBrush(QColor("#16a34a") if keep else QColor("#dc2626"))
            p.drawRoundedRect(br, h // 2, h // 2)
            p.setPen(QColor("white"))
            p.drawText(br, Qt.AlignCenter, txt)
        if m:
            if m["best"] and not small:
                p.setPen(Qt.NoPen)
                p.setBrush(QColor(0, 0, 0, 130))
                p.drawEllipse(img_rect.right() - 26, img_rect.top() + 4, 22, 22)
                p.setPen(QColor("#ffd54a"))
                f = p.font()
                f.setPointSize(11)
                p.setFont(f)
                p.drawText(QRect(img_rect.right() - 26, img_rect.top() + 4, 22, 22), Qt.AlignCenter, "★")
            if self.view.show_caption():
                txt = (m["taken"] or "")[:10]
                if txt:
                    txt = f"{txt[8:10]}/{txt[5:7]}/{txt[:4]}"
                if m["city"]:
                    txt += f" · {m['city']}"
                f = p.font()
                f.setPointSize(9)
                f.setBold(False)
                p.setFont(f)
                p.setPen(QColor("white") if sel else (QColor("#c8c8c8") if dark else QColor("#4b5563")))
                tr = QRect(r.x() + 4, r.y() + s + 4, r.width() - 8, 22)
                p.drawText(tr, Qt.AlignCenter, p.fontMetrics().elidedText(txt, Qt.ElideRight, tr.width()))
        p.restore()


class SmallThumbDelegate(QStyledItemDelegate):
    """Prima colonna dell'elenco: casella di selezione e piccola anteprima."""

    def paint(self, p, opt, index):
        p.save()
        p.setRenderHint(QPainter.Antialiasing)
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        sel = bool(opt.state & QStyle.State_Selected)
        if sel:
            p.fillRect(opt.rect, opt.palette.highlight())
        cb = QRect(opt.rect.left() + 4, opt.rect.center().y() - 9, 18, 18)
        draw_check(p, cb, sel)
        pm = index.data(Qt.DecorationRole)
        if pm is not None:
            box = QRect(cb.right() + 4, opt.rect.top() + 2, opt.rect.width() - 30, opt.rect.height() - 4)
            sc = pm.scaled(box.size(), Qt.KeepAspectRatio, Qt.SmoothTransformation)
            p.drawPixmap(box.x() + (box.width() - sc.width()) // 2, box.y() + (box.height() - sc.height()) // 2, sc)
        p.restore()


class _Keys:
    """Tasti comuni: Canc per eliminare, Invio per aprire."""

    def _keys(self, e, base):
        if e.key() == Qt.Key_Delete:
            self.browser.deletePressed.emit()
            return
        if e.key() in (Qt.Key_Return, Qt.Key_Enter):
            i = self.currentIndex()
            if i.isValid():
                self.browser.openPhoto.emit(i.data(Qt.UserRole))
                return
        base.keyPressEvent(self, e)


class PhotoGrid(_Keys, QListView):
    def __init__(self, browser, model):
        super().__init__()
        self.browser = browser
        self.setObjectName("grid")
        self.thumb_size = 180
        self.show_dup_badges = False
        self.model_ = model
        self.setModel(model)
        self.setModelColumn(0)
        self.setItemDelegate(ThumbDelegate(self))
        self.setViewMode(QListView.IconMode)
        self.setResizeMode(QListView.Adjust)
        self.setMovement(QListView.Static)
        self.setUniformItemSizes(True)
        self.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.setMouseTracking(True)
        self.setSpacing(2)
        self.setLayoutMode(QListView.Batched)
        self.setBatchSize(200)
        self.setVerticalScrollMode(QAbstractItemView.ScrollPerPixel)
        self.setHorizontalScrollMode(QAbstractItemView.ScrollPerPixel)
        self.verticalScrollBar().setSingleStep(30)
        self.horizontalScrollBar().setSingleStep(30)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        self.doubleClicked.connect(lambda i: browser.openPhoto.emit(i.data(Qt.UserRole)))

    def show_caption(self):
        return self.thumb_size >= 120

    def check_rect(self, item_rect):
        k = 24 if self.thumb_size >= 120 else 18
        off = 9 if self.thumb_size >= 120 else 6
        return QRect(item_rect.left() + off, item_rect.top() + off, k, k)

    def set_strip(self, on):
        """Striscia: una sola fila con scorrimento orizzontale."""
        self.setWrapping(not on)
        self.setFlow(QListView.LeftToRight)
        self.doItemsLayout()

    def mousePressEvent(self, e):
        idx = self.indexAt(e.position().toPoint())
        if idx.isValid() and e.button() == Qt.LeftButton:
            if self.check_rect(self.visualRect(idx)).adjusted(-4, -4, 4, 4).contains(e.position().toPoint()):
                self.selectionModel().select(idx, QItemSelectionModel.Toggle | QItemSelectionModel.Rows)
                self.selectionModel().setCurrentIndex(idx, QItemSelectionModel.NoUpdate)
                return
        super().mousePressEvent(e)

    def wheelEvent(self, e):
        # nella striscia la rotellina scorre in orizzontale
        if not self.isWrapping() and e.angleDelta().y():
            sb = self.horizontalScrollBar()
            sb.setValue(sb.value() - e.angleDelta().y())
            return
        super().wheelEvent(e)

    def set_thumb_size(self, s):
        self.thumb_size = s
        self.model_.layoutChanged.emit()
        self.doItemsLayout()

    def keyPressEvent(self, e):
        self._keys(e, QListView)


class PhotoTable(_Keys, QTableView):
    def __init__(self, browser, model):
        super().__init__()
        self.browser = browser
        self.setModel(model)
        self.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.setItemDelegateForColumn(0, SmallThumbDelegate(self))
        self.verticalHeader().hide()
        self.verticalHeader().setDefaultSectionSize(46)
        self.setShowGrid(False)
        self.setAlternatingRowColors(True)
        self.setWordWrap(False)
        self.setHorizontalScrollMode(QAbstractItemView.ScrollPerPixel)
        self.setVerticalScrollMode(QAbstractItemView.ScrollPerPixel)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        h = self.horizontalHeader()
        h.setSectionResizeMode(QHeaderView.Interactive)
        h.setStretchLastSection(False)
        h.setSectionsClickable(True)
        h.setSortIndicatorShown(True)
        h.setSortIndicator(-1, Qt.AscendingOrder)
        h.sectionClicked.connect(self._sort)
        for i, w in enumerate(COL_WIDTHS):
            self.setColumnWidth(i, w)
        self.setColumnWidth(0, 72)
        self._order = {}
        self.doubleClicked.connect(lambda i: browser.openPhoto.emit(i.data(Qt.UserRole)))

    def _sort(self, col):
        if col == 0:
            return
        o = Qt.DescendingOrder if self._order.get(col) == Qt.AscendingOrder else Qt.AscendingOrder
        self._order = {col: o}
        self.horizontalHeader().setSortIndicator(col, o)
        sel = self.browser.selected_ids()
        self.model().sort(col, o)
        self.browser.select_ids(sel)

    def mousePressEvent(self, e):
        idx = self.indexAt(e.position().toPoint())
        if idx.isValid() and idx.column() == 0 and e.button() == Qt.LeftButton:
            r = self.visualRect(idx)
            if e.position().x() - r.left() < 28:
                self.selectionModel().select(idx, QItemSelectionModel.Toggle | QItemSelectionModel.Rows)
                return
        super().mousePressEvent(e)

    def keyPressEvent(self, e):
        self._keys(e, QTableView)


VIEW_MODES = [
    ("Icone molto grandi", "icons", 300),
    ("Icone grandi", "icons", 220),
    ("Icone medie", "icons", 170),
    ("Icone piccole", "icons", 120),
    ("Icone mini", "icons", 80),
    ("Striscia (scorre in orizzontale)", "strip", 200),
    ("Elenco dettagliato", "list", 0),
]


class PhotoBrowser(QStackedWidget):
    """Contenitore con le varie visualizzazioni, che condividono foto e selezione."""
    openPhoto = Signal(int)
    deletePressed = Signal()
    contextMenu = Signal(QPoint, object)  # posizione sullo schermo, id della foto sotto il mouse

    def __init__(self, db):
        super().__init__()
        self.model_ = PhotoModel(db)
        self.grid = PhotoGrid(self, self.model_)
        self.table = PhotoTable(self, self.model_)
        self.table.setSelectionModel(self.grid.selectionModel())
        self.addWidget(self.grid)
        self.addWidget(self.table)
        for v in (self.grid, self.table):
            v.setContextMenuPolicy(Qt.CustomContextMenu)
            v.customContextMenuRequested.connect(lambda pos, v=v: self._ctx(v, pos))
        self.mode = "icons"

    def _ctx(self, view, pos):
        i = view.indexAt(pos)
        self.contextMenu.emit(view.viewport().mapToGlobal(pos), i.data(Qt.UserRole) if i.isValid() else None)

    # --- modalità
    def set_mode(self, mode, size=None):
        self.mode = mode
        if mode == "list":
            self.setCurrentWidget(self.table)
        else:
            self.grid.set_strip(mode == "strip")
            if size:
                self.grid.set_thumb_size(size)
            self.setCurrentWidget(self.grid)

    def set_thumb_size(self, s):
        self.grid.set_thumb_size(s)

    @property
    def show_dup_badges(self):
        return self.grid.show_dup_badges

    @show_dup_badges.setter
    def show_dup_badges(self, v):
        self.grid.show_dup_badges = v
        self.grid.viewport().update()

    # --- selezione e dati
    def selectionModel(self):
        return self.grid.selectionModel()

    def selected_rows(self):
        return sorted({i.row() for i in self.selectionModel().selectedIndexes()})

    def selected_ids(self):
        return [self.model_.ids[r] for r in self.selected_rows()]

    def all_ids(self):
        return list(self.model_.ids)

    def selectAll(self):
        self.select_rows(range(len(self.model_.ids)))

    def clearSelection(self):
        self.selectionModel().clearSelection()

    def select_rows(self, rows):
        sel = QItemSelection()
        last = self.model_.columnCount() - 1
        for r in rows:
            sel.select(self.model_.index(r, 0), self.model_.index(r, last))
        self.selectionModel().select(sel, QItemSelectionModel.ClearAndSelect)

    def select_ids(self, ids):
        want = set(ids)
        self.select_rows([r for r, pid in enumerate(self.model_.ids) if pid in want])

    def current_view(self):
        return self.currentWidget()
