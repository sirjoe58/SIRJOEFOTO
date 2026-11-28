"""Scansione delle cartelle e analisi completa delle foto."""
import os
import time
import traceback
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path

import numpy as np

from .config import ALL_EXT, VIDEO_EXT, data_dir
from .db import DB, ST_META, ST_FACES, ST_CLIP
from . import metadata as md
from .genres import DEFAULT_GENRES, GENRES_VERSION, PERSON_GENRES

MONTHS = ["", "gen", "feb", "mar", "apr", "mag", "giu", "lug", "ago", "set", "ott", "nov", "dic"]
SKIP_DIRS = {"_da_eliminare", "$recycle.bin", "system volume information", ".thumbnails", "@eadir", ".trash", "thumbs", ".git"}


def ensure_genres(db: DB):
    if db.val("SELECT COUNT(*) FROM genres") == 0:
        db.exmany("INSERT OR IGNORE INTO genres(name,prompt,builtin) VALUES(?,?,1)", DEFAULT_GENRES)
        db.set("genres_v", GENRES_VERSION)


class Pipeline:
    def __init__(self, db: DB, progress=None, cancelled=lambda: False, log=None):
        self.db = db
        self.progress = progress or (lambda *a: None)
        self.cancelled = cancelled
        self.log = log or (lambda m: None)
        self._faces = None
        self._clip = None

    # ------------------------------------------------------------------ scoperta file
    def discover(self):
        db = self.db
        folders = db.q("SELECT id, path FROM folders WHERE enabled=1")
        known = {r["path"]: (r["id"], r["size"], r["mtime"]) for r in db.q("SELECT id,path,size,mtime FROM photos")}
        seen = set()
        new_rows, changed = [], []
        for f in folders:
            root = f["path"]
            if not os.path.isdir(root):
                self.log(f"Cartella non raggiungibile: {root}")
                # non segno mancanti le foto di una cartella offline (es. NAS spento)
                seen.update(p for p in known if p.startswith(root))
                continue
            self.progress(f"Cerco foto in {root}…", 0, 0)
            for dirpath, dirnames, filenames in os.walk(root):
                if self.cancelled():
                    return 0
                dirnames[:] = [d for d in dirnames if d.lower() not in SKIP_DIRS and not d.startswith(".")]
                for fn in filenames:
                    ext = os.path.splitext(fn)[1].lower()
                    if ext not in ALL_EXT:
                        continue
                    p = os.path.join(dirpath, fn)
                    seen.add(p)
                    try:
                        st = os.stat(p)
                    except OSError:
                        continue
                    if ext not in VIDEO_EXT and st.st_size < 15_000:
                        continue  # icone e immagini minuscole
                    k = known.get(p)
                    if k is None:
                        new_rows.append((p, f["id"], fn, ext, int(ext in VIDEO_EXT), st.st_size, st.st_mtime))
                    elif k[1] != st.st_size or abs((k[2] or 0) - st.st_mtime) > 2:
                        changed.append(k[0])
        if new_rows:
            db.exmany("INSERT OR IGNORE INTO photos(path,folder_id,filename,ext,is_video,size,mtime,stage) "
                      "VALUES(?,?,?,?,?,?,?,0)", new_rows)
        if changed:
            db.exmany("UPDATE photos SET stage=0 WHERE id=?", [(i,) for i in changed])
        missing = [(v[0],) for p, v in known.items() if p not in seen]
        db.exmany("UPDATE photos SET missing=1 WHERE id=?", missing)
        db.exmany("UPDATE photos SET missing=0 WHERE path=?", [(p,) for p in seen if p in known])
        # cartelle rimosse dal catalogo
        db.ex("UPDATE photos SET missing=1 WHERE folder_id NOT IN (SELECT id FROM folders WHERE enabled=1)")
        self.log(f"Nuove: {len(new_rows)}, modificate: {len(changed)}, non trovate: {len(missing)}")
        return len(new_rows) + len(changed)

    # ------------------------------------------------------------------ analisi
    def _engines(self):
        from .faces import faces_available, FaceEngine
        from .clip_ai import clip_available, ClipEngine
        if self._faces is None and faces_available() and self.db.getb("use_faces", True):
            try:
                self._faces = FaceEngine()
            except Exception as e:
                self.log(f"Modello volti non caricato: {e}")
                self._faces = False
        if self._clip is None and clip_available():
            try:
                self._clip = ClipEngine()
            except Exception as e:
                self.log(f"Modello immagini non caricato: {e}")
                self._clip = False
        return self._faces or None, self._clip or None

    def analyze(self):
        db = self.db
        ensure_genres(db)
        faces, clip = self._engines()
        want = ST_META | (ST_FACES if faces else 0) | (ST_CLIP if clip else 0)
        rows = db.q("SELECT id, path, stage, is_video FROM photos WHERE missing=0 AND (stage & ?) != ? ORDER BY taken DESC, id",
                    (want, want))
        if clip and db.get("genres_v") != str(GENRES_VERSION):
            self.upgrade_genres()
        total = len(rows)
        if not total:
            return 0
        genres, gvecs = self._genre_model(clip)
        t0 = time.time()
        for i, r in enumerate(rows):
            if self.cancelled():
                break
            eta = ""
            if i > 3:
                rem = (time.time() - t0) / i * (total - i)
                eta = f" – circa {int(rem // 60)} min" if rem > 90 else f" – circa {int(rem)} s"
            self.progress(f"Analizzo foto {i + 1} di {total}{eta}", i, total)
            try:
                self._analyze_one(r, faces, clip, genres, gvecs)
            except Exception as e:
                db.ex("UPDATE photos SET stage=stage|1, error=? WHERE id=?", (str(e)[:300], r["id"]))
                self.log(f"Errore su {r['path']}: {e}")
        return total

    def _analyze_video(self, r, faces, clip, genres, gvecs):
        from . import video as vd
        db = self.db
        pid, path, stage = r["id"], r["path"], r["stage"]
        frames = None
        if not stage & ST_META:
            rec, frames = vd.analyze_video(path, pid)
            cols = ", ".join(f"{k}=?" for k in rec)
            db.ex(f"UPDATE photos SET {cols}, stage=stage|1, error=NULL WHERE id=?", (*rec.values(), pid))
        need_faces = faces and not stage & ST_FACES
        need_clip = clip and not stage & ST_CLIP
        if not (need_faces or need_clip):
            return
        if frames is None:
            frames = [(t, rgb) for t, rgb, _ in vd.sample_frames(path)[0]]
        if not frames:
            db.ex("UPDATE photos SET stage=stage|?|? WHERE id=?", (ST_FACES if faces else 0, ST_CLIP if clip else 0, pid))
            return
        if need_faces:
            db.ex("DELETE FROM faces WHERE photo_id=? AND confirmed=0", (pid,))
            if not db.val("SELECT COUNT(*) FROM faces WHERE photo_id=?", (pid,)):
                from .faces import ear_to_open
                found = []
                for t, rgb in frames[:10]:
                    for f in faces.analyze(rgb):
                        found.append((t, rgb, f))
                # la stessa persona compare in più fotogrammi: tengo il volto migliore
                found.sort(key=lambda c: -(c[2]["score"] * (c[2]["box"][2] - c[2]["box"][0])))
                kept = []
                for t, rgb, f in found:
                    if any(float(k[2]["emb"] @ f["emb"]) > 0.5 for k in kept):
                        continue
                    kept.append((t, rgb, f))
                rows = []
                for t, rgb, f in kept:
                    h, w = rgb.shape[:2]
                    x1, y1, x2, y2 = f["box"]
                    smile = None
                    if clip:
                        pad = int((x2 - x1) * 0.25)
                        crop = rgb[max(0, int(y1) - pad):int(y2) + pad, max(0, int(x1) - pad):int(x2) + pad]
                        if crop.size:
                            smile = clip.smile(crop)
                    rows.append((pid, x1 / w, y1 / h, (x2 - x1) / w, (y2 - y1) / h, f["score"],
                                 f["emb"].tobytes(), ear_to_open(f["ear"]), smile, t))
                if rows:
                    db.exmany("INSERT INTO faces(photo_id,x,y,w,h,score,emb,eyes_open,smile,t) VALUES(?,?,?,?,?,?,?,?,?,?)", rows)
            fc = db.q("SELECT smile FROM faces WHERE photo_id=? AND ignored=0", (pid,))
            sm = [x["smile"] for x in fc if x["smile"] is not None]
            db.ex("UPDATE photos SET face_count=?, eyes=NULL, smile=?, stage=stage|2 WHERE id=?",
                  (len(fc), (float(np.mean(sm)) if sm else None), pid))
        if need_clip:
            embs = clip.encode_images([rgb for _, rgb in frames])
            db.ex("DELETE FROM video_frames WHERE photo_id=?", (pid,))
            db.exmany("INSERT OR REPLACE INTO video_frames(photo_id,t,clip) VALUES(?,?,?)",
                      [(pid, t, e.astype(np.float16).tobytes()) for (t, _), e in zip(frames, embs)])
            mean = md_norm(embs.mean(0))
            aes_all = sorted((clip.aesthetic(e) for e in embs), reverse=True)
            aes = float(np.mean(aes_all[:max(1, len(aes_all) // 2)]))
            db.ex("UPDATE photos SET clip=?, aesthetic=?, stage=stage|4 WHERE id=?", (mean.astype(np.float16).tobytes(), aes, pid))
            if gvecs is not None:
                from .clip_ai import classify
                sel = classify(mean[None], *gvecs)[0]
                db.ex("DELETE FROM photo_genres WHERE photo_id=? AND manual=0", (pid,))
                db.exmany("INSERT OR IGNORE INTO photo_genres(photo_id,genre_id,score) VALUES(?,?,?)",
                          [(pid, genres[gi]["id"], p) for gi, p in sel])

    def _analyze_one(self, r, faces, clip, genres, gvecs):
        if r["is_video"]:
            return self._analyze_video(r, faces, clip, genres, gvecs)
        db = self.db
        pid, path, stage = r["id"], r["path"], r["stage"]
        rgb = None
        if not stage & ST_META:
            rec, rgb = md.analyze_file(path, pid)
            rec.pop("date_guess", None)
            cols = ", ".join(f"{k}=?" for k in rec)
            db.ex(f"UPDATE photos SET {cols}, stage=stage|1, error=NULL WHERE id=?", (*rec.values(), pid))
        need_faces = faces and not stage & ST_FACES and not r["is_video"]
        need_clip = clip and not stage & ST_CLIP
        if faces and r["is_video"] and not stage & ST_FACES:
            db.ex("UPDATE photos SET stage=stage|2 WHERE id=?", (pid,))
        if (need_faces or need_clip) and rgb is None:
            if r["is_video"]:
                rgb, _ = md.video_frame(path)
            else:
                im = md.open_image(path)
                im.thumbnail((1600, 1600))
                rgb = np.asarray(im)
        if rgb is None:
            db.ex("UPDATE photos SET stage=stage|?|? WHERE id=?", (ST_FACES if faces else 0, ST_CLIP if clip else 0, pid))
            return
        h, w = rgb.shape[:2]
        if need_faces:
            # mantengo i nomi già confermati se rianalizzo
            db.ex("DELETE FROM faces WHERE photo_id=? AND confirmed=0", (pid,))
            if not db.val("SELECT COUNT(*) FROM faces WHERE photo_id=?", (pid,)):
                from .faces import ear_to_open
                found = faces.analyze(rgb)
                rows = []
                for f in found:
                    x1, y1, x2, y2 = f["box"]
                    smile = None
                    if clip:
                        pad = int((x2 - x1) * 0.25)
                        crop = rgb[max(0, int(y1) - pad):int(y2) + pad, max(0, int(x1) - pad):int(x2) + pad]
                        if crop.size:
                            smile = clip.smile(crop)
                    rows.append((pid, x1 / w, y1 / h, (x2 - x1) / w, (y2 - y1) / h, f["score"],
                                 f["emb"].tobytes(), ear_to_open(f["ear"]), smile))
                if rows:
                    db.exmany("INSERT INTO faces(photo_id,x,y,w,h,score,emb,eyes_open,smile) VALUES(?,?,?,?,?,?,?,?,?)", rows)
            fc = db.q("SELECT eyes_open, smile FROM faces WHERE photo_id=? AND ignored=0", (pid,))
            eyes = [x["eyes_open"] for x in fc if x["eyes_open"] is not None]
            sm = [x["smile"] for x in fc if x["smile"] is not None]
            db.ex("UPDATE photos SET face_count=?, eyes=?, smile=?, stage=stage|2 WHERE id=?",
                  (len(fc), (min(eyes) if eyes else None), (float(np.mean(sm)) if sm else None), pid))
        if need_clip and not r["is_video"]:
            # sorrisi per i volti trovati prima che il modello immagini fosse installato
            todo = db.q("SELECT id, x, y, w, h FROM faces WHERE photo_id=? AND smile IS NULL AND ignored=0", (pid,))
            for f in todo:
                x1, y1, x2, y2 = f["x"] * w, f["y"] * h, (f["x"] + f["w"]) * w, (f["y"] + f["h"]) * h
                pad = int((x2 - x1) * 0.25)
                crop = rgb[max(0, int(y1) - pad):int(y2) + pad, max(0, int(x1) - pad):int(x2) + pad]
                if crop.size:
                    db.ex("UPDATE faces SET smile=? WHERE id=?", (clip.smile(crop), f["id"]))
            if todo:
                sm = [x[0] for x in db.q("SELECT smile FROM faces WHERE photo_id=? AND ignored=0 AND smile IS NOT NULL", (pid,))]
                if sm:
                    db.ex("UPDATE photos SET smile=? WHERE id=?", (float(np.mean(sm)), pid))
        if need_clip:
            emb = clip.encode_images([rgb])[0]
            aes = clip.aesthetic(emb)
            db.ex("UPDATE photos SET clip=?, aesthetic=?, stage=stage|4 WHERE id=?", (emb.astype(np.float16).tobytes(), aes, pid))
            if gvecs is not None:
                from .clip_ai import classify
                sel = classify(emb[None], *gvecs)[0]
                db.ex("DELETE FROM photo_genres WHERE photo_id=? AND manual=0", (pid,))
                db.exmany("INSERT OR IGNORE INTO photo_genres(photo_id,genre_id,score) VALUES(?,?,?)",
                          [(pid, genres[gi]["id"], p) for gi, p in sel])

    # ------------------------------------------------------------------ dopo l'analisi
    def _genre_model(self, clip):
        """Generi da riconoscere dall'aspetto (esclusi quelli decisi dai volti)."""
        genres = [g for g in self.db.q("SELECT id, name, prompt FROM genres WHERE enabled=1")
                  if g["name"] not in PERSON_GENRES]
        if not clip or not genres:
            return genres, None
        vecs = clip.genre_vectors([g["prompt"] or g["name"] for g in genres])
        return genres, (vecs, [g["name"] for g in genres], clip.background_vector())

    def upgrade_genres(self):
        """Versione 1.2: nuove frasi per i generi predefiniti e nuova classificazione di tutte le foto."""
        db = self.db
        for name, prompt in DEFAULT_GENRES:
            db.ex("UPDATE genres SET prompt=? WHERE name=? AND builtin=1", (prompt, name))
        self.progress("Riclassifico i generi con il nuovo metodo più preciso…", 0, 0)
        self.reclassify_genres()
        self.face_genres()
        db.set("genres_v", GENRES_VERSION)

    def face_genres(self):
        """Ritratto, Selfie e Gruppo di persone decisi dai volti trovati."""
        db = self.db
        g = {r["name"]: r["id"] for r in db.q("SELECT id, name FROM genres WHERE enabled=1")}
        gids = [g[n] for n in PERSON_GENRES if n in g]
        if not gids:
            return
        db.ex(f"DELETE FROM photo_genres WHERE manual=0 AND genre_id IN ({','.join(map(str, gids))})")
        sv = None
        if "Selfie" in g:
            _, clip = self._engines()
            if clip:
                d = dict(DEFAULT_GENRES)
                sv = clip.genre_vectors([d["Selfie"], d["Ritratto"]])
        rows = db.q("SELECT f.photo_id, COUNT(*) n, MAX(f.w*f.h) big, p.clip FROM faces f JOIN photos p ON p.id=f.photo_id "
                    "WHERE f.ignored=0 AND f.w*f.h>=0.0015 AND p.missing=0 GROUP BY f.photo_id")
        ins = []
        for r in rows:
            n, big = r["n"], r["big"] or 0
            if n >= 3 and "Gruppo di persone" in g:
                ins.append((r["photo_id"], g["Gruppo di persone"], 1.0))
            elif 1 <= n <= 2 and big >= 0.02:
                selfie = False
                if sv is not None and big >= 0.06 and r["clip"] is not None:
                    e = np.frombuffer(r["clip"], dtype=np.float16).astype(np.float32)
                    if e.shape[0] == sv.shape[1]:
                        selfie = float(e @ sv[0]) > float(e @ sv[1]) + 0.01
                name = "Selfie" if selfie else "Ritratto"
                if name in g:
                    ins.append((r["photo_id"], g[name], 1.0))
        db.exmany("INSERT OR IGNORE INTO photo_genres(photo_id,genre_id,score,manual) VALUES(?,?,?,0)", ins)

    def reclassify_genres(self):
        """Ricalcola i generi automatici per tutte le foto (dopo aver aggiunto un genere)."""
        _, clip = self._engines()
        if not clip:
            return
        from .clip_ai import classify
        genres, gvecs = self._genre_model(clip)
        if gvecs is None:
            return
        rows = self.db.q("SELECT id, clip FROM photos WHERE clip IS NOT NULL AND missing=0")
        self.db.ex("DELETE FROM photo_genres WHERE manual=0")
        B = 2000
        for s in range(0, len(rows), B):
            chunk = rows[s:s + B]
            M = np.stack([np.frombuffer(r["clip"], dtype=np.float16).astype(np.float32) for r in chunk])
            res = classify(M, *gvecs)
            ins = [(r["id"], genres[gi]["id"], p) for r, sel in zip(chunk, res) for gi, p in sel]
            self.db.exmany("INSERT OR IGNORE INTO photo_genres(photo_id,genre_id,score) VALUES(?,?,?)", ins)

    def assign_places(self):
        from . import geo
        rows = self.db.q("SELECT id, lat, lon FROM photos WHERE lat IS NOT NULL AND place_id IS NULL AND place_manual=0 AND missing=0")
        if not rows:
            return
        self.progress("Riconosco i luoghi dalle coordinate GPS…", 0, 0)
        res = geo.lookup([(r["lat"], r["lon"]) for r in rows])
        cache = {}
        for r, g in zip(rows, res):
            pid = cache.get(g["name"])
            if pid is None:
                self.db.ex("INSERT OR IGNORE INTO places(name,city,region,country,lat,lon) VALUES(?,?,?,?,?,?)",
                           (g["name"], g["city"], g["region"], g["country"], g["lat"], g["lon"]))
                pid = self.db.val("SELECT id FROM places WHERE name=?", (g["name"],))
                cache[g["name"]] = pid
            self.db.con.execute("UPDATE photos SET place_id=? WHERE id=?", (pid, r["id"]))
        self.db.con.commit()

    def cluster_faces(self):
        """Raggruppa i volti: assegna alle persone con nome e crea gruppi per gli sconosciuti."""
        db = self.db
        self.progress("Raggruppo i volti…", 0, 0)
        th_person = db.getf("face_match", 0.42)
        th_cluster = db.getf("face_cluster", 0.48)
        persons = defaultdict(list)
        for r in db.q("SELECT person_id, emb FROM faces WHERE confirmed=1 AND person_id IS NOT NULL AND emb IS NOT NULL"):
            persons[r["person_id"]].append(np.frombuffer(r["emb"], dtype=np.float32))
        pids = list(persons)
        P = np.stack([md_norm(np.mean(persons[p], 0)) for p in pids]) if pids else None
        rows = db.q("SELECT id, emb, rejected_person FROM faces WHERE confirmed=0 AND ignored=0 AND emb IS NOT NULL")
        if not rows:
            return
        E = np.stack([np.frombuffer(r["emb"], dtype=np.float32) for r in rows])
        upd = []
        rest = []
        if P is not None:
            S = E @ P.T
            for i, r in enumerate(rows):
                order = np.argsort(-S[i])
                j = next((j for j in order if pids[j] != r["rejected_person"]), None)
                if j is not None and S[i, j] >= th_person:
                    upd.append((pids[j], None, r["id"]))
                else:
                    rest.append(i)
        else:
            rest = list(range(len(rows)))
        # raggruppamento semplice degli sconosciuti
        cents, members = [], []
        for i in rest:
            e = E[i]
            if cents:
                C = np.stack(cents)
                s = C @ e
                j = int(np.argmax(s))
                if s[j] >= th_cluster:
                    members[j].append(i)
                    n = len(members[j])
                    cents[j] = md_norm(cents[j] * (n - 1) / n + e / n)
                    continue
            cents.append(e.copy())
            members.append([i])
        for cid, mem in enumerate(members):
            for i in mem:
                upd.append((None, cid + 1 if len(mem) >= 2 else None, rows[i]["id"]))
        db.exmany("UPDATE faces SET person_id=?, cluster=? WHERE id=?", upd)

    def find_duplicates(self):
        """Trova copie identiche e foto quasi uguali in TUTTO il catalogo,
        anche se hanno nomi, cartelle, date o dimensioni diverse."""
        db = self.db
        self.progress("Cerco foto doppie e quasi uguali in tutto il catalogo…", 0, 0)
        rows = db.q("SELECT id, sha1, phash, taken, quality, is_video, duration, width, height, sharp, clip "
                    "FROM photos WHERE missing=0 AND phash IS NOT NULL ORDER BY taken")
        n = len(rows)
        parent = list(range(n))

        def find(a):
            while parent[a] != a:
                parent[a] = parent[parent[a]]
                a = parent[a]
            return a

        def union(a, b):
            ra, rb = find(a), find(b)
            if ra != rb:
                parent[max(ra, rb)] = min(ra, rb)
        if n < 2:
            db.exmany("UPDATE photos SET dup_group=NULL, dup_best=1 WHERE id=?", [(r["id"],) for r in rows])
            return
        # 1) copie identiche byte per byte
        by_sha = defaultdict(list)
        for k, r in enumerate(rows):
            if r["sha1"]:
                by_sha[r["sha1"]].append(k)
        for ks in by_sha.values():
            for x in ks[1:]:
                union(ks[0], x)
        th = int(db.getf("dup_threshold", 10))
        times = np.array([datetime.strptime(r["taken"], "%Y-%m-%d %H:%M:%S").timestamp() if r["taken"] else 0 for r in rows])
        H = np.array([int(r["phash"], 16) for r in rows], dtype=np.uint64)
        B = np.unpackbits(H.view(np.uint8).reshape(-1, 8), axis=1).astype(np.float32)
        pc = B.sum(1)
        ar = np.array([(r["width"] or 1) / (r["height"] or 1) for r in rows], dtype=np.float32)
        ar = np.where(ar < 1, 1 / np.maximum(ar, 1e-3), ar)  # stessa forma anche se ruotata
        flat = np.array([(r["sharp"] is not None and r["sharp"] < 0.12) for r in rows])
        E = None
        has_clip = np.array([r["clip"] is not None for r in rows])
        if has_clip.any():
            E = np.zeros((n, 512), dtype=np.float32)
            for k, r in enumerate(rows):
                if r["clip"] is not None:
                    v = np.frombuffer(r["clip"], dtype=np.float16).astype(np.float32)
                    if v.shape[0] == 512:
                        E[k] = v
        step = 256
        for i0 in range(0, n, step):
            if self.cancelled():
                return
            i1 = min(n, i0 + step)
            D = pc[i0:i1, None] + pc[None, :] - 2 * (B[i0:i1] @ B.T)
            ii, jj = np.nonzero(D <= th)
            for a, b in zip(ii + i0, jj):
                if b <= a or flat[a] or flat[b]:
                    continue
                ra, rb = rows[a], rows[b]
                if not _same_kind(ra, rb) or abs(ar[a] - ar[b]) > 0.04 * ar[a]:
                    continue
                ham = D[a - i0, b]
                if E is not None and has_clip[a] and has_clip[b]:
                    sim = float(E[a] @ E[b])
                    ok = (ham <= 4 and sim >= 0.90) or sim >= 0.95
                else:
                    ok = ham <= 4 or abs(times[a] - times[b]) <= 600
                if ok:
                    union(a, b)
        # 2) raffiche: scatti vicini nel tempo quasi identici anche se il soggetto si è mosso
        if E is not None:
            for a in range(n):
                b = a + 1
                while b < n and times[b] - times[a] <= 120:
                    if has_clip[a] and has_clip[b] and _same_kind(rows[a], rows[b]) and float(E[a] @ E[b]) >= 0.97:
                        union(a, b)
                    b += 1
        groups = defaultdict(list)
        for k in range(n):
            groups[find(k)].append(k)
        upd = []
        for g, mem in groups.items():
            if len(mem) == 1:
                upd.append((None, 1, rows[mem[0]]["id"]))
                continue
            # la migliore: buona qualità ma soprattutto a piena risoluzione (non la copia ridotta di WhatsApp)
            maxpx = max((rows[k]["width"] or 0) * (rows[k]["height"] or 0) for k in mem) or 1
            best = max(mem, key=lambda k: ((rows[k]["quality"] or 0)
                                           - 25 * (1 - ((rows[k]["width"] or 0) * (rows[k]["height"] or 0)) / maxpx),
                                           rows[k]["width"] or 0))
            gid = rows[min(mem)]["id"]
            for k in mem:
                upd.append((gid, int(k == best), rows[k]["id"]))
        db.exmany("UPDATE photos SET dup_group=?, dup_best=? WHERE id=?", upd)

    def compute_quality(self):
        db = self.db
        rows = db.q("SELECT id, sharp, exposure, aesthetic, eyes, smile, face_count, is_video, duration, shake FROM photos WHERE missing=0")
        upd = []
        for r in rows:
            sharp = r["sharp"] if r["sharp"] is not None else 0.5
            expo = r["exposure"] if r["exposure"] is not None else 0.5
            aes = r["aesthetic"] if r["aesthetic"] is not None else 0.5
            if r["is_video"]:
                steady = 1 - (r["shake"] if r["shake"] is not None else 0.3)
                dur = float(np.clip(((r["duration"] or 0) - 1) / 4, 0, 1))
                q = 0.28 * sharp + 0.20 * expo + 0.27 * aes + 0.15 * steady + 0.10 * dur
            elif r["face_count"]:
                eyes = r["eyes"] if r["eyes"] is not None else 0.7
                smile = r["smile"] if r["smile"] is not None else 0.5
                q = 0.30 * sharp + 0.18 * expo + 0.27 * aes + 0.15 * eyes + 0.10 * smile
            else:
                q = 0.38 * sharp + 0.22 * expo + 0.40 * aes
            upd.append((round(q * 100, 1), r["id"]))
        db.exmany("UPDATE photos SET quality=? WHERE id=?", upd)

    def mark_best(self):
        th = self.db.getf("best_threshold", 62)
        self.db.ex("UPDATE photos SET best=CASE WHEN quality>=? AND dup_best=1 AND (is_video=0 OR duration>=3) "
                   "AND id NOT IN (SELECT photo_id FROM photo_genres pg JOIN genres g ON g.id=pg.genre_id "
                   "WHERE g.name IN ('Documenti','Screenshot') AND pg.score>0.35) THEN 1 ELSE 0 END", (th,))

    def build_events(self):
        db = self.db
        gap = db.getf("event_gap_hours", 16) * 3600
        rows = db.q("SELECT id, taken, place_id FROM photos WHERE missing=0 AND taken IS NOT NULL ORDER BY taken")
        custom = {(r["start"], r["end"]): r["name"] for r in db.q("SELECT start,end,name FROM events WHERE custom_name=1")}
        db.ex("DELETE FROM events")
        places = {r["id"]: r["city"] or r["name"] for r in db.q("SELECT id, name, city FROM places")}
        cur, last = [], None
        groups = []
        for r in rows:
            t = datetime.strptime(r["taken"], "%Y-%m-%d %H:%M:%S")
            if last is not None and (t - last).total_seconds() > gap:
                groups.append(cur)
                cur = []
            cur.append((r, t))
            last = t
        if cur:
            groups.append(cur)
        upd = []
        for g in groups:
            s, e = g[0][1], g[-1][1]
            pl = Counter(places.get(r["place_id"]) for r, _ in g if r["place_id"])
            where = pl.most_common(1)[0][0] if pl else ""
            if s.date() == e.date():
                when = f"{s.day} {MONTHS[s.month]} {s.year}"
            elif s.month == e.month and s.year == e.year:
                when = f"{s.day}–{e.day} {MONTHS[s.month]} {s.year}"
            else:
                when = f"{s.day} {MONTHS[s.month]} – {e.day} {MONTHS[e.month]} {e.year}"
            key = (s.strftime("%Y-%m-%d %H:%M:%S"), e.strftime("%Y-%m-%d %H:%M:%S"))
            name = custom.get(key) or (f"{where}, {when}" if where else when)
            cur = db.con.execute("INSERT INTO events(name,start,end,count,custom_name) VALUES(?,?,?,?,?)",
                                 (name, key[0], key[1], len(g), int(key in custom)))
            eid = cur.lastrowid
            upd.extend((eid, r["id"]) for r, _ in g)
        db.con.commit()
        db.exmany("UPDATE photos SET event_id=? WHERE id=?", upd)

    def postprocess(self):
        for step in (self.assign_places, self.cluster_faces, self.face_genres, self.compute_quality,
                     self.find_duplicates, self.mark_best, self.build_events):
            if self.cancelled():
                return
            try:
                step()
            except Exception:
                self.log(traceback.format_exc())

    def run(self, discover=True):
        if discover:
            self.discover()
        n = self.analyze()
        self.postprocess()
        self.progress("Catalogo aggiornato", 1, 1)
        return n


def _same_kind(a, b):
    """Foto con foto; video con video solo se di durata simile."""
    if a["is_video"] != b["is_video"]:
        return False
    if a["is_video"]:
        da, db_ = a["duration"] or 0, b["duration"] or 0
        return abs(da - db_) <= max(1.0, 0.05 * max(da, db_))
    return True


def md_norm(v):
    n = np.linalg.norm(v)
    return v / n if n else v
