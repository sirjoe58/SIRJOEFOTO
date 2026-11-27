"""Lettura dati EXIF, miniature, nitidezza, esposizione e impronta (phash)."""
import hashlib
import os
from datetime import datetime
from pathlib import Path

import cv2
import numpy as np
from PIL import Image, ImageOps, ExifTags

from .config import THUMB_SIZE, thumbs_dir, VIDEO_EXT

try:  # foto HEIC degli iPhone/telefoni
    from pillow_heif import register_heif_opener
    register_heif_opener()
except Exception:  # pragma: no cover
    pass

Image.MAX_IMAGE_PIXELS = 300_000_000

TAGS = {v: k for k, v in ExifTags.TAGS.items()}


def file_sha1(path: str, limit: int = 0) -> str:
    h = hashlib.sha1()
    with open(path, "rb") as f:
        read = 0
        while True:
            b = f.read(1 << 20)
            if not b:
                break
            h.update(b)
            read += len(b)
            if limit and read >= limit:
                break
    return h.hexdigest()


def thumb_path(photo_id: int) -> Path:
    d = thumbs_dir() / str(photo_id // 1000)
    d.mkdir(exist_ok=True)
    return d / f"{photo_id}.jpg"


def open_image(path: str) -> Image.Image:
    im = Image.open(path)
    im = ImageOps.exif_transpose(im)
    if im.mode not in ("RGB", "L"):
        im = im.convert("RGB")
    elif im.mode == "L":
        im = im.convert("RGB")
    return im


def _ratio(v):
    try:
        return float(v)
    except Exception:
        try:
            return v[0] / v[1]
        except Exception:
            return 0.0


def _gps_to_deg(vals, ref):
    d, m, s = (_ratio(x) for x in vals)
    deg = d + m / 60 + s / 3600
    if ref in ("S", "W", b"S", b"W"):
        deg = -deg
    return deg


def read_exif(im_raw: Image.Image) -> dict:
    out = {}
    try:
        exif = im_raw.getexif()
    except Exception:
        return out
    if not exif:
        return out
    ifd = {}
    try:
        ifd = exif.get_ifd(0x8769)  # Exif IFD
    except Exception:
        pass
    dt = ifd.get(36867) or ifd.get(36868) or exif.get(306)
    if dt:
        try:
            out["taken"] = datetime.strptime(str(dt).strip()[:19], "%Y:%m:%d %H:%M:%S")
        except Exception:
            pass
    make = str(exif.get(271, "") or "").strip()
    model = str(exif.get(272, "") or "").strip()
    cam = (model if make and model.lower().startswith(make.lower()) else f"{make} {model}").strip()
    if cam:
        out["camera"] = cam.replace("\x00", "")
    try:
        gps = exif.get_ifd(0x8825)
        if gps and 2 in gps and 4 in gps:
            lat = _gps_to_deg(gps[2], gps.get(1, "N"))
            lon = _gps_to_deg(gps[4], gps.get(3, "E"))
            if abs(lat) > 0.0001 or abs(lon) > 0.0001:
                out["lat"], out["lon"] = lat, lon
    except Exception:
        pass
    return out


def date_from_filename(name: str):
    """Riconosce date tipo IMG_20240812_153000 o 2024-08-12."""
    import re
    m = re.search(r"(19[89]\d|20[0-4]\d)[-_.]?(0[1-9]|1[0-2])[-_.]?(0[1-9]|[12]\d|3[01])(?:[-_ T]?([01]\d|2[0-3])[-_.]?([0-5]\d)[-_.]?([0-5]\d))?", name)
    if not m:
        return None
    try:
        y, mo, d = int(m.group(1)), int(m.group(2)), int(m.group(3))
        h = int(m.group(4) or 12)
        mi = int(m.group(5) or 0)
        s = int(m.group(6) or 0)
        return datetime(y, mo, d, h, mi, s)
    except Exception:
        return None


def phash(gray: np.ndarray) -> str:
    small = cv2.resize(gray, (32, 32), interpolation=cv2.INTER_AREA).astype(np.float32)
    dct = cv2.dct(small)[:8, :8]
    med = np.median(dct[1:].flatten()) if dct.size else 0
    bits = (dct > med).flatten()
    v = 0
    for b in bits:
        v = (v << 1) | int(b)
    return f"{v:016x}"


def hamming(a: str, b: str) -> int:
    return bin(int(a, 16) ^ int(b, 16)).count("1")


def basic_quality(rgb: np.ndarray) -> tuple[float, float]:
    """Restituisce (nitidezza 0-1, esposizione 0-1)."""
    gray = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)
    h, w = gray.shape
    scale = 1024 / max(h, w)
    if scale < 1:
        gray = cv2.resize(gray, (int(w * scale), int(h * scale)), interpolation=cv2.INTER_AREA)
    # nitidezza: varianza del laplaciano sulla zona più nitida (soggetto) e globale
    lap = cv2.Laplacian(gray, cv2.CV_64F)
    gh, gw = lap.shape
    best = 0.0
    for gy in range(3):
        for gx in range(3):
            tile = lap[gy * gh // 3:(gy + 1) * gh // 3, gx * gw // 3:(gx + 1) * gw // 3]
            if tile.size:
                best = max(best, float(tile.var()))
    glob = float(lap.var())
    sv = 0.6 * best + 0.4 * glob
    sharp = float(np.clip(np.log10(sv + 1) / 3.0, 0, 1))
    g = gray.astype(np.float32) / 255.0
    mean = float(g.mean())
    clip_hi = float((g > 0.98).mean())
    clip_lo = float((g < 0.02).mean())
    expo = 1.0 - min(1.0, abs(mean - 0.47) * 1.8) - min(0.5, (clip_hi + clip_lo) * 1.5)
    return sharp, float(np.clip(expo, 0, 1))


def video_frame(path: str):
    cap = cv2.VideoCapture(path)
    if not cap.isOpened():
        return None, {}
    fps = cap.get(cv2.CAP_PROP_FPS) or 25
    n = cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0
    target = int(min(n / 3 if n else 0, fps * 2))
    cap.set(cv2.CAP_PROP_POS_FRAMES, target)
    ok, frame = cap.read()
    if not ok:
        cap.set(cv2.CAP_PROP_POS_FRAMES, 0)
        ok, frame = cap.read()
    info = {"duration": (n / fps) if fps else 0}
    cap.release()
    if not ok:
        return None, info
    return cv2.cvtColor(frame, cv2.COLOR_BGR2RGB), info


def analyze_file(path: str, photo_id: int) -> tuple[dict, np.ndarray | None]:
    """Legge metadati, crea miniatura, calcola qualità di base.
    Restituisce (campi per il DB, immagine RGB ridotta per l'AI)."""
    p = Path(path)
    st = os.stat(path)
    rec = {"size": st.st_size, "mtime": st.st_mtime}
    rgb = None
    is_video = p.suffix.lower() in VIDEO_EXT
    exif = {}
    if is_video:
        rgb, _ = video_frame(path)
        rec["sha1"] = file_sha1(path, limit=8 << 20) + f"-{st.st_size}"
    else:
        rec["sha1"] = file_sha1(path)
        with Image.open(path) as raw:
            exif = read_exif(raw)
            rec["width"], rec["height"] = raw.size
            try:
                o = raw.getexif().get(274, 1)
            except Exception:
                o = 1
            try:
                raw.draft("RGB", (1600, 1600))  # JPEG: decodifica veloce ridotta
            except Exception:
                pass
            im = ImageOps.exif_transpose(raw)
            im = im.convert("RGB")
            im.thumbnail((1600, 1600), Image.LANCZOS)
            rgb = np.asarray(im)
            if o in (5, 6, 7, 8):
                rec["width"], rec["height"] = rec["height"], rec["width"]
    taken = exif.get("taken") or date_from_filename(p.name)
    if not taken:
        taken = datetime.fromtimestamp(st.st_mtime)
        rec["date_guess"] = True
    rec["taken"] = taken.strftime("%Y-%m-%d %H:%M:%S")
    rec["year"], rec["month"], rec["day"] = taken.year, taken.month, taken.day
    for k in ("camera", "lat", "lon"):
        if k in exif:
            rec[k] = exif[k]
    if rgb is not None:
        if is_video:
            rec["height"], rec["width"] = rgb.shape[:2]
        t = Image.fromarray(rgb)
        t.thumbnail((THUMB_SIZE, THUMB_SIZE), Image.LANCZOS)
        if is_video:  # simbolo play
            from PIL import ImageDraw
            d = ImageDraw.Draw(t, "RGBA")
            cx, cy, r = t.width // 2, t.height // 2, max(14, min(t.size) // 6)
            d.ellipse([cx - r, cy - r, cx + r, cy + r], fill=(0, 0, 0, 140))
            d.polygon([(cx - r // 3, cy - r // 2), (cx - r // 3, cy + r // 2), (cx + r // 2, cy)], fill=(255, 255, 255, 230))
        t.save(thumb_path(photo_id), "JPEG", quality=85)
        rec["sharp"], rec["exposure"] = basic_quality(rgb)
        rec["phash"] = phash(cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY))
    return rec, rgb
