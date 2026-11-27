"""Esportazione, importazione, rinomina, XMP, galleria web, backup, ritocchi."""
import html
import os
import re
import shutil
import sqlite3
import zipfile
from datetime import datetime
from pathlib import Path

from PIL import Image, ImageDraw, ImageEnhance, ImageFont, ImageOps

from .config import ALL_EXT, VIDEO_EXT
from .db import DB
from .metadata import file_sha1, open_image

MONTHS_FULL = ["", "Gennaio", "Febbraio", "Marzo", "Aprile", "Maggio", "Giugno", "Luglio",
               "Agosto", "Settembre", "Ottobre", "Novembre", "Dicembre"]


def safe_name(s: str) -> str:
    s = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", s or "").strip(" .")
    return s[:120] or "senza_nome"


def unique_path(p: Path) -> Path:
    if not p.exists():
        return p
    i = 2
    while True:
        q = p.with_name(f"{p.stem}_{i}{p.suffix}")
        if not q.exists():
            return q
        i += 1


def photo_info(db: DB, pid: int) -> dict:
    r = db.one("SELECT p.*, pl.name AS place, pl.city AS city, pl.country AS country FROM photos p "
               "LEFT JOIN places pl ON pl.id=p.place_id WHERE p.id=?", (pid,))
    d = dict(r) if r else {}
    d["persons"] = [x["name"] for x in db.q(
        "SELECT DISTINCT pe.name FROM faces f JOIN persons pe ON pe.id=f.person_id WHERE f.photo_id=? AND f.ignored=0", (pid,))]
    d["genres"] = [x["name"] for x in db.q(
        "SELECT g.name FROM photo_genres pg JOIN genres g ON g.id=pg.genre_id WHERE pg.photo_id=? ORDER BY pg.score DESC", (pid,))]
    return d


# ------------------------------------------------------------------ nomi file con modello
def render_pattern(pattern: str, info: dict, n: int) -> str:
    t = datetime.strptime(info["taken"], "%Y-%m-%d %H:%M:%S") if info.get("taken") else None
    rep = {
        "{data}": t.strftime("%Y-%m-%d") if t else "senza-data",
        "{ora}": t.strftime("%H-%M-%S") if t else "",
        "{anno}": t.strftime("%Y") if t else "",
        "{mese}": t.strftime("%m") if t else "",
        "{giorno}": t.strftime("%d") if t else "",
        "{luogo}": info.get("city") or "",
        "{persone}": "-".join(info.get("persons", [])[:3]),
        "{genere}": (info.get("genres") or [""])[0],
        "{nome}": Path(info["path"]).stem,
        "{n}": f"{n:03d}",
    }
    s = pattern
    for k, v in rep.items():
        s = s.replace(k, v)
    s = re.sub(r"[_\- ]{2,}", "_", s).strip("_- ")
    return safe_name(s)


# ------------------------------------------------------------------ esportazione
def export_photos(db: DB, ids, dest, max_side=0, quality=92, as_zip=False, pattern="",
                  watermark="", with_xmp=False, progress=None, cancelled=lambda: False):
    dest = Path(dest)
    dest.mkdir(parents=True, exist_ok=True)
    zf = None
    if as_zip:
        zpath = unique_path(dest / f"SirJoeFoto_{datetime.now():%Y-%m-%d_%H%M}.zip")
        zf = zipfile.ZipFile(zpath, "w", zipfile.ZIP_STORED)
    out = []
    for n, pid in enumerate(ids, 1):
        if cancelled():
            break
        info = photo_info(db, pid)
        src = Path(info["path"])
        if progress:
            progress(f"Esporto {n} di {len(ids)}", n, len(ids))
        if not src.exists():
            continue
        name = (render_pattern(pattern, info, n) if pattern else src.stem)
        is_video = src.suffix.lower() in VIDEO_EXT
        if is_video or (not max_side and not watermark):
            target = dest / f"{name}{src.suffix.lower()}"
            if zf:
                zf.write(src, f"{name}{src.suffix.lower()}")
            else:
                target = unique_path(target)
                shutil.copy2(src, target)
                out.append(target)
        else:
            im = open_image(str(src))
            if max_side:
                im.thumbnail((max_side, max_side), Image.LANCZOS)
            if watermark:
                im = add_watermark(im, watermark)
            exif = b""
            try:
                with Image.open(src) as raw:
                    ex = raw.getexif()
                    ex[274] = 1
                    exif = ex.tobytes()
            except Exception:
                pass
            if zf:
                import io
                b = io.BytesIO()
                im.save(b, "JPEG", quality=quality, exif=exif)
                zf.writestr(f"{name}.jpg", b.getvalue())
            else:
                target = unique_path(dest / f"{name}.jpg")
                im.save(target, "JPEG", quality=quality, exif=exif)
                out.append(target)
        if with_xmp and not zf and out:
            write_xmp(db, pid, out[-1].with_suffix(".xmp"))
    if zf:
        zf.close()
        return [zpath]
    return out


def add_watermark(im: Image.Image, text: str) -> Image.Image:
    im = im.convert("RGBA")
    layer = Image.new("RGBA", im.size, (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)
    size = max(14, im.width // 40)
    try:
        font = ImageFont.truetype("arial.ttf", size)
    except Exception:
        font = ImageFont.load_default(size)
    bbox = d.textbbox((0, 0), text, font=font)
    w, h = bbox[2] - bbox[0], bbox[3] - bbox[1]
    x, y = im.width - w - size, im.height - h - size
    d.text((x + 2, y + 2), text, font=font, fill=(0, 0, 0, 110))
    d.text((x, y), text, font=font, fill=(255, 255, 255, 190))
    return Image.alpha_composite(im, layer).convert("RGB")


# ------------------------------------------------------------------ XMP
def xmp_content(info: dict) -> str:
    kw = list(dict.fromkeys(info.get("genres", []) + info.get("persons", []) +
                            ([info["city"]] if info.get("city") else [])))
    rating = 0
    q = info.get("quality") or 0
    if q:
        rating = 5 if q >= 80 else 4 if q >= 68 else 3 if q >= 55 else 2 if q >= 40 else 1
    li = lambda xs: "".join(f"<rdf:li>{html.escape(x)}</rdf:li>" for x in xs)
    return f"""<?xpacket begin="﻿" id="W5M0MpCehiHzreSzNTczkc9d"?>
<x:xmpmeta xmlns:x="adobe:ns:meta/" x:xmptk="SirJoe Foto">
 <rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#">
  <rdf:Description rdf:about=""
    xmlns:dc="http://purl.org/dc/elements/1.1/"
    xmlns:xmp="http://ns.adobe.com/xap/1.0/"
    xmlns:photoshop="http://ns.adobe.com/photoshop/1.0/"
    xmlns:Iptc4xmpExt="http://iptc.org/std/Iptc4xmpExt/2008-02-29/"
    xmlns:MicrosoftPhoto="http://ns.microsoft.com/photo/1.0/"
    xmp:Rating="{rating}"
    photoshop:City="{html.escape(info.get('city') or '')}"
    photoshop:Country="{html.escape(info.get('country') or '')}">
   <dc:subject><rdf:Bag>{li(kw)}</rdf:Bag></dc:subject>
   <MicrosoftPhoto:LastKeywordXMP><rdf:Bag>{li(kw)}</rdf:Bag></MicrosoftPhoto:LastKeywordXMP>
   <Iptc4xmpExt:PersonInImage><rdf:Bag>{li(info.get('persons', []))}</rdf:Bag></Iptc4xmpExt:PersonInImage>
  </rdf:Description>
 </rdf:RDF>
</x:xmpmeta>
<?xpacket end="w"?>"""


def write_xmp(db: DB, pid: int, target: Path | None = None):
    info = photo_info(db, pid)
    src = Path(info["path"])
    target = target or src.with_suffix(".xmp")
    target.write_text(xmp_content(info), encoding="utf-8")
    return target


# ------------------------------------------------------------------ importazione
def import_from(db: DB, source, dest_root, structure="anno/mese", move=False,
                progress=None, cancelled=lambda: False):
    from .metadata import read_exif, date_from_filename
    source, dest_root = Path(source), Path(dest_root)
    files = [p for p in source.rglob("*") if p.is_file() and p.suffix.lower() in ALL_EXT]
    known = {r[0] for r in db.q("SELECT sha1 FROM photos WHERE sha1 IS NOT NULL")}
    copied, skipped = 0, 0
    for i, f in enumerate(files, 1):
        if cancelled():
            break
        if progress:
            progress(f"Importo {i} di {len(files)}: {f.name}", i, len(files))
        try:
            is_video = f.suffix.lower() in VIDEO_EXT
            sha = file_sha1(str(f), limit=8 << 20) + f"-{f.stat().st_size}" if is_video else file_sha1(str(f))
            if sha in known:
                skipped += 1
                continue
            known.add(sha)
            taken = None
            if not is_video:
                try:
                    with Image.open(f) as im:
                        taken = read_exif(im).get("taken")
                except Exception:
                    pass
            taken = taken or date_from_filename(f.name) or datetime.fromtimestamp(f.stat().st_mtime)
            if structure == "anno/mese":
                sub = Path(f"{taken.year}") / f"{taken.year}-{taken.month:02d} {MONTHS_FULL[taken.month]}"
            elif structure == "anno":
                sub = Path(f"{taken.year}")
            elif structure == "giorno":
                sub = Path(f"{taken.year}") / taken.strftime("%Y-%m-%d")
            else:
                sub = Path(".")
            target = unique_path(dest_root / sub / f.name)
            target.parent.mkdir(parents=True, exist_ok=True)
            (shutil.move if move else shutil.copy2)(str(f), str(target))
            copied += 1
        except Exception:
            continue
    # aggiungo la destinazione al catalogo
    if not db.val("SELECT 1 FROM folders WHERE ? LIKE path || '%'", (str(dest_root),)):
        db.ex("INSERT OR IGNORE INTO folders(path) VALUES(?)", (str(dest_root),))
    return copied, skipped


# ------------------------------------------------------------------ rinomina
def rename_plan(db: DB, ids, pattern):
    plan = []
    used = set()
    for n, pid in enumerate(ids, 1):
        info = photo_info(db, pid)
        src = Path(info["path"])
        new = render_pattern(pattern, info, n) + src.suffix.lower()
        tgt = src.with_name(new)
        k = 2
        while (tgt.exists() and tgt != src) or str(tgt).lower() in used:
            tgt = src.with_name(f"{Path(new).stem}_{k}{src.suffix.lower()}")
            k += 1
        used.add(str(tgt).lower())
        plan.append((pid, src, tgt))
    return plan


def rename_apply(db: DB, plan):
    done = 0
    for pid, src, tgt in plan:
        if src == tgt or not src.exists():
            continue
        try:
            src.rename(tgt)
            for side in (src.with_suffix(".xmp"),):
                if side.exists():
                    side.rename(tgt.with_suffix(".xmp"))
            db.ex("UPDATE photos SET path=?, filename=? WHERE id=?", (str(tgt), tgt.name, pid))
            done += 1
        except OSError:
            continue
    return done


# ------------------------------------------------------------------ galleria web
def web_gallery(db: DB, ids, dest, title="Le mie foto", progress=None):
    dest = Path(dest) / safe_name(title)
    (dest / "foto").mkdir(parents=True, exist_ok=True)
    (dest / "mini").mkdir(exist_ok=True)
    items = []
    for n, pid in enumerate(ids, 1):
        info = photo_info(db, pid)
        src = Path(info["path"])
        if not src.exists() or src.suffix.lower() in VIDEO_EXT:
            continue
        if progress:
            progress(f"Preparo la galleria {n} di {len(ids)}", n, len(ids))
        im = open_image(str(src))
        big = im.copy()
        big.thumbnail((1920, 1920), Image.LANCZOS)
        big.save(dest / "foto" / f"{n:04d}.jpg", "JPEG", quality=88)
        im.thumbnail((400, 400), Image.LANCZOS)
        im.save(dest / "mini" / f"{n:04d}.jpg", "JPEG", quality=80)
        cap = " · ".join(x for x in [info.get("taken", "")[:10], info.get("city") or "", ", ".join(info["persons"])] if x)
        items.append((f"{n:04d}.jpg", cap))
    figs = "\n".join(f'<a href="foto/{f}" data-cap="{html.escape(c)}"><img loading="lazy" src="mini/{f}" alt=""></a>'
                     for f, c in items)
    page = f"""<!DOCTYPE html><html lang="it"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>{html.escape(title)}</title>
<style>body{{margin:0;font-family:Segoe UI,Arial,sans-serif;background:#111;color:#eee}}
h1{{font-weight:500;padding:20px 24px 4px;margin:0}}p.s{{padding:0 24px;color:#999;margin:0 0 12px}}
.g{{display:grid;grid-template-columns:repeat(auto-fill,minmax(200px,1fr));gap:6px;padding:0 12px 24px}}
.g img{{width:100%;aspect-ratio:1;object-fit:cover;border-radius:4px;display:block}}
#lb{{position:fixed;inset:0;background:rgba(0,0,0,.94);display:none;align-items:center;justify-content:center;flex-direction:column}}
#lb img{{max-width:96vw;max-height:88vh}}#lb div{{margin-top:10px;color:#ccc}}
.nav{{position:fixed;top:50%;font-size:48px;color:#fff;cursor:pointer;user-select:none;padding:20px}}</style></head>
<body><h1>{html.escape(title)}</h1><p class="s">{len(items)} foto · creato con SirJoe Foto</p><div class="g">{figs}</div>
<div id="lb"><img><div></div><span class="nav" style="left:0">&#8249;</span><span class="nav" style="right:0">&#8250;</span></div>
<script>const a=[...document.querySelectorAll('.g a')],lb=document.getElementById('lb'),im=lb.querySelector('img'),cp=lb.querySelector('div');let i=0;
function show(k){{i=(k+a.length)%a.length;im.src=a[i].href;cp.textContent=a[i].dataset.cap;lb.style.display='flex'}}
a.forEach((x,k)=>x.onclick=e=>{{e.preventDefault();show(k)}});
lb.querySelectorAll('.nav')[0].onclick=e=>{{e.stopPropagation();show(i-1)}};lb.querySelectorAll('.nav')[1].onclick=e=>{{e.stopPropagation();show(i+1)}};
lb.onclick=()=>lb.style.display='none';document.onkeydown=e=>{{if(lb.style.display!='flex')return;if(e.key=='ArrowLeft')show(i-1);if(e.key=='ArrowRight')show(i+1);if(e.key=='Escape')lb.style.display='none'}};</script>
</body></html>"""
    (dest / "index.html").write_text(page, encoding="utf-8")
    return dest / "index.html"


# ------------------------------------------------------------------ backup del catalogo
def backup_catalog(db: DB, dest_dir, keep=10):
    dest_dir = Path(dest_dir)
    dest_dir.mkdir(parents=True, exist_ok=True)
    target = dest_dir / f"SirJoeFoto_catalogo_{datetime.now():%Y-%m-%d_%H%M}.db"
    out = sqlite3.connect(str(target))
    db.con.backup(out)
    out.close()
    olds = sorted(dest_dir.glob("SirJoeFoto_catalogo_*.db"))
    for o in olds[:-keep]:
        try:
            o.unlink()
        except OSError:
            pass
    db.set("last_backup", datetime.now().isoformat(timespec="seconds"))
    return target


def restore_catalog(db: DB, src):
    inp = sqlite3.connect(str(src))
    inp.backup(db.con)
    inp.close()


# ------------------------------------------------------------------ ritocchi
def auto_enhance(im: Image.Image) -> Image.Image:
    im = ImageOps.autocontrast(im, cutoff=0.5, preserve_tone=True)
    im = ImageEnhance.Color(im).enhance(1.12)
    im = ImageEnhance.Sharpness(im).enhance(1.15)
    return im


def apply_edits(im: Image.Image, rotate=0, straighten=0.0, crop=None, brightness=1.0,
                contrast=1.0, saturation=1.0, auto=False, bw=False) -> Image.Image:
    if rotate:
        im = im.rotate(-rotate, expand=True)
    if straighten:
        import math
        w, h = im.size
        im = im.rotate(-straighten, resample=Image.BICUBIC, expand=False)
        a = math.radians(abs(straighten))
        # ritaglio per eliminare gli angoli vuoti
        sc = 1 / (math.cos(a) + max(w / h, h / w) * math.sin(a))
        nw, nh = int(w * sc), int(h * sc)
        im = im.crop(((w - nw) // 2, (h - nh) // 2, (w + nw) // 2, (h + nh) // 2))
    if crop:
        x, y, cw, ch = crop  # valori 0..1
        W, H = im.size
        im = im.crop((int(x * W), int(y * H), int((x + cw) * W), int((y + ch) * H)))
    if auto:
        im = auto_enhance(im)
    if brightness != 1.0:
        im = ImageEnhance.Brightness(im).enhance(brightness)
    if contrast != 1.0:
        im = ImageEnhance.Contrast(im).enhance(contrast)
    if saturation != 1.0:
        im = ImageEnhance.Color(im).enhance(saturation)
    if bw:
        im = ImageOps.grayscale(im).convert("RGB")
    return im


def save_edited_copy(src: str, im: Image.Image) -> Path:
    s = Path(src)
    target = unique_path(s.with_name(f"{s.stem}_modificata.jpg"))
    exif = b""
    try:
        with Image.open(s) as raw:
            ex = raw.getexif()
            ex[274] = 1
            exif = ex.tobytes()
    except Exception:
        pass
    im.save(target, "JPEG", quality=95, exif=exif)
    return target
