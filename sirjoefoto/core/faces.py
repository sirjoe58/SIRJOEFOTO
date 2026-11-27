"""Riconoscimento volti locale (modelli InsightFace buffalo_l in formato ONNX)."""
import cv2
import numpy as np

from .config import models_dir
from .onnx_util import session

ARC_DST = np.array([[38.2946, 51.6963], [73.5318, 51.5014], [56.0252, 71.7366],
                    [41.5493, 92.3655], [70.7299, 92.2041]], dtype=np.float32)


def faces_available() -> bool:
    d = models_dir() / "faces"
    return all((d / f).exists() for f in ("det_10g.onnx", "w600k_r50.onnx", "2d106det.onnx"))


class FaceEngine:
    def __init__(self):
        d = models_dir() / "faces"
        self.det = session(d / "det_10g.onnx")
        self.rec = session(d / "w600k_r50.onnx")
        self.lmk = session(d / "2d106det.onnx")
        self.det_in = self.det.get_inputs()[0].name
        self.det_out = [o.name for o in self.det.get_outputs()]
        self.rec_in = self.rec.get_inputs()[0].name
        self.lmk_in = self.lmk.get_inputs()[0].name
        self.input_size = 640
        self.strides = [8, 16, 32]
        self.num_anchors = 2
        self._centers = {}

    # ---------- rilevamento (SCRFD) ----------
    def detect(self, rgb: np.ndarray, thresh=0.5, max_num=40):
        h, w = rgb.shape[:2]
        S = self.input_size
        scale = min(S / w, S / h)
        nw, nh = int(w * scale), int(h * scale)
        img = cv2.resize(rgb, (nw, nh))
        canvas = np.zeros((S, S, 3), dtype=np.uint8)
        canvas[:nh, :nw] = img
        blob = (canvas.astype(np.float32) - 127.5) / 128.0
        blob = blob.transpose(2, 0, 1)[None]
        outs = self.det.run(self.det_out, {self.det_in: blob})
        scores_l, boxes_l, kps_l = [], [], []
        fmc = 3
        for idx, stride in enumerate(self.strides):
            scores = outs[idx].reshape(-1)
            bbox = outs[idx + fmc].reshape(-1, 4) * stride
            kps = outs[idx + fmc * 2].reshape(-1, 10) * stride
            fh, fw = S // stride, S // stride
            key = (fh, fw, stride)
            if key not in self._centers:
                ac = np.stack(np.mgrid[:fh, :fw][::-1], axis=-1).astype(np.float32)
                ac = (ac * stride).reshape(-1, 2)
                ac = np.stack([ac] * self.num_anchors, axis=1).reshape(-1, 2)
                self._centers[key] = ac
            ac = self._centers[key]
            pos = np.where(scores >= thresh)[0]
            if not len(pos):
                continue
            b = np.stack([ac[:, 0] - bbox[:, 0], ac[:, 1] - bbox[:, 1],
                          ac[:, 0] + bbox[:, 2], ac[:, 1] + bbox[:, 3]], axis=-1)
            k = np.zeros_like(kps)
            for i in range(5):
                k[:, 2 * i] = ac[:, 0] + kps[:, 2 * i]
                k[:, 2 * i + 1] = ac[:, 1] + kps[:, 2 * i + 1]
            scores_l.append(scores[pos])
            boxes_l.append(b[pos])
            kps_l.append(k[pos])
        if not scores_l:
            return []
        scores = np.concatenate(scores_l)
        boxes = np.concatenate(boxes_l) / scale
        kpss = np.concatenate(kps_l).reshape(-1, 5, 2) / scale
        keep = self._nms(boxes, scores, 0.4)[:max_num]
        res = []
        for i in keep:
            x1, y1, x2, y2 = boxes[i]
            x1, y1 = max(0, x1), max(0, y1)
            x2, y2 = min(w, x2), min(h, y2)
            if x2 - x1 < 8 or y2 - y1 < 8:
                continue
            res.append({"box": (float(x1), float(y1), float(x2), float(y2)),
                        "score": float(scores[i]), "kps": kpss[i]})
        return res

    @staticmethod
    def _nms(boxes, scores, th):
        x1, y1, x2, y2 = boxes.T
        areas = (x2 - x1 + 1) * (y2 - y1 + 1)
        order = scores.argsort()[::-1]
        keep = []
        while order.size:
            i = order[0]
            keep.append(i)
            xx1 = np.maximum(x1[i], x1[order[1:]])
            yy1 = np.maximum(y1[i], y1[order[1:]])
            xx2 = np.minimum(x2[i], x2[order[1:]])
            yy2 = np.minimum(y2[i], y2[order[1:]])
            inter = np.maximum(0, xx2 - xx1 + 1) * np.maximum(0, yy2 - yy1 + 1)
            ovr = inter / (areas[i] + areas[order[1:]] - inter)
            order = order[np.where(ovr <= th)[0] + 1]
        return keep

    # ---------- impronta del volto (ArcFace) ----------
    def embed(self, rgb, kps):
        M, _ = cv2.estimateAffinePartial2D(kps.astype(np.float32), ARC_DST, method=cv2.LMEDS)
        if M is None:
            return None
        crop = cv2.warpAffine(rgb, M, (112, 112), borderValue=0)
        blob = ((crop.astype(np.float32) - 127.5) / 127.5).transpose(2, 0, 1)[None]
        e = self.rec.run(None, {self.rec_in: blob})[0][0]
        n = np.linalg.norm(e)
        return (e / n).astype(np.float32) if n > 0 else None

    # ---------- occhi aperti (106 punti) ----------
    def eyes_open(self, rgb, box):
        x1, y1, x2, y2 = box
        w, h = x2 - x1, y2 - y1
        cx, cy = (x1 + x2) / 2, (y1 + y2) / 2
        S = 192
        sc = S / (max(w, h) * 1.5)
        M = np.array([[sc, 0, S / 2 - cx * sc], [0, sc, S / 2 - cy * sc]], dtype=np.float32)
        crop = cv2.warpAffine(rgb, M, (S, S), borderValue=0)
        blob = crop.astype(np.float32).transpose(2, 0, 1)[None]
        pred = self.lmk.run(None, {self.lmk_in: blob})[0][0].reshape(-1, 2)
        pred = (pred + 1) * (S // 2)
        IM = cv2.invertAffineTransform(M)
        pts = np.hstack([pred, np.ones((len(pred), 1))]) @ IM.T

        def ear(c1, c2, up, low):
            a, b = pts[c1], pts[c2]
            axis = b - a
            width = np.linalg.norm(axis) + 1e-6
            nrm = np.array([-axis[1], axis[0]]) / width
            u = pts[up].mean(0)
            l = pts[low].mean(0)
            return abs(float(np.dot(u - l, nrm))) / width
        # indici degli occhi nel modello a 106 punti: angoli, palpebra sup., palpebra inf.
        e1 = ear(35, 39, [40, 42], [33, 36])
        e2 = ear(89, 93, [94, 96], [87, 90])
        return float((e1 + e2) / 2), pts

    def analyze(self, rgb, min_size=28):
        out = []
        for f in self.detect(rgb):
            x1, y1, x2, y2 = f["box"]
            if min(x2 - x1, y2 - y1) < min_size or f["score"] < 0.55:
                continue
            emb = self.embed(rgb, f["kps"])
            if emb is None:
                continue
            try:
                ear, _ = self.eyes_open(rgb, f["box"])
            except Exception:
                ear = None
            f["emb"] = emb
            f["ear"] = ear
            out.append(f)
        return out


def ear_to_open(ear):
    """Converte il rapporto altezza/larghezza dell'occhio in 0 (chiuso) – 1 (aperto)."""
    if ear is None:
        return None
    return float(np.clip((ear - 0.07) / (0.17 - 0.07), 0, 1))
