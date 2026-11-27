"""Griglia delle miniature."""
from PySide6.QtCore import Qt, QAbstractListModel, QModelIndex, QSize, QRect, Signal
from PySide6.QtGui import QPainter, QColor, QPen, QFont, QBrush
from PySide6.QtWidgets import QListView, QStyledItemDelegate, QStyle, QAbstractItemView

from .common import THUMBS, stars


class PhotoModel(QAbstractListModel):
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
            for r in self.db.q(f"SELECT p.id, p.taken, p.quality, p.best, p.is_video, p.filename, p.face_count, p.duration, "
                               f"pl.city FROM photos p LEFT JOIN places pl ON pl.id=p.place_id WHERE p.id IN ({q})", chunk):
                self.meta[r["id"]] = r

    def rowCount(self, parent=QModelIndex()):
        return len(self.ids)

    def data(self, index, role=Qt.DisplayRole):
        if not index.isValid():
            return None
        pid = self.ids[index.row()]
        m = self.meta.get(pid)
        if role == Qt.UserRole:
            return pid
        if role == Qt.UserRole + 1:
            return m
        if role == Qt.DecorationRole:
            return THUMBS.get(pid)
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
            i = self.index(self.ids.index(pid))
            self.dataChanged.emit(i, i)


class ThumbDelegate(QStyledItemDelegate):
    def __init__(self, view):
        super().__init__(view)
        self.view = view

    def sizeHint(self, option, index):
        s = self.view.thumb_size
        return QSize(s + 12, s + 34)

    def paint(self, p: QPainter, opt, index):
        p.save()
        p.setRenderHint(QPainter.Antialiasing)
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        r = opt.rect.adjusted(4, 4, -4, -4)
        dark = self.view.palette().base().color().lightness() < 100
        if opt.state & QStyle.State_Selected:
            p.setBrush(QColor("#2f6feb" if not dark else "#3b6fd1"))
            p.setPen(Qt.NoPen)
            p.drawRoundedRect(r, 8, 8)
        elif opt.state & QStyle.State_MouseOver:
            p.setBrush(QColor(0, 0, 0, 18) if not dark else QColor(255, 255, 255, 20))
            p.setPen(Qt.NoPen)
            p.drawRoundedRect(r, 8, 8)
        s = self.view.thumb_size
        img_rect = QRect(r.x() + 4, r.y() + 4, r.width() - 8, s - 4)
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
            p.setPen(QColor("#888"))
            p.drawText(img_rect, Qt.AlignCenter, "…")
        m = index.data(Qt.UserRole + 1)
        if m:
            if m["best"]:
                p.setPen(Qt.NoPen)
                p.setBrush(QColor(0, 0, 0, 130))
                p.drawEllipse(img_rect.right() - 26, img_rect.top() + 4, 22, 22)
                p.setPen(QColor("#ffd54a"))
                f = p.font()
                f.setPointSize(11)
                p.setFont(f)
                p.drawText(QRect(img_rect.right() - 26, img_rect.top() + 4, 22, 22), Qt.AlignCenter, "★")
            txt = (m["taken"] or "")[:10]
            if txt:
                txt = f"{txt[8:10]}/{txt[5:7]}/{txt[:4]}"
            if m["city"]:
                txt += f" · {m['city']}"
            f = p.font()
            f.setPointSize(9)
            p.setFont(f)
            sel = opt.state & QStyle.State_Selected
            p.setPen(QColor("white") if sel else (QColor("#c8c8c8") if dark else QColor("#4b5563")))
            tr = QRect(r.x() + 4, r.y() + s + 4, r.width() - 8, 22)
            p.drawText(tr, Qt.AlignCenter, p.fontMetrics().elidedText(txt, Qt.ElideRight, tr.width()))
        p.restore()


class PhotoGrid(QListView):
    openPhoto = Signal(int)

    def __init__(self, db):
        super().__init__()
        self.setObjectName("grid")
        self.thumb_size = 180
        self.model_ = PhotoModel(db)
        self.setModel(self.model_)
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
        self.verticalScrollBar().setSingleStep(30)
        self.doubleClicked.connect(lambda i: self.openPhoto.emit(i.data(Qt.UserRole)))

    def set_thumb_size(self, s):
        self.thumb_size = s
        self.model_.layoutChanged.emit()
        self.doItemsLayout()

    def selected_ids(self):
        rows = sorted(i.row() for i in self.selectionModel().selectedIndexes())
        return [self.model_.ids[r] for r in rows]

    def all_ids(self):
        return list(self.model_.ids)

    def keyPressEvent(self, e):
        if e.key() in (Qt.Key_Return, Qt.Key_Enter):
            i = self.currentIndex()
            if i.isValid():
                self.openPhoto.emit(i.data(Qt.UserRole))
                return
        super().keyPressEvent(e)
