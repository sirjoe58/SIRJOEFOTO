"""Database SQLite del catalogo. Le foto originali non vengono mai modificate."""
import sqlite3
import threading
from pathlib import Path

from .config import db_path

SCHEMA = """
CREATE TABLE IF NOT EXISTS folders(
    id INTEGER PRIMARY KEY, path TEXT UNIQUE, enabled INTEGER DEFAULT 1, added TEXT DEFAULT CURRENT_TIMESTAMP);
CREATE TABLE IF NOT EXISTS places(
    id INTEGER PRIMARY KEY, name TEXT UNIQUE, city TEXT, region TEXT, country TEXT, lat REAL, lon REAL);
CREATE TABLE IF NOT EXISTS events(
    id INTEGER PRIMARY KEY, name TEXT, start TEXT, end TEXT, count INTEGER, custom_name INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS photos(
    id INTEGER PRIMARY KEY, path TEXT UNIQUE, folder_id INTEGER, filename TEXT, ext TEXT,
    is_video INTEGER DEFAULT 0, size INTEGER, mtime REAL, sha1 TEXT,
    width INTEGER, height INTEGER, taken TEXT, year INTEGER, month INTEGER, day INTEGER,
    camera TEXT, lat REAL, lon REAL, place_id INTEGER, place_manual INTEGER DEFAULT 0,
    phash TEXT, sharp REAL, exposure REAL, aesthetic REAL, eyes REAL, smile REAL,
    face_count INTEGER DEFAULT 0, quality REAL, best INTEGER DEFAULT 0,
    clip BLOB, stage INTEGER DEFAULT 0, dup_group INTEGER, dup_best INTEGER DEFAULT 1,
    event_id INTEGER, missing INTEGER DEFAULT 0, error TEXT, added TEXT DEFAULT CURRENT_TIMESTAMP);
CREATE INDEX IF NOT EXISTS ix_photos_taken ON photos(taken);
CREATE INDEX IF NOT EXISTS ix_photos_sha ON photos(sha1);
CREATE INDEX IF NOT EXISTS ix_photos_place ON photos(place_id);
CREATE INDEX IF NOT EXISTS ix_photos_event ON photos(event_id);
CREATE INDEX IF NOT EXISTS ix_photos_md ON photos(month, day);
CREATE TABLE IF NOT EXISTS persons(
    id INTEGER PRIMARY KEY, name TEXT UNIQUE, hidden INTEGER DEFAULT 0, cover_face INTEGER);
CREATE TABLE IF NOT EXISTS faces(
    id INTEGER PRIMARY KEY, photo_id INTEGER, x REAL, y REAL, w REAL, h REAL, score REAL,
    emb BLOB, person_id INTEGER, cluster INTEGER, eyes_open REAL, smile REAL,
    confirmed INTEGER DEFAULT 0, rejected_person INTEGER, ignored INTEGER DEFAULT 0);
CREATE INDEX IF NOT EXISTS ix_faces_photo ON faces(photo_id);
CREATE INDEX IF NOT EXISTS ix_faces_person ON faces(person_id);
CREATE TABLE IF NOT EXISTS genres(
    id INTEGER PRIMARY KEY, name TEXT UNIQUE, prompt TEXT, builtin INTEGER DEFAULT 0, enabled INTEGER DEFAULT 1);
CREATE TABLE IF NOT EXISTS photo_genres(
    photo_id INTEGER, genre_id INTEGER, score REAL, manual INTEGER DEFAULT 0,
    PRIMARY KEY(photo_id, genre_id));
CREATE INDEX IF NOT EXISTS ix_pg_genre ON photo_genres(genre_id);
CREATE TABLE IF NOT EXISTS albums(
    id INTEGER PRIMARY KEY, name TEXT UNIQUE, description TEXT, created TEXT DEFAULT CURRENT_TIMESTAMP);
CREATE TABLE IF NOT EXISTS album_photos(
    album_id INTEGER, photo_id INTEGER, pos INTEGER, caption TEXT, PRIMARY KEY(album_id, photo_id));
CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY, value TEXT);
CREATE TABLE IF NOT EXISTS video_frames(
    photo_id INTEGER, t REAL, clip BLOB, PRIMARY KEY(photo_id, t));
"""

# colonne aggiunte nelle versioni successive (tabella, colonna, tipo)
MIGRATIONS = [
    ("photos", "duration", "REAL"),
    ("photos", "shake", "REAL"),
    ("photos", "thumb_t", "REAL"),
    ("faces", "t", "REAL"),
]
SCHEMA_VERSION = 2

# fasi di analisi (bit)
ST_META = 1
ST_FACES = 2
ST_CLIP = 4


class DB:
    _local = threading.local()

    def __init__(self, path: Path | None = None):
        self.path = str(path or db_path())
        con = self.con
        con.executescript(SCHEMA)
        for tab, col, typ in MIGRATIONS:
            cols = {r[1] for r in con.execute(f"PRAGMA table_info({tab})")}
            if col not in cols:
                con.execute(f"ALTER TABLE {tab} ADD COLUMN {col} {typ}")
        ver = con.execute("SELECT value FROM settings WHERE key='schema'").fetchone()
        ver = int(ver[0]) if ver else 1
        if ver < 2:
            # versione 1.1: i video vengono rianalizzati con le nuove funzioni
            con.execute("UPDATE photos SET stage=0 WHERE is_video=1")
        if ver < SCHEMA_VERSION:
            con.execute("INSERT OR REPLACE INTO settings(key,value) VALUES('schema',?)", (str(SCHEMA_VERSION),))
        con.commit()

    @property
    def con(self) -> sqlite3.Connection:
        key = "con_" + self.path
        c = getattr(self._local, key, None)
        if c is None:
            c = sqlite3.connect(self.path, timeout=30)
            c.row_factory = sqlite3.Row
            c.execute("PRAGMA journal_mode=WAL")
            c.execute("PRAGMA synchronous=NORMAL")
            c.execute("PRAGMA foreign_keys=OFF")
            setattr(self._local, key, c)
        return c

    def q(self, sql, args=()):
        return self.con.execute(sql, args).fetchall()

    def one(self, sql, args=()):
        return self.con.execute(sql, args).fetchone()

    def val(self, sql, args=(), default=None):
        r = self.con.execute(sql, args).fetchone()
        return r[0] if r and r[0] is not None else default

    def ex(self, sql, args=()):
        cur = self.con.execute(sql, args)
        self.con.commit()
        return cur

    def exmany(self, sql, rows):
        self.con.executemany(sql, rows)
        self.con.commit()

    # impostazioni
    def get(self, key, default=None):
        v = self.val("SELECT value FROM settings WHERE key=?", (key,))
        return default if v is None else v

    def set(self, key, value):
        self.ex("INSERT OR REPLACE INTO settings(key,value) VALUES(?,?)", (key, str(value)))

    def getf(self, key, default: float) -> float:
        try:
            return float(self.get(key, default))
        except (TypeError, ValueError):
            return default

    def getb(self, key, default: bool) -> bool:
        v = self.get(key)
        if v is None:
            return default
        return str(v) in ("1", "True", "true", "si")
