"""Fotolibro impaginato in PDF, pronto da stampare."""
import io
from datetime import datetime
from pathlib import Path

from PIL import Image
from reportlab.lib.pagesizes import A4, landscape, portrait
from reportlab.lib.units import mm
from reportlab.lib.utils import ImageReader
from reportlab.pdfgen import canvas

from .metadata import open_image
from .tools import photo_info

MESI = ["", "gennaio", "febbraio", "marzo", "aprile", "maggio", "giugno", "luglio",
        "agosto", "settembre", "ottobre", "novembre", "dicembre"]

THEMES = {
    "Bianco classico": ((1, 1, 1), (0.15, 0.15, 0.15), (0.45, 0.45, 0.45)),
    "Nero elegante": ((0.08, 0.08, 0.08), (0.95, 0.95, 0.95), (0.7, 0.7, 0.7)),
    "Crema vintage": ((0.97, 0.94, 0.87), (0.30, 0.22, 0.15), (0.5, 0.42, 0.33)),
    "Blu mare": ((0.90, 0.95, 0.98), (0.05, 0.25, 0.42), (0.25, 0.42, 0.55)),
}


def _caption(info, mode):
    if mode == "nessuna":
        return ""
    parts = []
    if info.get("taken"):
        t = datetime.strptime(info["taken"], "%Y-%m-%d %H:%M:%S")
        parts.append(f"{t.day} {MESI[t.month]} {t.year}")
    if info.get("city"):
        parts.append(info["city"])
    if mode == "completa" and info.get("persons"):
        parts.append(", ".join(info["persons"]))
    return " · ".join(parts)


def _img_reader(path, max_px=2400):
    im = open_image(path)
    im.thumbnail((max_px, max_px), Image.LANCZOS)
    b = io.BytesIO()
    im.save(b, "JPEG", quality=90)
    b.seek(0)
    return ImageReader(b), im.size


def _draw_fit(c, path, x, y, w, h, fill=True):
    """Disegna la foto nel riquadro; fill=True riempie ritagliando, altrimenti adatta."""
    rd, (iw, ih) = _img_reader(path)
    ar, br = iw / ih, w / h
    c.saveState()
    p = c.beginPath()
    p.rect(x, y, w, h)
    c.clipPath(p, stroke=0, fill=0)
    if (ar > br) == fill:
        dh = h
        dw = h * ar
    else:
        dw = w
        dh = w / ar
    c.drawImage(rd, x + (w - dw) / 2, y + (h - dh) / 2, dw, dh)
    c.restoreState()


def make_photobook(db, ids, out_path, title="Il mio album", subtitle="", theme="Bianco classico",
                   orientation="orizzontale", captions="data e luogo", per_page="automatico",
                   progress=None, cancelled=lambda: False):
    bg, fg, sub = THEMES.get(theme, THEMES["Bianco classico"])
    size = landscape(A4) if orientation == "orizzontale" else portrait(A4)
    W, H = size
    M = 14 * mm
    G = 5 * mm
    c = canvas.Canvas(str(out_path), pagesize=size)
    c.setTitle(title)
    c.setAuthor("SirJoe Foto")
    infos = [photo_info(db, i) for i in ids]
    infos = [i for i in infos if i and not i.get("is_video") and Path(i["path"]).exists()]

    def page_bg():
        c.setFillColorRGB(*bg)
        c.rect(0, 0, W, H, stroke=0, fill=1)

    # copertina
    page_bg()
    if infos:
        cover = max(infos, key=lambda i: i.get("quality") or 0)
        _draw_fit(c, cover["path"], M, M + 40 * mm, W - 2 * M, H - 2 * M - 40 * mm)
    c.setFillColorRGB(*fg)
    c.setFont("Helvetica-Bold", 30)
    c.drawCentredString(W / 2, M + 20 * mm, title)
    if subtitle:
        c.setFillColorRGB(*sub)
        c.setFont("Helvetica", 14)
        c.drawCentredString(W / 2, M + 9 * mm, subtitle)
    c.showPage()

    fixed = {"1 per pagina": 1, "2 per pagina": 2, "3 per pagina": 3, "4 per pagina": 4}.get(per_page)
    pattern = [1, 2, 3, 4, 2, 1, 3]
    i, k, page_no = 0, 0, 1
    cap_h = 6 * mm if captions != "nessuna" else 0
    while i < len(infos):
        if cancelled():
            break
        n = fixed or pattern[k % len(pattern)]
        k += 1
        group = infos[i:i + n]
        i += len(group)
        n = len(group)
        if progress:
            progress(f"Impagino pagina {page_no + 1}", i, len(infos))
        page_bg()
        aw, ah = W - 2 * M, H - 2 * M - 8 * mm
        if n == 1:
            cells = [(M, M + 8 * mm, aw, ah)]
        elif n == 2:
            if W > H:
                cw = (aw - G) / 2
                cells = [(M, M + 8 * mm, cw, ah), (M + cw + G, M + 8 * mm, cw, ah)]
            else:
                ch = (ah - G) / 2
                cells = [(M, M + 8 * mm + ch + G, aw, ch), (M, M + 8 * mm, aw, ch)]
        elif n == 3:
            if W > H:
                bw = aw * 0.6
                sw = aw - bw - G
                sh = (ah - G) / 2
                cells = [(M, M + 8 * mm, bw, ah), (M + bw + G, M + 8 * mm + sh + G, sw, sh), (M + bw + G, M + 8 * mm, sw, sh)]
            else:
                bh = ah * 0.55
                sh = ah - bh - G
                sw = (aw - G) / 2
                cells = [(M, M + 8 * mm + sh + G, aw, bh), (M, M + 8 * mm, sw, sh), (M + sw + G, M + 8 * mm, sw, sh)]
        else:
            cw, ch = (aw - G) / 2, (ah - G) / 2
            cells = [(M, M + 8 * mm + ch + G, cw, ch), (M + cw + G, M + 8 * mm + ch + G, cw, ch),
                     (M, M + 8 * mm, cw, ch), (M + cw + G, M + 8 * mm, cw, ch)]
        for info, (x, y, w, h) in zip(group, cells):
            cap = _caption(info, captions)
            fill = n > 1
            _draw_fit(c, info["path"], x, y + (cap_h if cap else 0), w, h - (cap_h if cap else 0), fill=fill)
            if cap:
                c.setFillColorRGB(*sub)
                c.setFont("Helvetica", 9)
                c.drawString(x, y + 1.5 * mm, cap[:110])
        page_no += 1
        c.setFillColorRGB(*sub)
        c.setFont("Helvetica", 8)
        c.drawCentredString(W / 2, 6 * mm, str(page_no))
        c.showPage()
    c.save()
    return out_path
