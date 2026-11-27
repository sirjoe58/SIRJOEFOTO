"""Mappa dei luoghi delle foto (OpenStreetMap)."""
import json
import tempfile
from pathlib import Path

from PySide6.QtCore import Signal, QUrl
from PySide6.QtWidgets import QWidget, QVBoxLayout, QLabel, QPushButton, QHBoxLayout

from .common import open_file

try:
    from PySide6.QtWebEngineWidgets import QWebEngineView
    from PySide6.QtWebEngineCore import QWebEnginePage
    HAS_WEB = True
except Exception:  # pragma: no cover
    HAS_WEB = False


def map_html(points):
    data = json.dumps(points)
    return f"""<!DOCTYPE html><html><head><meta charset="utf-8">
<link rel="stylesheet" href="https://unpkg.com/leaflet@1.9.4/dist/leaflet.css"/>
<link rel="stylesheet" href="https://unpkg.com/leaflet.markercluster@1.5.3/dist/MarkerCluster.css"/>
<link rel="stylesheet" href="https://unpkg.com/leaflet.markercluster@1.5.3/dist/MarkerCluster.Default.css"/>
<script src="https://unpkg.com/leaflet@1.9.4/dist/leaflet.js"></script>
<script src="https://unpkg.com/leaflet.markercluster@1.5.3/dist/leaflet.markercluster.js"></script>
<style>html,body,#m{{height:100%;margin:0;font-family:Segoe UI,Arial}} .pp img{{width:160px;border-radius:6px}}</style></head>
<body><div id="m"></div><script>
const pts={data};
const map=L.map('m').setView([42.5,12.5],6);
L.tileLayer('https://{{s}}.tile.openstreetmap.org/{{z}}/{{x}}/{{y}}.png',{{maxZoom:19,attribution:'© OpenStreetMap'}}).addTo(map);
const cl=L.markerClusterGroup();
pts.forEach(p=>{{const m=L.marker([p.lat,p.lon]);
 m.bindPopup('<div class=pp><b>'+p.name+'</b><br>'+p.count+' foto'+(p.thumb?'<br><img src="'+p.thumb+'">':'')+'<br><a href="sirjoe://place/'+p.id+'">Mostra le foto</a></div>');
 cl.addLayer(m);}});
map.addLayer(cl);
if(pts.length) map.fitBounds(cl.getBounds(),{{padding:[30,30],maxZoom:12}});
</script></body></html>"""


if HAS_WEB:
    class _Page(QWebEnginePage):
        placeClicked = Signal(int)

        def acceptNavigationRequest(self, url, nav_type, is_main):
            if url.scheme() == "sirjoe":
                try:
                    self.placeClicked.emit(int(url.path().strip("/").split("/")[-1] or url.host()))
                except Exception:
                    pass
                return False
            return super().acceptNavigationRequest(url, nav_type, is_main)


class MapPage(QWidget):
    placeClicked = Signal(int)

    def __init__(self, db):
        super().__init__()
        self.db = db
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        top = QHBoxLayout()
        top.setContentsMargins(10, 6, 10, 6)
        self.lbl = QLabel()
        top.addWidget(self.lbl, 1)
        b = QPushButton("Apri nel browser")
        b.clicked.connect(self.open_browser)
        top.addWidget(b)
        lay.addLayout(top)
        if HAS_WEB:
            self.web = QWebEngineView()
            self.page = _Page(self.web)
            self.page.placeClicked.connect(self.placeClicked)
            self.web.setPage(self.page)
            lay.addWidget(self.web, 1)
        else:
            self.web = None
            l = QLabel("La mappa si apre nel browser.")
            lay.addWidget(l, 1)

    def points(self):
        from ..core.metadata import thumb_path
        pts = []
        for r in self.db.q("SELECT pl.id, pl.name, AVG(p.lat) lat, AVG(p.lon) lon, COUNT(*) n, "
                           "(SELECT id FROM photos WHERE place_id=pl.id AND missing=0 ORDER BY quality DESC LIMIT 1) top "
                           "FROM places pl JOIN photos p ON p.place_id=pl.id WHERE p.missing=0 AND p.lat IS NOT NULL GROUP BY pl.id"):
            tp = thumb_path(r["top"]) if r["top"] else None
            pts.append({"id": r["id"], "name": r["name"], "lat": r["lat"], "lon": r["lon"], "count": r["n"],
                        "thumb": QUrl.fromLocalFile(str(tp)).toString() if tp and tp.exists() else ""})
        return pts

    def refresh(self):
        pts = self.points()
        self.lbl.setText(f"<b>{len(pts)}</b> luoghi con coordinate GPS. Clicca un segnaposto e poi «Mostra le foto».")
        html = map_html(pts)
        self.file = Path(tempfile.gettempdir()) / "sirjoefoto_mappa.html"
        self.file.write_text(html, encoding="utf-8")
        if self.web:
            from PySide6.QtWebEngineCore import QWebEngineSettings
            s = self.web.settings()
            s.setAttribute(QWebEngineSettings.LocalContentCanAccessFileUrls, True)
            s.setAttribute(QWebEngineSettings.LocalContentCanAccessRemoteUrls, True)
            self.web.load(QUrl.fromLocalFile(str(self.file)))

    def open_browser(self):
        if not hasattr(self, "file"):
            self.refresh()
        open_file(str(self.file))
