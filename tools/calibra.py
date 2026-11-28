"""Collaudo dei generi con i modelli veri (gira su GitHub Actions).
Scarica ~2000 foto COCO con le loro didascalie, calcola le impronte CLIP, i volti
e le impronte delle frasi candidate, e salva tutto in results/ per la taratura."""
import concurrent.futures as cf
import io
import json
import os
import random
import sys
import time
import urllib.request
import zipfile
from pathlib import Path

import numpy as np
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from sirjoefoto.core import models  # noqa: E402
from sirjoefoto.core.clip_ai import ClipEngine  # noqa: E402

OUT = Path("results")
OUT.mkdir(exist_ok=True)
CACHE = Path("/tmp/coco")
CACHE.mkdir(exist_ok=True)
N = int(os.environ.get("N_IMAGES", "2000"))


def get(url, tries=3):
    for k in range(tries):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "x"}), timeout=60) as r:
                return r.read()
        except Exception:
            time.sleep(2 + k * 3)
    return None


def main():
    t0 = time.time()
    models.download_clip()
    models.download_faces()
    print("modelli", round(time.time() - t0))
    z = get("http://images.cocodataset.org/annotations/annotations_trainval2017.zip")
    with zipfile.ZipFile(io.BytesIO(z)) as zf:
        cap = json.loads(zf.read("annotations/captions_val2017.json"))
        inst = json.loads(zf.read("annotations/instances_val2017.json"))
    imgs = {i["id"]: i for i in cap["images"]}
    caps = {}
    for a in cap["annotations"]:
        caps.setdefault(a["image_id"], []).append(a["caption"].strip().lower())
    cats = {c["id"]: c["name"] for c in inst["categories"]}
    objs = {}
    for a in inst["annotations"]:
        objs.setdefault(a["image_id"], set()).add(cats[a["category_id"]])
    random.seed(7)
    ids = random.sample(sorted(imgs), N)

    def dl(i):
        p = CACHE / imgs[i]["file_name"]
        if not p.exists():
            b = get(imgs[i]["coco_url"])
            if b:
                p.write_bytes(b)
        return i if p.exists() else None
    with cf.ThreadPoolExecutor(16) as ex:
        ids = [i for i in ex.map(dl, ids) if i]
    print("foto", len(ids), round(time.time() - t0))

    clip = ClipEngine()
    from sirjoefoto.core.faces import FaceEngine
    fe = FaceEngine()
    embs, faces = [], []
    for k in range(0, len(ids), 32):
        batch = [np.asarray(Image.open(CACHE / imgs[i]["file_name"]).convert("RGB")) for i in ids[k:k + 32]]
        embs.append(clip.encode_images(batch))
        for rgb in batch:
            h, w = rgb.shape[:2]
            fl = []
            for f in fe.detect(rgb):
                x1, y1, x2, y2 = f["box"]
                if min(x2 - x1, y2 - y1) >= 20 and f["score"] >= 0.55:
                    fl.append([round((x2 - x1) * (y2 - y1) / (w * h), 5), round(f["score"], 3)])
            faces.append(fl)
    embs = np.concatenate(embs)
    print("impronte", round(time.time() - t0))

    cand = json.loads(Path("tools/prompt_candidates.json").read_text())
    texts = list(cand["background"]) + list(cand["queries"])
    for g, phr in cand["genres"].items():
        for p in phr:
            for t in cand["templates"]:
                texts.append(t.format(p))
    from sirjoefoto.core.genres import DEFAULT_GENRES
    texts += [p for _, p in DEFAULT_GENRES]
    from sirjoefoto.core.clip_ai import AESTHETIC_POS, AESTHETIC_NEG
    texts += AESTHETIC_POS + AESTHETIC_NEG
    texts = list(dict.fromkeys(texts))
    temb = np.concatenate([clip.encode_text(texts[k:k + 64]) for k in range(0, len(texts), 64)])
    np.savez_compressed(OUT / "dati.npz", ids=np.array(ids), img=embs.astype(np.float16),
                        txt=temb.astype(np.float16))
    (OUT / "testi.json").write_text(json.dumps(texts, ensure_ascii=False))
    (OUT / "foto.json").write_text(json.dumps({str(i): {"caps": caps.get(i, []), "objs": sorted(objs.get(i, [])),
                                                        "url": imgs[i]["coco_url"], "w": imgs[i]["width"],
                                                        "h": imgs[i]["height"], "faces": f}
                                               for i, f in zip(ids, faces)}, ensure_ascii=False))
    # controllo veloce: cane contro gatto
    ti = {t: k for k, t in enumerate(texts)}
    d, c = temb[ti["a photo of a dog."]], temb[ti["a photo of a cat."]]
    ok = tot = 0
    for e, i in zip(embs, ids):
        o = objs.get(i, set())
        if ("dog" in o) != ("cat" in o):
            tot += 1
            ok += int(((e @ d) > (e @ c)) == ("dog" in o))
    rep = f"cane/gatto corretti: {ok}/{tot}\ntempo: {round(time.time() - t0)} s\n"
    (OUT / "controllo.txt").write_text(rep)
    print(rep)


if __name__ == "__main__":
    main()
