"""Ricerca automatica delle cartelle con foto su tutto il PC (tutti i dischi)."""
import os
import string
import sys
from collections import defaultdict

from .config import IMAGE_EXT, VIDEO_EXT, data_dir

EXCLUDE_NAMES = {
    "_da_eliminare", "windows", "program files", "program files (x86)", "programdata", "appdata", "$recycle.bin",
    "system volume information", "recovery", "$windows.~bt", "$windows.~ws", "msocache", "perflogs",
    "node_modules", ".git", ".svn", "__pycache__", "site-packages", "temp", "tmp", "cache", "caches",
    ".cache", "thumbnails", ".thumbnails", "steamapps", "drivers", "intel", "nvidia", "amd",
    "winsxs", "onedrivetemp", "$sysreset", "config.msi", "android", ".android", ".gradle", ".m2",
    "anaconda3", "miniconda3", "python", "pythons", "jdk", "go", "flutter", "venv", ".venv", "env",
}


def list_drives(include_network=False):
    if not sys.platform.startswith("win"):
        return [os.path.expanduser("~")]
    drives = []
    try:
        import ctypes
        GetDriveTypeW = ctypes.windll.kernel32.GetDriveTypeW
    except Exception:
        GetDriveTypeW = None
    for L in string.ascii_uppercase:
        root = f"{L}:\\"
        if not os.path.exists(root):
            continue
        if GetDriveTypeW:
            t = GetDriveTypeW(root)  # 2 rimovibile, 3 fisso, 4 rete, 5 cd
            if t == 5 or (t == 4 and not include_network):
                continue
        drives.append(root)
    return drives


def scan_pc(roots=None, min_photos=5, min_size=60_000, include_network=False,
            progress=None, cancelled=lambda: False):
    """Restituisce lista di (cartella, numero foto, numero video, esempio) ordinata per numero."""
    roots = roots or list_drives(include_network)
    skip_own = str(data_dir()).lower()
    counts = defaultdict(lambda: [0, 0, None])
    visited = 0
    for root in roots:
        stack = [root]
        while stack:
            if cancelled():
                return []
            d = stack.pop()
            visited += 1
            if progress and visited % 200 == 0:
                progress(f"Cerco foto in tutto il PC… {d}", visited)
            try:
                with os.scandir(d) as it:
                    for e in it:
                        try:
                            if e.is_dir(follow_symlinks=False):
                                n = e.name.lower()
                                if n in EXCLUDE_NAMES or n.startswith((".", "$")):
                                    continue
                                if e.path.lower().startswith(skip_own):
                                    continue
                                stack.append(e.path)
                            elif e.is_file(follow_symlinks=False):
                                ext = os.path.splitext(e.name)[1].lower()
                                if ext in IMAGE_EXT:
                                    if e.stat().st_size >= min_size:
                                        c = counts[d]
                                        c[0] += 1
                                        if c[2] is None:
                                            c[2] = e.path
                                elif ext in VIDEO_EXT:
                                    if e.stat().st_size >= 1_000_000:
                                        counts[d][1] += 1
                        except OSError:
                            continue
            except (PermissionError, FileNotFoundError, NotADirectoryError, OSError):
                continue
    res = [(d, c[0], c[1], c[2]) for d, c in counts.items() if c[0] >= min_photos or c[1] >= max(2, min_photos // 2)]
    res.sort(key=lambda x: -x[1])
    return res


def collapse_to_parents(found, catalog_paths):
    """Esclude le cartelle già coperte dal catalogo (o sottocartelle di quelle)."""
    cps = [p.rstrip("\\/").lower() + os.sep for p in catalog_paths]
    out = []
    for f in found:
        fp = f[0].rstrip("\\/").lower() + os.sep
        if any(fp.startswith(c) for c in cps):
            continue
        out.append(f)
    return out
