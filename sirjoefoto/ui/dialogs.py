"""Finestre di dialogo: impostazioni, ricerca nel PC, importa, esporta, stampa, album, rinomina…"""
import os
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import Qt, QRectF, QSizeF, QMarginsF
from PySide6.QtGui import QPainter, QImage, QPageSize, QPageLayout, QFont, QColor
from PySide6.QtWidgets import (QDialog, QVBoxLayout, QHBoxLayout, QFormLayout, QLabel, QPushButton, QLineEdit,
                               QComboBox, QSpinBox, QCheckBox, QListWidget, QListWidgetItem, QFileDialog,
                               QDialogButtonBox, QTableWidget, QTableWidgetItem, QHeaderView, QTabWidget,
                               QWidget, QDoubleSpinBox, QGroupBox, QProgressBar, QAbstractItemView, QRadioButton,
                               QTextEdit)
from PySide6.QtPrintSupport import QPrinter, QPrintPreviewDialog, QPrintDialog

from ..core import tools
from ..core.genres import translate_it
from ..core.metadata import open_image
from ..core.photobook import THEMES
from .common import ask, info, warn, open_file


def buttons(dlg, ok_text="OK"):
    bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
    bb.button(QDialogButtonBox.Ok).setText(ok_text)
    bb.button(QDialogButtonBox.Ok).setObjectName("primary")
    bb.button(QDialogButtonBox.Cancel).setText("Annulla")
    bb.accepted.connect(dlg.accept)
    bb.rejected.connect(dlg.reject)
    return bb


def pick_dir(parent, title, start=""):
    return QFileDialog.getExistingDirectory(parent, title, start)


# ====================================================================== impostazioni
class SettingsDialog(QDialog):
    def __init__(self, main):
        super().__init__(main)
        self.main = main
        self.db = main.db
        self.setWindowTitle("Impostazioni – SirJoe Foto")
        self.resize(820, 600)
        lay = QVBoxLayout(self)
        tabs = QTabWidget()
        lay.addWidget(tabs)

        # --- cartelle
        w = QWidget()
        v = QVBoxLayout(w)
        v.addWidget(QLabel("Cartelle catalogate (sul PC o sul NAS, ad esempio \\\\192.168.1.198\\FRITZ.NAS\\Foto):"))
        self.folders = QListWidget()
        v.addWidget(self.folders, 1)
        row = QHBoxLayout()
        for t, fn in (("➕ Aggiungi cartella", self.add_folder), ("🌐 Aggiungi cartella NAS (percorso)", self.add_nas),
                      ("🔍 Cerca su tutto il PC", self.pc_search), ("➖ Rimuovi", self.remove_folder)):
            b = QPushButton(t)
            b.clicked.connect(fn)
            row.addWidget(b)
        v.addLayout(row)
        g = QFormLayout()
        self.auto_scan = QSpinBox()
        self.auto_scan.setRange(0, 240)
        self.auto_scan.setSuffix(" minuti (0 = mai)")
        self.auto_scan.setValue(int(self.db.getf("auto_scan_min", 15)))
        g.addRow("Controlla foto nuove ogni:", self.auto_scan)
        self.pc_auto = QCheckBox("Ogni settimana cerca da solo nuove cartelle di foto su tutto il PC")
        self.pc_auto.setChecked(self.db.getb("pc_auto", True))
        g.addRow(self.pc_auto)
        self.pc_net = QCheckBox("Nella ricerca su tutto il PC includi anche i dischi di rete (NAS collegati come lettera)")
        self.pc_net.setChecked(self.db.getb("pc_network", False))
        g.addRow(self.pc_net)
        v.addLayout(g)
        tabs.addTab(w, "📁 Cartelle")
        self.load_folders()

        # --- intelligenza artificiale
        w = QWidget()
        f = QFormLayout(w)
        from ..core.faces import faces_available
        from ..core.clip_ai import clip_available
        from ..core.onnx_util import device_name
        self.lbl_models = QLabel(
            f"Riconoscimento volti: {'✅ installato' if faces_available() else '❌ da scaricare'}<br>"
            f"Generi, ricerca a parole e qualità: {'✅ installato' if clip_available() else '❌ da scaricare'}<br>"
            f"Calcolo su: {device_name()}")
        f.addRow(self.lbl_models)
        b = QPushButton("⬇ Scarica / aggiorna i modelli (circa 450 MB, una volta sola)")
        b.clicked.connect(lambda: (self.accept(), main.download_models()))
        f.addRow(b)
        self.use_gpu = QCheckBox("Usa la scheda video (più veloce)")
        self.use_gpu.setChecked(self.db.getb("use_gpu", True))
        f.addRow(self.use_gpu)
        self.use_faces = QCheckBox("Riconosci i volti delle persone")
        self.use_faces.setChecked(self.db.getb("use_faces", True))
        f.addRow(self.use_faces)
        self.best_th = QSpinBox()
        self.best_th.setRange(30, 95)
        self.best_th.setValue(int(self.db.getf("best_threshold", 62)))
        f.addRow("Punteggio minimo per «Migliori»:", self.best_th)
        self.face_match = QDoubleSpinBox()
        self.face_match.setRange(0.25, 0.7)
        self.face_match.setSingleStep(0.02)
        self.face_match.setValue(self.db.getf("face_match", 0.42))
        f.addRow("Severità riconoscimento volti (più alto = più severo):", self.face_match)
        self.dup_th = QSpinBox()
        self.dup_th.setRange(0, 16)
        self.dup_th.setValue(int(self.db.getf("dup_threshold", 10)))
        f.addRow("Somiglianza per «quasi uguali» (più alto = più foto raggruppate):", self.dup_th)
        self.event_gap = QSpinBox()
        self.event_gap.setRange(2, 72)
        self.event_gap.setSuffix(" ore")
        self.event_gap.setValue(int(self.db.getf("event_gap_hours", 16)))
        f.addRow("Nuovo evento dopo una pausa di:", self.event_gap)
        tabs.addTab(w, "🧠 Intelligenza artificiale")

        # --- backup
        w = QWidget()
        f = QFormLayout(w)
        self.backup_dir = QLineEdit(self.db.get("backup_dir", ""))
        rb = QHBoxLayout()
        rb.addWidget(self.backup_dir)
        b = QPushButton("Sfoglia…")
        b.clicked.connect(lambda: self.backup_dir.setText(pick_dir(self, "Cartella per il backup del catalogo") or self.backup_dir.text()))
        rb.addWidget(b)
        f.addRow("Cartella backup (consigliato il NAS):", rb)
        self.backup_auto = QCheckBox("Backup automatico ogni giorno all'avvio")
        self.backup_auto.setChecked(self.db.getb("backup_auto", True))
        f.addRow(self.backup_auto)
        f.addRow(QLabel(f"Ultimo backup: {self.db.get('last_backup', 'mai')}"))
        r2 = QHBoxLayout()
        b1 = QPushButton("💾 Fai il backup adesso")
        b1.clicked.connect(self.backup_now)
        b2 = QPushButton("♻ Ripristina da un backup…")
        b2.clicked.connect(self.restore)
        r2.addWidget(b1)
        r2.addWidget(b2)
        f.addRow(r2)
        f.addRow(QLabel("<span style='color:gray'>Il backup salva il catalogo (nomi, album, generi, luoghi). "
                        "Le foto restano dove sono.</span>"))
        tabs.addTab(w, "💾 Backup")

        # --- aspetto
        w = QWidget()
        f = QFormLayout(w)
        self.theme = QComboBox()
        self.theme.addItems(["Chiaro", "Scuro"])
        self.theme.setCurrentText(self.db.get("theme", "Chiaro"))
        f.addRow("Tema:", self.theme)
        self.font = QSpinBox()
        self.font.setRange(9, 16)
        self.font.setValue(int(self.db.getf("font_size", 11)))
        f.addRow("Grandezza testo:", self.font)
        self.xmp_auto = QCheckBox("Scrivi i file XMP accanto alle foto quando cambio nomi o generi")
        self.xmp_auto.setChecked(self.db.getb("xmp_auto", False))
        f.addRow(self.xmp_auto)
        tabs.addTab(w, "🎨 Aspetto")
        lay.addWidget(buttons(self, "Salva"))

    def load_folders(self):
        self.folders.clear()
        for r in self.db.q("SELECT f.id, f.path, (SELECT COUNT(*) FROM photos p WHERE p.folder_id=f.id AND p.missing=0) n FROM folders f WHERE enabled=1 ORDER BY path"):
            it = QListWidgetItem(f"{r['path']}   ({r['n']} file)")
            it.setData(Qt.UserRole, r["id"])
            self.folders.addItem(it)

    def add_folder(self):
        d = pick_dir(self, "Scegli una cartella di foto")
        if d:
            self.main.add_folders([d], run=False)
            self.load_folders()

    def add_nas(self):
        from PySide6.QtWidgets import QInputDialog
        p, ok = QInputDialog.getText(self, "Cartella sul NAS",
                                     "Percorso di rete (es. \\\\192.168.1.198\\FRITZ.NAS\\Foto) o lettera di unità (es. Z:\\Foto):")
        if ok and p.strip():
            if not os.path.isdir(p.strip()):
                if not ask(self, "NAS", "La cartella ora non è raggiungibile. Aggiungerla lo stesso?\n"
                                        "Verrà catalogata quando il NAS sarà acceso."):
                    return
            self.main.add_folders([p.strip()], run=False)
            self.load_folders()

    def pc_search(self):
        self.accept()
        self.main.search_whole_pc()

    def remove_folder(self):
        it = self.folders.currentItem()
        if it and ask(self, "Rimuovi cartella", "Togliere la cartella dal catalogo?\nLe foto sul disco NON vengono cancellate."):
            self.db.ex("UPDATE folders SET enabled=0 WHERE id=?", (it.data(Qt.UserRole),))
            self.db.ex("UPDATE photos SET missing=1 WHERE folder_id=?", (it.data(Qt.UserRole),))
            self.load_folders()

    def backup_now(self):
        d = self.backup_dir.text().strip() or pick_dir(self, "Cartella per il backup")
        if d:
            self.backup_dir.setText(d)
            p = tools.backup_catalog(self.db, d)
            info(self, "Backup", f"Backup salvato:\n{p}")

    def restore(self):
        f, _ = QFileDialog.getOpenFileName(self, "Scegli il backup", self.backup_dir.text(), "Catalogo (*.db)")
        if f and ask(self, "Ripristina", "Il catalogo attuale verrà sostituito con il backup scelto. Continuare?"):
            tools.restore_catalog(self.db, f)
            info(self, "Ripristino", "Catalogo ripristinato.")

    def accept(self):
        db = self.db
        db.set("auto_scan_min", self.auto_scan.value())
        db.set("pc_auto", int(self.pc_auto.isChecked()))
        db.set("pc_network", int(self.pc_net.isChecked()))
        db.set("use_gpu", int(self.use_gpu.isChecked()))
        db.set("use_faces", int(self.use_faces.isChecked()))
        changed_q = int(db.getf("best_threshold", 62)) != self.best_th.value() or \
            int(db.getf("dup_threshold", 10)) != self.dup_th.value() or \
            abs(db.getf("face_match", 0.42) - self.face_match.value()) > 1e-6 or \
            int(db.getf("event_gap_hours", 16)) != self.event_gap.value()
        db.set("best_threshold", self.best_th.value())
        db.set("dup_threshold", self.dup_th.value())
        db.set("face_match", self.face_match.value())
        db.set("event_gap_hours", self.event_gap.value())
        db.set("backup_dir", self.backup_dir.text().strip())
        db.set("backup_auto", int(self.backup_auto.isChecked()))
        db.set("theme", self.theme.currentText())
        db.set("font_size", self.font.value())
        db.set("xmp_auto", int(self.xmp_auto.isChecked()))
        self.main.apply_theme()
        self.main.setup_auto_scan()
        if changed_q:
            self.main.run_postprocess()
        super().accept()


# ====================================================================== risultati ricerca nel PC
class PCResultsDialog(QDialog):
    def __init__(self, parent, found):
        super().__init__(parent)
        self.setWindowTitle("Foto trovate nel PC")
        self.resize(900, 560)
        lay = QVBoxLayout(self)
        lay.addWidget(QLabel(f"Ho trovato <b>{len(found)}</b> cartelle con foto non ancora nel catalogo. "
                             "Spunta quelle da aggiungere:"))
        self.table = QTableWidget(len(found), 3)
        self.table.setHorizontalHeaderLabels(["Cartella", "Foto", "Video"])
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.Stretch)
        self.table.verticalHeader().hide()
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        for i, (d, n, nv, _) in enumerate(found):
            it = QTableWidgetItem(d)
            it.setFlags(it.flags() | Qt.ItemIsUserCheckable)
            # suggerisco le cartelle tipiche di foto personali
            low = d.lower()
            likely = n >= 20 or any(k in low for k in ("foto", "immagini", "pictures", "dcim", "camera", "whatsapp", "vacanz", "photos"))
            it.setCheckState(Qt.Checked if likely else Qt.Unchecked)
            self.table.setItem(i, 0, it)
            self.table.setItem(i, 1, QTableWidgetItem(str(n)))
            self.table.setItem(i, 2, QTableWidgetItem(str(nv)))
        lay.addWidget(self.table, 1)
        row = QHBoxLayout()
        for t, st in (("Seleziona tutte", Qt.Checked), ("Deseleziona tutte", Qt.Unchecked)):
            b = QPushButton(t)
            b.clicked.connect(lambda _, s=st: [self.table.item(i, 0).setCheckState(s) for i in range(self.table.rowCount())])
            row.addWidget(b)
        row.addStretch()
        lay.addLayout(row)
        lay.addWidget(buttons(self, "Aggiungi al catalogo"))

    def selected(self):
        return [self.table.item(i, 0).text() for i in range(self.table.rowCount())
                if self.table.item(i, 0).checkState() == Qt.Checked]


# ====================================================================== importa
class ImportDialog(QDialog):
    def __init__(self, main):
        super().__init__(main)
        self.setWindowTitle("Importa foto")
        self.resize(640, 320)
        db = main.db
        f = QFormLayout(self)
        f.addRow(QLabel("Copia le foto da telefono, scheda SD, chiavetta o NAS. I doppioni vengono saltati.<br>"
                        "<span style='color:gray'>Telefono: collegalo con il cavo, scegli «Trasferimento file» e poi "
                        "seleziona la cartella DCIM\\Camera. Se Windows non la mostra come cartella, copiala prima sul PC.</span>"))
        self.src = QLineEdit()
        r = QHBoxLayout()
        r.addWidget(self.src)
        b = QPushButton("Sfoglia…")
        b.clicked.connect(lambda: self.src.setText(pick_dir(self, "Da dove importo?") or self.src.text()))
        r.addWidget(b)
        f.addRow("Da:", r)
        default_dest = db.get("import_dest", str(Path.home() / "Pictures" / "SirJoe Foto"))
        self.dst = QLineEdit(default_dest)
        r2 = QHBoxLayout()
        r2.addWidget(self.dst)
        b2 = QPushButton("Sfoglia…")
        b2.clicked.connect(lambda: self.dst.setText(pick_dir(self, "Dove le metto?") or self.dst.text()))
        r2.addWidget(b2)
        f.addRow("A:", r2)
        self.struct = QComboBox()
        self.struct.addItems(["anno/mese", "anno", "giorno", "tutte insieme"])
        f.addRow("Organizza in cartelle per:", self.struct)
        self.move = QCheckBox("Sposta invece di copiare (libera spazio sulla sorgente)")
        f.addRow(self.move)
        f.addRow(buttons(self, "Importa"))


# ====================================================================== esporta
class ExportDialog(QDialog):
    def __init__(self, main, count):
        super().__init__(main)
        self.setWindowTitle(f"Esporta {count} foto")
        self.resize(620, 360)
        db = main.db
        f = QFormLayout(self)
        self.dst = QLineEdit(db.get("export_dest", str(Path.home() / "Desktop")))
        r = QHBoxLayout()
        r.addWidget(self.dst)
        b = QPushButton("Sfoglia…")
        b.clicked.connect(lambda: self.dst.setText(pick_dir(self, "Dove esporto?") or self.dst.text()))
        r.addWidget(b)
        f.addRow("Cartella:", r)
        self.size = QComboBox()
        self.size.addItems(["Originale (stessa qualità)", "Grande (3840 px)", "Media (2048 px) – adatta per WhatsApp/email",
                            "Piccola (1280 px)", "Mini (800 px)"])
        f.addRow("Dimensione:", self.size)
        self.zip = QCheckBox("Metti tutto in un unico file ZIP")
        f.addRow(self.zip)
        self.pattern = QLineEdit("")
        self.pattern.setPlaceholderText("vuoto = nome originale; es. {data}_{luogo}_{n}")
        f.addRow("Nome dei file:", self.pattern)
        self.wm = QLineEdit()
        self.wm.setPlaceholderText("es. © Sergio Mantovani (lascia vuoto per nessuna scritta)")
        f.addRow("Scritta in basso a destra:", self.wm)
        self.xmp = QCheckBox("Aggiungi file XMP con persone, luogo e generi")
        f.addRow(self.xmp)
        f.addRow(buttons(self, "Esporta"))

    def max_side(self):
        return [0, 3840, 2048, 1280, 800][self.size.currentIndex()]


# ====================================================================== stampa
LAYOUTS = [
    ("1 foto per pagina (adattata)", 1, 1, None),
    ("2 foto 10×15 su A4", 1, 2, (150, 100)),
    ("Foto 13×18 su A4", 1, 1, (180, 130)),
    ("4 foto per pagina", 2, 2, None),
    ("6 foto per pagina", 2, 3, None),
    ("9 foto per pagina", 3, 3, None),
    ("Provini: 20 per pagina con nome", 4, 5, None),
]


class PrintOptionsDialog(QDialog):
    def __init__(self, parent, count):
        super().__init__(parent)
        self.setWindowTitle(f"Stampa {count} foto")
        f = QFormLayout(self)
        self.layout_cb = QComboBox()
        self.layout_cb.addItems([l[0] for l in LAYOUTS])
        f.addRow("Impaginazione:", self.layout_cb)
        self.fill = QCheckBox("Riempi il riquadro (ritaglia i bordi)")
        f.addRow(self.fill)
        self.caption = QCheckBox("Scrivi data e luogo sotto le foto")
        f.addRow(self.caption)
        self.copies = QSpinBox()
        self.copies.setRange(1, 50)
        f.addRow("Copie di ogni foto:", self.copies)
        f.addRow(buttons(self, "Anteprima di stampa"))


def print_photos(parent, db, ids):
    if not ids:
        return
    opt = PrintOptionsDialog(parent, len(ids))
    if not opt.exec():
        return
    name, cols, rows, size_mm = LAYOUTS[opt.layout_cb.currentIndex()]
    contact = name.startswith("Provini")
    fill = opt.fill.isChecked()
    cap = opt.caption.isChecked() or contact
    items = [i for i in ids for _ in range(opt.copies.value())]
    items = [i for i in items if not db.val("SELECT is_video FROM photos WHERE id=?", (i,))]
    printer = QPrinter(QPrinter.HighResolution)
    printer.setPageSize(QPageSize(QPageSize.A4))
    printer.setPageMargins(QMarginsF(8, 8, 8, 8), QPageLayout.Millimeter)

    def paint(pr):
        p = QPainter(pr)
        page = pr.pageRect(QPrinter.DevicePixel)
        dpm = pr.resolution() / 25.4
        W, H = page.width(), page.height()
        per = cols * rows
        landscape_cells = size_mm is not None and size_mm[0] > size_mm[1]
        for start in range(0, len(items), per):
            if start:
                pr.newPage()
            chunk = items[start:start + per]
            gap = 4 * dpm
            cap_h = (6 * dpm) if cap else 0
            if size_mm:
                cw, ch = size_mm[0] * dpm, size_mm[1] * dpm
                if cw > W:
                    cw, ch = ch, cw
                cells = []
                total_h = rows * ch + (rows - 1) * gap
                y0 = (H - total_h) / 2
                for k in range(len(chunk)):
                    cells.append(QRectF((W - cw) / 2, y0 + k * (ch + gap), cw, ch))
            else:
                cw = (W - (cols - 1) * gap) / cols
                ch = (H - (rows - 1) * gap) / rows
                cells = [QRectF((k % cols) * (cw + gap), (k // cols) * (ch + gap), cw, ch) for k in range(len(chunk))]
            for pid, cell in zip(chunk, cells):
                d = tools.photo_info(db, pid)
                try:
                    im = open_image(d["path"])
                except Exception:
                    continue
                box = QRectF(cell.x(), cell.y(), cell.width(), cell.height() - cap_h)
                # ruoto la foto per sfruttare al meglio il riquadro
                if (im.width > im.height) != (box.width() > box.height()) and not contact:
                    im = im.rotate(90, expand=True)
                im.thumbnail((int(box.width()), int(box.height())) if not fill else (int(box.width() * 1.5), int(box.height() * 1.5)))
                qi = QImage(im.convert("RGB").tobytes(), im.width, im.height, im.width * 3, QImage.Format_RGB888)
                ar = im.width / im.height
                if (ar > box.width() / box.height()) == fill:
                    h = box.height()
                    w = h * ar
                else:
                    w = box.width()
                    h = w / ar
                tgt = QRectF(box.x() + (box.width() - w) / 2, box.y() + (box.height() - h) / 2, w, h)
                p.save()
                p.setClipRect(box)
                p.drawImage(tgt, qi)
                p.restore()
                if cap:
                    t = d.get("taken") or ""
                    txt = d["filename"] if contact else ""
                    if t:
                        txt = (txt + "  " if txt else "") + f"{t[8:10]}/{t[5:7]}/{t[:4]}"
                    if d.get("city"):
                        txt += f" · {d['city']}"
                    f = QFont("Arial")
                    f.setPointSizeF(7 if contact else 9)
                    p.setFont(f)
                    p.setPen(QColor("#333"))
                    p.drawText(QRectF(cell.x(), cell.bottom() - cap_h, cell.width(), cap_h), Qt.AlignCenter,
                               p.fontMetrics().elidedText(txt, Qt.ElideRight, int(cell.width())))
        p.end()

    prev = QPrintPreviewDialog(printer, parent)
    prev.setWindowTitle("Anteprima di stampa")
    prev.resize(1000, 800)
    prev.paintRequested.connect(paint)
    prev.exec()


# ====================================================================== fotolibro PDF
class PhotobookDialog(QDialog):
    def __init__(self, parent, count, default_title=""):
        super().__init__(parent)
        self.setWindowTitle(f"Fotolibro PDF ({count} foto)")
        self.resize(560, 360)
        f = QFormLayout(self)
        self.title = QLineEdit(default_title or "Il mio album")
        f.addRow("Titolo:", self.title)
        self.sub = QLineEdit()
        self.sub.setPlaceholderText("es. Estate 2024 · Toscana")
        f.addRow("Sottotitolo:", self.sub)
        self.theme = QComboBox()
        self.theme.addItems(list(THEMES))
        f.addRow("Stile:", self.theme)
        self.orient = QComboBox()
        self.orient.addItems(["orizzontale", "verticale"])
        f.addRow("Pagine:", self.orient)
        self.per = QComboBox()
        self.per.addItems(["automatico", "1 per pagina", "2 per pagina", "3 per pagina", "4 per pagina"])
        f.addRow("Foto per pagina:", self.per)
        self.cap = QComboBox()
        self.cap.addItems(["data e luogo", "completa", "nessuna"])
        f.addRow("Didascalie:", self.cap)
        f.addRow(buttons(self, "Crea PDF"))


# ====================================================================== album automatico
class AutoAlbumDialog(QDialog):
    def __init__(self, main):
        super().__init__(main)
        self.db = main.db
        self.setWindowTitle("Album automatico")
        self.resize(560, 420)
        f = QFormLayout(self)
        f.addRow(QLabel("Scegli cosa mettere nell'album: l'app prende le foto migliori, senza doppioni."))
        self.name = QLineEdit()
        self.name.setPlaceholderText("es. Le più belle dell'estate 2024")
        f.addRow("Nome album:", self.name)
        self.person = QComboBox()
        self.person.addItem("(tutte)", None)
        for r in self.db.q("SELECT id, name FROM persons WHERE hidden=0 ORDER BY name"):
            self.person.addItem(r["name"], r["id"])
        f.addRow("Persona:", self.person)
        self.place = QComboBox()
        self.place.addItem("(tutti)", None)
        for r in self.db.q("SELECT id, name FROM places ORDER BY name"):
            self.place.addItem(r["name"], r["id"])
        f.addRow("Luogo:", self.place)
        self.genre = QComboBox()
        self.genre.addItem("(tutti)", None)
        for r in self.db.q("SELECT id, name FROM genres WHERE enabled=1 ORDER BY name"):
            self.genre.addItem(r["name"], r["id"])
        f.addRow("Genere:", self.genre)
        self.event = QComboBox()
        self.event.addItem("(tutti)", None)
        for r in self.db.q("SELECT id, name FROM events ORDER BY start DESC LIMIT 400"):
            self.event.addItem(r["name"], r["id"])
        f.addRow("Evento:", self.event)
        years = [str(r[0]) for r in self.db.q("SELECT DISTINCT year FROM photos WHERE year IS NOT NULL AND missing=0 ORDER BY year DESC")]
        self.y1 = QComboBox()
        self.y1.addItems(["(qualsiasi)"] + years)
        self.y2 = QComboBox()
        self.y2.addItems(["(qualsiasi)"] + years)
        ry = QHBoxLayout()
        ry.addWidget(QLabel("dal"))
        ry.addWidget(self.y1)
        ry.addWidget(QLabel("al"))
        ry.addWidget(self.y2)
        f.addRow("Anni:", ry)
        self.count = QSpinBox()
        self.count.setRange(5, 2000)
        self.count.setValue(40)
        f.addRow("Numero di foto:", self.count)
        self.spread = QCheckBox("Distribuisci tra i diversi momenti (non tutte dello stesso giorno)")
        self.spread.setChecked(True)
        f.addRow(self.spread)
        f.addRow(buttons(self, "Crea album"))

    def pick(self):
        where, args = ["p.missing=0", "p.is_video=0", "p.dup_best=1"], []
        if self.person.currentData():
            where.append("p.id IN (SELECT photo_id FROM faces WHERE person_id=? AND ignored=0)")
            args.append(self.person.currentData())
        if self.place.currentData():
            where.append("p.place_id=?")
            args.append(self.place.currentData())
        if self.genre.currentData():
            where.append("p.id IN (SELECT photo_id FROM photo_genres WHERE genre_id=?)")
            args.append(self.genre.currentData())
        if self.event.currentData():
            where.append("p.event_id=?")
            args.append(self.event.currentData())
        if self.y1.currentIndex() > 0:
            where.append("p.year>=?")
            args.append(int(self.y1.currentText()))
        if self.y2.currentIndex() > 0:
            where.append("p.year<=?")
            args.append(int(self.y2.currentText()))
        where.append("p.id NOT IN (SELECT photo_id FROM photo_genres pg JOIN genres g ON g.id=pg.genre_id "
                     "WHERE g.name IN ('Documenti','Screenshot') AND pg.score>0.35)")
        rows = self.db.q(f"SELECT p.id, p.quality, p.event_id, p.taken FROM photos p WHERE {' AND '.join(where)} "
                         "ORDER BY p.quality DESC", args)
        n = self.count.value()
        if not self.spread.isChecked() or len(rows) <= n:
            chosen = rows[:n]
        else:
            # giro tra gli eventi prendendo la migliore di ciascuno
            from collections import defaultdict
            by_ev = defaultdict(list)
            for r in rows:
                by_ev[r["event_id"]].append(r)
            queues = sorted(by_ev.values(), key=lambda l: -l[0]["quality"] if l[0]["quality"] else 0)
            chosen = []
            while len(chosen) < n and any(queues):
                for qv in queues:
                    if qv and len(chosen) < n:
                        chosen.append(qv.pop(0))
        chosen.sort(key=lambda r: r["taken"] or "")
        return [r["id"] for r in chosen]


# ====================================================================== rinomina
class RenameDialog(QDialog):
    def __init__(self, main, ids):
        super().__init__(main)
        self.db = main.db
        self.ids = ids
        self.setWindowTitle(f"Rinomina {len(ids)} file")
        self.resize(860, 520)
        lay = QVBoxLayout(self)
        lay.addWidget(QLabel("Codici utilizzabili: {data} {ora} {anno} {mese} {giorno} {luogo} {persone} {genere} {nome} {n}"))
        r = QHBoxLayout()
        self.pattern = QComboBox()
        self.pattern.setEditable(True)
        self.pattern.addItems(["{data}_{luogo}_{n}", "{data}_{ora}", "{anno}-{mese}-{giorno}_{persone}", "{luogo}_{data}_{n}"])
        self.pattern.currentTextChanged.connect(self.preview)
        r.addWidget(QLabel("Modello:"))
        r.addWidget(self.pattern, 1)
        lay.addLayout(r)
        self.table = QTableWidget(0, 2)
        self.table.setHorizontalHeaderLabels(["Nome attuale", "Nuovo nome"])
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.table.verticalHeader().hide()
        lay.addWidget(self.table, 1)
        lay.addWidget(QLabel("<span style='color:#b45309'>Attenzione: i file vengono rinominati davvero sul disco.</span>"))
        lay.addWidget(buttons(self, "Rinomina"))
        self.preview()

    def preview(self):
        self.plan = tools.rename_plan(self.db, self.ids, self.pattern.currentText())
        self.table.setRowCount(len(self.plan))
        for i, (_, s, t) in enumerate(self.plan):
            self.table.setItem(i, 0, QTableWidgetItem(s.name))
            self.table.setItem(i, 1, QTableWidgetItem(t.name))


# ====================================================================== luogo manuale
class PlaceDialog(QDialog):
    def __init__(self, parent, db, count):
        super().__init__(parent)
        self.db = db
        self.setWindowTitle(f"Imposta il luogo ({count} foto)")
        f = QFormLayout(self)
        f.addRow(QLabel("Scegli un luogo già usato o scrivine uno nuovo (es. «Tirrenia», «Casa della nonna»)."))
        self.cb = QComboBox()
        self.cb.setEditable(True)
        self.cb.addItems([r["name"] for r in db.q("SELECT name FROM places ORDER BY name")])
        self.cb.setCurrentText("")
        f.addRow("Luogo:", self.cb)
        self.clear = QCheckBox("Togli il luogo")
        f.addRow(self.clear)
        f.addRow(buttons(self, "Applica"))


# ====================================================================== generi
class GenresDialog(QDialog):
    def __init__(self, main):
        super().__init__(main)
        self.main = main
        self.db = main.db
        self.setWindowTitle("Gestisci i generi")
        self.resize(760, 560)
        lay = QVBoxLayout(self)
        lay.addWidget(QLabel("Spunta i generi da usare. Puoi aggiungerne di nuovi: scrivi il nome in italiano e, se vuoi, "
                             "una breve descrizione di cosa si vede nella foto."))
        self.table = QTableWidget(0, 3)
        self.table.setHorizontalHeaderLabels(["Genere", "Descrizione per l'AI (in inglese, più frasi separate da |)", "Foto"])
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(1, QHeaderView.Stretch)
        self.table.verticalHeader().hide()
        lay.addWidget(self.table, 1)
        r = QHBoxLayout()
        self.new_name = QLineEdit()
        self.new_name.setPlaceholderText("Nuovo genere, es. «Pesca» o «Vespa d'epoca»")
        self.new_desc = QLineEdit()
        self.new_desc.setPlaceholderText("Descrizione (facoltativa), es. «uomo che pesca al mare»")
        b = QPushButton("➕ Aggiungi")
        b.clicked.connect(self.add)
        r.addWidget(self.new_name, 1)
        r.addWidget(self.new_desc, 2)
        r.addWidget(b)
        lay.addLayout(r)
        self.recalc = QCheckBox("Ricalcola i generi di tutte le foto alla chiusura")
        self.recalc.setChecked(False)
        lay.addWidget(self.recalc)
        lay.addWidget(buttons(self, "Salva"))
        self.load()

    def load(self):
        rows = self.db.q("SELECT g.*, (SELECT COUNT(*) FROM photo_genres pg WHERE pg.genre_id=g.id) n FROM genres g ORDER BY g.name")
        self.table.setRowCount(len(rows))
        for i, g in enumerate(rows):
            it = QTableWidgetItem(g["name"])
            it.setData(Qt.UserRole, g["id"])
            it.setFlags(it.flags() | Qt.ItemIsUserCheckable)
            it.setCheckState(Qt.Checked if g["enabled"] else Qt.Unchecked)
            self.table.setItem(i, 0, it)
            self.table.setItem(i, 1, QTableWidgetItem(g["prompt"] or ""))
            n = QTableWidgetItem(str(g["n"]))
            n.setFlags(Qt.ItemIsEnabled)
            self.table.setItem(i, 2, n)

    def add(self):
        name = self.new_name.text().strip()
        if not name:
            return
        desc = self.new_desc.text().strip() or name
        prompt = translate_it(desc)
        self.db.ex("INSERT OR IGNORE INTO genres(name,prompt,builtin) VALUES(?,?,0)", (name, prompt))
        self.new_name.clear()
        self.new_desc.clear()
        self.recalc.setChecked(True)
        self.load()

    def accept(self):
        for i in range(self.table.rowCount()):
            it = self.table.item(i, 0)
            self.db.ex("UPDATE genres SET name=?, prompt=?, enabled=? WHERE id=?",
                       (it.text(), self.table.item(i, 1).text(), int(it.checkState() == Qt.Checked), it.data(Qt.UserRole)))
        if self.recalc.isChecked():
            self.main.run_reclassify()
        super().accept()


# ====================================================================== presentazione
class SlideshowDialog(QDialog):
    def __init__(self, parent, db, count):
        super().__init__(parent)
        self.setWindowTitle(f"Presentazione ({count} foto)")
        f = QFormLayout(self)
        self.sec = QSpinBox()
        self.sec.setRange(2, 60)
        self.sec.setValue(int(db.getf("slide_sec", 5)))
        self.sec.setSuffix(" secondi")
        f.addRow("Durata di ogni foto:", self.sec)
        self.music = QLineEdit(db.get("slide_music", ""))
        r = QHBoxLayout()
        r.addWidget(self.music)
        b = QPushButton("Sfoglia…")
        b.clicked.connect(lambda: self.music.setText(pick_dir(self, "Cartella con la musica (mp3)") or self.music.text()))
        r.addWidget(b)
        f.addRow("Musica (cartella mp3):", r)
        self.shuffle = QCheckBox("Ordine casuale")
        f.addRow(self.shuffle)
        self.caps = QCheckBox("Mostra data, luogo e persone")
        self.caps.setChecked(True)
        f.addRow(self.caps)
        f.addRow(QLabel("<span style='color:gray'>Durante la presentazione: frecce per avanzare, spazio per la pausa, Esc per uscire.</span>"))
        f.addRow(buttons(self, "Avvia"))


class GalleryDialog(QDialog):
    def __init__(self, parent, db, default_title=""):
        super().__init__(parent)
        self.setWindowTitle("Galleria web")
        f = QFormLayout(self)
        self.title = QLineEdit(default_title or "Le mie foto")
        f.addRow("Titolo:", self.title)
        self.dst = QLineEdit(db.get("export_dest", str(Path.home() / "Desktop")))
        r = QHBoxLayout()
        r.addWidget(self.dst)
        b = QPushButton("Sfoglia…")
        b.clicked.connect(lambda: self.dst.setText(pick_dir(self, "Dove salvo la galleria?") or self.dst.text()))
        r.addWidget(b)
        f.addRow("Cartella:", r)
        f.addRow(QLabel("<span style='color:gray'>Crea una pagina da aprire con il browser. Puoi copiarla su una chiavetta "
                        "o sul NAS e mostrarla ai parenti.</span>"))
        f.addRow(buttons(self, "Crea galleria"))
