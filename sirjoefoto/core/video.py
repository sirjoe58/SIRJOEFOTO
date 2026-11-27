"""Analisi dei video: data e GPS dai metadati, fotogrammi campione, qualità e stabilità."""
import os
import re
import struct
from datetime import datetime, timezone

import cv2
import numpy as np
from PIL import Image, ImageDraw

from .config import THUMB_SIZE
from . import metadata as md

MP4_EXT = {".mp4", ".mov", ".m4v", ".3gp"}


# ------------------------------------------------------------------ metadati MP4/MOV
def _read_moov(path, limit=60 << 20):
    try:
        with open(path, "rb") as f:
            size_file = os.fstat(f.fileno()).st_size
            pos = 0
            while pos < size_file:
                f.seek(pos)
                hdr = f.read(8)
                if len(hdr) < 8:
                    return None
                size, typ = struct.unpack(">I4s", hdr)
                head = 8
                if size == 1:
                    size = struct.unpack(">Q", f.read(8))[0]
                    head = 16
                elif size == 0:
                    size = size_file - pos
                if size < head:
                    return None
                if typ == b"moov":
                    return f.read(min(size - head, limit))
                pos += size
    except OSError:
        return None
    return None


def _mvhd_time(moov: bytes):
    i = moov.find(b"mvhd")
    if i < 0:
        return None
    try:
        ver = moov[i + 4]
        if ver == 1:
            secs = struct.unpack(">Q", moov[i + 8:i + 16])[0]
        else:
            secs = struct.unpack(">I", moov[i + 8:i + 12])[0]
        if secs < 100_000_000:  # data non impostata
            return None
        ts = secs - 2082844800  # dal 1904 al 1970
        if ts <= 0:
            return None
        # salvata in UTC: la porto all'ora locale del PC
        return datetime.fromtimestamp(ts, tz=timezone.utc).astimezone().replace(tzinfo=None)
    except Exception:
        return None


def mp4_metadata(path) -> dict:
    out = {}
    moov = _read_moov(path)
    if not moov:
        return out
    # data di creazione con fuso (iPhone) o dall'intestazione mvhd
    m = re.search(rb"(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2}):(\d{2})[+-]\d{2}:?\d{2}", moov)
    if m:
        try:
            out["taken"] = datetime(*[int(x) for x in m.groups()])
        except ValueError:
            pass
    if "taken" not in out:
        t = _mvhd_time(moov)
        if t and 1990 < t.year <= datetime.now().year + 1:
            out["taken"] = t
    # posizione ISO 6709, es. +43.6167+010.3833/
    m = re.search(rb"([+-]\d{1,2}\.\d{2,})([+-]\d{1,3}\.\d{2,})", moov)
    if m:
        lat, lon = float(m.group(1)), float(m.group(2))
        if (abs(lat) > 0.001 or abs(lon) > 0.001) and abs(lat) <= 90 and abs(lon) <= 180:
            out["lat"], out["lon"] = lat, lon
    mk = re.search(rb"com\.apple\.quicktime\.model.{0,40}?data.{8}([\x20-\x7e]{2,40})", moov, re.S)
    if mk:
        out["camera"] = mk.group(1).decode("ascii", "ignore").strip()
    return out


# ------------------------------------------------------------------ fotogrammi
def sample_frames(path, max_frames=12, max_side=1280):
    """Restituisce (lista di (secondi, rgb, spostamento), durata, fps)."""
    cap = cv2.VideoCapture(path)
    if not cap.isOpened():
        return [], 0.0, 0.0
    fps = cap.get(cv2.CAP_PROP_FPS) or 25.0
    n = cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0
    dur = n / fps if fps and n else 0.0
    k = int(np.clip(dur / 4, 3, max_frames)) if dur else 3
    times = [dur * (i + 0.5) / k for i in range(k)] if dur else [0.0, 1.0, 2.0]
    out = []
    for t in times:
        cap.set(cv2.CAP_PROP_POS_MSEC, t * 1000)
        ok, a = cap.read()
        if not ok:
            continue
        # fotogramma poco dopo per stimare il tremolio
        shift = None
        for _ in range(2):
            cap.grab()
        ok2, b = cap.read()
        h, w = a.shape[:2]
        sc = min(1.0, max_side / max(h, w))
        if sc < 1:
            a = cv2.resize(a, (int(w * sc), int(h * sc)), interpolation=cv2.INTER_AREA)
        if ok2:
            ga = cv2.cvtColor(cv2.resize(a, (320, int(320 * a.shape[0] / a.shape[1]))), cv2.COLOR_BGR2GRAY).astype(np.float32)
            gb = cv2.cvtColor(cv2.resize(b, (ga.shape[1], ga.shape[0])), cv2.COLOR_BGR2GRAY).astype(np.float32)
            try:
                (dx, dy), _ = cv2.phaseCorrelate(ga, gb)
                shift = float(np.hypot(dx, dy) / ga.shape[1])
            except Exception:
                shift = None
        out.append((float(t), cv2.cvtColor(a, cv2.COLOR_BGR2RGB), shift))
    cap.release()
    return out, float(dur), float(fps)


def frame_at(path, t, max_side=2560):
    cap = cv2.VideoCapture(path)
    if not cap.isOpened():
        return None
    cap.set(cv2.CAP_PROP_POS_MSEC, max(0.0, t) * 1000)
    ok, f = cap.read()
    cap.release()
    if not ok:
        return None
    h, w = f.shape[:2]
    sc = min(1.0, max_side / max(h, w))
    if sc < 1:
        f = cv2.resize(f, (int(w * sc), int(h * sc)), interpolation=cv2.INTER_AREA)
    return cv2.cvtColor(f, cv2.COLOR_BGR2RGB)


def best_frames(frames, n=1):
    scored = []
    for t, rgb, shift in frames:
        s, e = md.basic_quality(rgb)
        scored.append((s * 0.6 + e * 0.4, t, rgb, s, e))
    scored.sort(key=lambda x: -x[0])
    return scored[:n], scored


def fmt_duration(sec):
    if not sec:
        return ""
    sec = int(round(sec))
    h, r = divmod(sec, 3600)
    m, s = divmod(r, 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"


def make_thumb(rgb, photo_id, duration):
    t = Image.fromarray(rgb)
    t.thumbnail((THUMB_SIZE, THUMB_SIZE), Image.LANCZOS)
    d = ImageDraw.Draw(t, "RGBA")
    cx, cy, r = t.width // 2, t.height // 2, max(14, min(t.size) // 7)
    d.ellipse([cx - r, cy - r, cx + r, cy + r], fill=(0, 0, 0, 120))
    d.polygon([(cx - r // 3, cy - r // 2), (cx - r // 3, cy + r // 2), (cx + r // 2, cy)], fill=(255, 255, 255, 230))
    txt = fmt_duration(duration)
    if txt:
        tw = 8 * len(txt) + 10
        d.rounded_rectangle([t.width - tw - 6, t.height - 24, t.width - 6, t.height - 6], radius=5, fill=(0, 0, 0, 160))
        d.text((t.width - tw, t.height - 22), txt, fill=(255, 255, 255, 240))
    t.save(md.thumb_path(photo_id), "JPEG", quality=85)


def analyze_video(path, photo_id):
    """Campi per il DB e fotogrammi campione [(t, rgb)]."""
    st = os.stat(path)
    rec = {"size": st.st_size, "mtime": st.st_mtime,
           "sha1": md.file_sha1(path, limit=8 << 20) + f"-{st.st_size}"}
    meta = mp4_metadata(path) if os.path.splitext(path)[1].lower() in MP4_EXT else {}
    frames, dur, fps = sample_frames(path)
    taken = meta.get("taken") or md.date_from_filename(os.path.basename(path)) or datetime.fromtimestamp(st.st_mtime)
    rec["taken"] = taken.strftime("%Y-%m-%d %H:%M:%S")
    rec["year"], rec["month"], rec["day"] = taken.year, taken.month, taken.day
    for k in ("lat", "lon", "camera"):
        if k in meta:
            rec[k] = meta[k]
    rec["duration"] = dur
    if frames:
        top, scored = best_frames(frames, 1)
        _, t_best, rgb_best, _, _ = top[0]
        rec["height"], rec["width"] = rgb_best.shape[:2]
        cap = cv2.VideoCapture(path)
        W = cap.get(cv2.CAP_PROP_FRAME_WIDTH)
        H = cap.get(cv2.CAP_PROP_FRAME_HEIGHT)
        cap.release()
        if W and H:
            rec["width"], rec["height"] = int(W), int(H)
        make_thumb(rgb_best, photo_id, dur)
        rec["sharp"] = float(np.mean([x[3] for x in scored]))
        rec["exposure"] = float(np.mean([x[4] for x in scored]))
        shifts = [s for _, _, s in frames if s is not None]
        # tremolio: spostamento medio tra fotogrammi vicini (0 = fermo, 1 = molto mosso)
        rec["shake"] = float(np.clip(np.median(shifts) / 0.03, 0, 1)) if shifts else None
        rec["phash"] = md.phash(cv2.cvtColor(rgb_best, cv2.COLOR_RGB2GRAY))
        rec["thumb_t"] = t_best
    return rec, [(t, rgb) for t, rgb, _ in frames]


def save_frame(path, t, taken_str, target_dir=None, rgb=None):
    """Salva un fotogramma come foto JPEG, con la data dello scatto (data video + secondi)."""
    from datetime import timedelta
    from pathlib import Path
    from .tools import unique_path
    rgb = rgb if rgb is not None else frame_at(path, t, max_side=10000)
    if rgb is None:
        return None
    src = Path(path)
    d = Path(target_dir) if target_dir else src.parent / f"{src.stem} - fotogrammi"
    d.mkdir(parents=True, exist_ok=True)
    m, s = divmod(int(t), 60)
    out = unique_path(d / f"{src.stem}_{m:02d}m{s:02d}s.jpg")
    im = Image.fromarray(rgb)
    exif = Image.Exif()
    try:
        when = datetime.strptime(taken_str, "%Y-%m-%d %H:%M:%S") + timedelta(seconds=t)
        stamp = when.strftime("%Y:%m:%d %H:%M:%S")
        exif[306] = stamp
        exif.get_ifd(0x8769)[36867] = stamp
    except Exception:
        pass
    exif[305] = "SirJoe Foto (fotogramma da video)"
    im.save(out, "JPEG", quality=95, exif=exif.tobytes())
    return out


def extract_best_frames(path, taken_str, n=5, min_gap=2.0, progress=None):
    """Sceglie i fotogrammi più nitidi e ben esposti, distanziati tra loro, e li salva come foto."""
    frames, dur, _ = sample_frames(path, max_frames=max(12, n * 5), max_side=10000)
    _, scored = best_frames(frames, 1)
    chosen = []
    for sc, t, rgb, s, e in scored:
        if s < 0.3:
            continue
        if all(abs(t - c[1]) >= min_gap for c in chosen):
            chosen.append((sc, t, rgb))
        if len(chosen) >= n:
            break
    chosen.sort(key=lambda c: c[1])
    out = []
    for i, (_, t, rgb) in enumerate(chosen, 1):
        if progress:
            progress(f"Salvo il fotogramma {i} di {len(chosen)}", i, len(chosen))
        p = save_frame(path, t, taken_str, rgb=rgb)
        if p:
            out.append(p)
    return out
