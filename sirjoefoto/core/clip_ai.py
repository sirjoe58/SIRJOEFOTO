"""CLIP locale (ONNX): generi automatici, ricerca a parole, valutazione estetica, sorrisi."""
import json
import re
import threading

import cv2
import numpy as np

from .config import models_dir
from .onnx_util import session

MEAN = np.array([0.48145466, 0.4578275, 0.40821073], dtype=np.float32)
STD = np.array([0.26862954, 0.26130258, 0.27577711], dtype=np.float32)

AESTHETIC_POS = ["a beautiful, well composed, high quality photograph",
                 "a stunning professional photo"]
AESTHETIC_NEG = ["a blurry, badly framed, low quality photo",
                 "an ugly, dark, out of focus snapshot"]
SMILE_POS = ["a close-up photo of a smiling person", "a happy face laughing"]
SMILE_NEG = ["a close-up photo of a person with a serious neutral face", "a sad face"]


def clip_available() -> bool:
    d = models_dir() / "clip"
    return all((d / f).exists() for f in ("vision.onnx", "text.onnx", "tokenizer.json"))


def _norm(v):
    n = np.linalg.norm(v, axis=-1, keepdims=True)
    n[n == 0] = 1
    return v / n


class ClipEngine:
    _lock = threading.Lock()

    def __init__(self):
        d = models_dir() / "clip"
        self.vis = session(d / "vision.onnx")
        self.txt = session(d / "text.onnx")
        from tokenizers import Tokenizer
        self.tok = Tokenizer.from_file(str(d / "tokenizer.json"))
        cfg = d / "info.json"
        self.size = 224
        if cfg.exists():
            try:
                self.size = int(json.loads(cfg.read_text()).get("size", 224))
            except Exception:
                pass
        self.vis_inputs = {i.name: i for i in self.vis.get_inputs()}
        self.txt_inputs = {i.name: i for i in self.txt.get_inputs()}
        self._text_cache = {}
        a = self.encode_text(AESTHETIC_POS + AESTHETIC_NEG)
        self.aes_pos = _norm(a[:2].mean(0))
        self.aes_neg = _norm(a[2:].mean(0))
        s = self.encode_text(SMILE_POS + SMILE_NEG)
        self.smile_pos = _norm(s[:2].mean(0))
        self.smile_neg = _norm(s[2:].mean(0))

    # ---------- immagini ----------
    def _prep(self, rgb):
        h, w = rgb.shape[:2]
        S = self.size
        sc = S / min(h, w)
        img = cv2.resize(rgb, (max(S, round(w * sc)), max(S, round(h * sc))), interpolation=cv2.INTER_CUBIC)
        h, w = img.shape[:2]
        y, x = (h - S) // 2, (w - S) // 2
        img = img[y:y + S, x:x + S].astype(np.float32) / 255.0
        img = (img - MEAN) / STD
        return img.transpose(2, 0, 1)

    @staticmethod
    def _pick_output(outs, dim=512):
        for o in outs:
            if o.ndim == 2:
                return o
        o = outs[0]
        return o[:, 0, :] if o.ndim == 3 else o

    def encode_images(self, rgbs):
        batch = np.stack([self._prep(r) for r in rgbs]).astype(np.float32)
        name = list(self.vis_inputs)[0]
        with self._lock:
            outs = self.vis.run(None, {name: batch})
        return _norm(self._pick_output(outs).astype(np.float32))

    # ---------- testo ----------
    def encode_text(self, texts):
        need = [t for t in texts if t not in self._text_cache]
        if need:
            encs = self.tok.encode_batch(need)
            L = 77
            ids = np.zeros((len(need), L), dtype=np.int64)
            mask = np.zeros((len(need), L), dtype=np.int64)
            pad_id = self.tok.token_to_id("<|endoftext|>") or 49407
            ids[:] = pad_id
            for i, e in enumerate(encs):
                t = e.ids[:L]
                if len(e.ids) > L:
                    t[-1] = pad_id
                ids[i, :len(t)] = t
                mask[i, :len(t)] = 1
            feed = {}
            for n, inp in self.txt_inputs.items():
                if "mask" in n:
                    feed[n] = mask
                elif "position" in n:
                    feed[n] = np.tile(np.arange(L, dtype=np.int64), (len(need), 1))
                else:
                    feed[n] = ids
                if inp.type == "tensor(int32)":
                    feed[n] = feed[n].astype(np.int32)
            with self._lock:
                outs = self.txt.run(None, feed)
            out = None
            for o in outs:
                if o.ndim == 2:
                    out = o
                    break
            if out is None:  # stato nascosto: prendo il token di fine
                hs = outs[0]
                eos = np.array([min(len(e.ids), L) - 1 for e in encs])
                out = hs[np.arange(len(need)), eos]
            out = _norm(out.astype(np.float32))
            for t, v in zip(need, out):
                self._text_cache[t] = v
        return np.stack([self._text_cache[t] for t in texts])

    # ---------- generi ----------
    def genre_vectors(self, prompts):
        """Un vettore per genere: media delle sue frasi (separate da |) con più modelli di frase."""
        from .genres import TEMPLATES
        out = []
        for pr in prompts:
            phrases = [x.strip() for x in (pr or "").split("|") if x.strip()]
            phrases = [re.sub(r"^(a photo of|a picture of)\s+", "", x, flags=re.I).rstrip(".") for x in phrases] or ["something"]
            texts = [t.format(x) for x in phrases for t in TEMPLATES]
            out.append(_norm(self.encode_text(texts).mean(0)))
        return np.stack(out)

    def background_vector(self):
        from .genres import BACKGROUND
        return _norm(self.encode_text(BACKGROUND).mean(0))

    # ---------- valutazioni ----------
    def aesthetic(self, emb):
        a = float(emb @ self.aes_pos) * 100
        b = float(emb @ self.aes_neg) * 100
        return float(1 / (1 + np.exp(-(a - b) / 2)))

    def smile(self, face_rgb):
        e = self.encode_images([face_rgb])[0]
        a = float(e @ self.smile_pos) * 100
        b = float(e @ self.smile_neg) * 100
        return float(1 / (1 + np.exp(-(a - b) / 2)))


def classify(emb_matrix, genre_vecs, names=None, bg_vec=None, top=2):
    """Generi per ogni foto: [(indice, probabilità)].
    Confronta i generi tra loro e con un «sfondo» generico: se la foto non somiglia
    chiaramente a nessun genere non ne riceve; al massimo 2 generi per foto."""
    from .genres import STRICT, FIRST_MIN, SECOND_MIN
    V = genre_vecs if bg_vec is None else np.vstack([genre_vecs, bg_vec[None]])
    logits = emb_matrix @ V.T * 100
    logits -= logits.max(1, keepdims=True)
    p = np.exp(logits)
    p /= p.sum(1, keepdims=True)
    ng = len(genre_vecs)
    res = []
    for row in p:
        order = np.argsort(-row)
        sel = []
        for k in order[:top]:
            if k >= ng:
                break  # vince lo sfondo: nessun altro genere
            name = names[k] if names else ""
            need = max(FIRST_MIN if not sel else SECOND_MIN, STRICT.get(name, 0))
            if row[k] >= need and (not sel or row[k] >= 0.5 * row[order[0]]):
                sel.append((int(k), float(row[k])))
            else:
                break
        res.append(sel)
    return res
