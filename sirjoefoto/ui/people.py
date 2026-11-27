"""Pagina Persone: volti riconosciuti e gruppi da riconoscere."""
from PySide6.QtCore import Qt, Signal, QSize
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import (QWidget, QVBoxLayout, QLabel, QListWidget, QListWidgetItem, QMenu,
                               QInputDialog, QHBoxLayout, QPushButton, QAbstractItemView)

from .common import face_thumb, ask


class PeoplePage(QWidget):
    showPerson = Signal(int)
    showCluster = Signal(int)
    changed = Signal()

    def __init__(self, main):
        super().__init__()
        self.main = main
        self.db = main.db
        lay = QVBoxLayout(self)
        lay.setContentsMargins(14, 10, 14, 10)
        t = QLabel("Persone")
        t.setObjectName("title")
        lay.addWidget(t)
        h = QLabel("Doppio clic su una persona per vedere le sue foto. Nei gruppi «Da riconoscere» dai il nome una volta sola: "
                   "l'app riconoscerà quella persona anche nelle altre foto.")
        h.setObjectName("hint")
        h.setWordWrap(True)
        lay.addWidget(h)
        lay.addWidget(QLabel("<b>Con nome</b>"))
        self.named = self._list()
        self.named.itemDoubleClicked.connect(lambda it: self.showPerson.emit(it.data(Qt.UserRole)))
        self.named.customContextMenuRequested.connect(self._menu_named)
        lay.addWidget(self.named, 1)
        row = QHBoxLayout()
        row.addWidget(QLabel("<b>Da riconoscere</b> (stessa persona trovata in più foto)"))
        row.addStretch()
        b = QPushButton("✏ Dai un nome ai selezionati")
        b.clicked.connect(self._name_selected)
        row.addWidget(b)
        lay.addLayout(row)
        self.unknown = self._list()
        self.unknown.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.unknown.itemDoubleClicked.connect(lambda it: self.showCluster.emit(it.data(Qt.UserRole)))
        self.unknown.customContextMenuRequested.connect(self._menu_unknown)
        lay.addWidget(self.unknown, 2)

    def _list(self):
        w = QListWidget()
        w.setViewMode(QListWidget.IconMode)
        w.setIconSize(QSize(110, 110))
        w.setGridSize(QSize(140, 160))
        w.setResizeMode(QListWidget.Adjust)
        w.setMovement(QListWidget.Static)
        w.setWordWrap(True)
        w.setContextMenuPolicy(Qt.CustomContextMenu)
        return w

    def refresh(self):
        self.named.clear()
        for r in self.db.q("SELECT pe.id, pe.name, pe.cover_face, COUNT(DISTINCT f.photo_id) n, "
                           "(SELECT f2.id FROM faces f2 WHERE f2.person_id=pe.id AND f2.ignored=0 ORDER BY f2.confirmed DESC, f2.score*f2.w DESC LIMIT 1) best "
                           "FROM persons pe LEFT JOIN faces f ON f.person_id=pe.id AND f.ignored=0 "
                           "LEFT JOIN photos p ON p.id=f.photo_id AND p.missing=0 "
                           "WHERE pe.hidden=0 GROUP BY pe.id ORDER BY n DESC, pe.name"):
            it = QListWidgetItem(QIcon(face_thumb(self.db, r["cover_face"] or r["best"], 110)) if (r["cover_face"] or r["best"]) else QIcon(),
                                 f"{r['name']}\n{r['n']} foto")
            it.setData(Qt.UserRole, r["id"])
            self.named.addItem(it)
        self.unknown.clear()
        for r in self.db.q("SELECT f.cluster, COUNT(DISTINCT f.photo_id) n, "
                           "(SELECT f2.id FROM faces f2 WHERE f2.cluster=f.cluster AND f2.person_id IS NULL AND f2.ignored=0 ORDER BY f2.score*f2.w DESC LIMIT 1) best "
                           "FROM faces f JOIN photos p ON p.id=f.photo_id AND p.missing=0 "
                           "WHERE f.cluster IS NOT NULL AND f.person_id IS NULL AND f.ignored=0 "
                           "GROUP BY f.cluster HAVING n>=2 ORDER BY n DESC LIMIT 300"):
            it = QListWidgetItem(QIcon(face_thumb(self.db, r["best"], 110)), f"Chi è?\n{r['n']} foto")
            it.setData(Qt.UserRole, r["cluster"])
            self.unknown.addItem(it)

    def _ask_name(self, title="Chi è?"):
        names = [r["name"] for r in self.db.q("SELECT name FROM persons ORDER BY name")]
        name, ok = QInputDialog.getItem(self, title, "Scrivi il nome (o scegli una persona già esistente):", names, -1, True)
        return name.strip() if ok and name.strip() else None

    def _name_selected(self):
        its = self.unknown.selectedItems()
        if not its:
            return
        name = self._ask_name()
        if name:
            ids = [r["id"] for c in its for r in self.db.q(
                "SELECT id FROM faces WHERE cluster=? AND person_id IS NULL AND ignored=0", (c.data(Qt.UserRole),))]
            self.main.name_faces(ids, name)
            self.refresh()

    def _menu_unknown(self, pos):
        it = self.unknown.itemAt(pos)
        if not it:
            return
        m = QMenu(self)
        a1 = m.addAction("✏ Dai un nome")
        a2 = m.addAction("🖼 Mostra le foto")
        a3 = m.addAction("🚫 Ignora questi volti (sconosciuti)")
        ch = m.exec(self.unknown.mapToGlobal(pos))
        c = it.data(Qt.UserRole)
        if ch == a1:
            self.unknown.setCurrentItem(it)
            self._name_selected()
        elif ch == a2:
            self.showCluster.emit(c)
        elif ch == a3:
            self.db.ex("UPDATE faces SET ignored=1 WHERE cluster=? AND person_id IS NULL", (c,))
            self.refresh()

    def _menu_named(self, pos):
        it = self.named.itemAt(pos)
        if not it:
            return
        pid = it.data(Qt.UserRole)
        name = self.db.val("SELECT name FROM persons WHERE id=?", (pid,))
        m = QMenu(self)
        a_show = m.addAction("🖼 Mostra le foto")
        a_ren = m.addAction("✏ Rinomina")
        a_merge = m.addAction("🔗 Unisci con un'altra persona…")
        a_hide = m.addAction("🙈 Nascondi dall'elenco")
        a_del = m.addAction("🗑 Togli il nome (i volti tornano da riconoscere)")
        ch = m.exec(self.named.mapToGlobal(pos))
        if ch == a_show:
            self.showPerson.emit(pid)
        elif ch == a_ren:
            new, ok = QInputDialog.getText(self, "Rinomina", "Nuovo nome:", text=name)
            if ok and new.strip():
                other = self.db.val("SELECT id FROM persons WHERE name=? AND id<>?", (new.strip(), pid))
                if other:
                    self._merge(pid, other)
                else:
                    self.db.ex("UPDATE persons SET name=? WHERE id=?", (new.strip(), pid))
        elif ch == a_merge:
            names = [r["name"] for r in self.db.q("SELECT name FROM persons WHERE id<>? ORDER BY name", (pid,))]
            other, ok = QInputDialog.getItem(self, "Unisci", f"«{name}» è la stessa persona di:", names, 0, False)
            if ok and other:
                self._merge(pid, self.db.val("SELECT id FROM persons WHERE name=?", (other,)))
        elif ch == a_hide:
            self.db.ex("UPDATE persons SET hidden=1 WHERE id=?", (pid,))
        elif ch == a_del:
            if ask(self, "Togli il nome", f"Togliere il nome «{name}»? Le foto restano nel catalogo."):
                self.db.ex("UPDATE faces SET person_id=NULL, confirmed=0 WHERE person_id=?", (pid,))
                self.db.ex("DELETE FROM persons WHERE id=?", (pid,))
        else:
            return
        self.changed.emit()
        self.refresh()

    def _merge(self, src, dst):
        self.db.ex("UPDATE faces SET person_id=? WHERE person_id=?", (dst, src))
        self.db.ex("DELETE FROM persons WHERE id=?", (src,))
