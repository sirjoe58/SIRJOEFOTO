"""Scaricamento dei modelli di intelligenza artificiale (una volta sola)."""
import json
import shutil
import urllib.request
import zipfile
from pathlib import Path

from .config import models_dir

FACES_URLS = ["https://github.com/deepinsight/insightface/releases/download/v0.7/buffalo_l.zip"]
CLIP_FILES = {
    "vision.onnx": ["https://huggingface.co/Qdrant/clip-ViT-B-32-vision/resolve/main/model.onnx"],
    "text.onnx": ["https://huggingface.co/Qdrant/clip-ViT-B-32-text/resolve/main/model.onnx"],
    "tokenizer.json": ["https://huggingface.co/Qdrant/clip-ViT-B-32-text/resolve/main/tokenizer.json"],
}


def _download(urls, dest: Path, progress=None, label=""):
    last = None
    for url in urls:
        try:
            tmp = dest.with_suffix(dest.suffix + ".part")
            req = urllib.request.Request(url, headers={"User-Agent": "SirJoeFoto/1.0"})
            with urllib.request.urlopen(req, timeout=60) as r, open(tmp, "wb") as f:
                total = int(r.headers.get("Content-Length") or 0)
                done = 0
                while True:
                    b = r.read(1 << 20)
                    if not b:
                        break
                    f.write(b)
                    done += len(b)
                    if progress:
                        progress(label, done, total)
            tmp.replace(dest)
            return
        except Exception as e:  # prova il prossimo indirizzo
            last = e
    raise RuntimeError(f"Download non riuscito ({label}): {last}")


def download_faces(progress=None):
    d = models_dir() / "faces"
    d.mkdir(exist_ok=True)
    z = d / "buffalo_l.zip"
    _download(FACES_URLS, z, progress, "Modello volti")
    with zipfile.ZipFile(z) as zf:
        for name in zf.namelist():
            base = Path(name).name
            if base in ("det_10g.onnx", "w600k_r50.onnx", "2d106det.onnx"):
                with zf.open(name) as src, open(d / base, "wb") as dst:
                    shutil.copyfileobj(src, dst)
    z.unlink(missing_ok=True)


def download_clip(progress=None):
    d = models_dir() / "clip"
    d.mkdir(exist_ok=True)
    for fname, urls in CLIP_FILES.items():
        if not (d / fname).exists():
            _download(urls, d / fname, progress, f"Modello immagini ({fname})")
    (d / "info.json").write_text(json.dumps({"size": 224, "name": "clip-ViT-B-32"}))
