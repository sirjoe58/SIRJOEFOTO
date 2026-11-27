# SirJoe Foto

Catalogo fotografico per Windows con intelligenza artificiale **locale** (niente cloud): analizza le foto delle cartelle del PC e del NAS e le organizza per persone, luoghi, generi ed eventi, sceglie le migliori per gli album, trova doppioni e foto da scartare.

## Funzioni
- Ricerca automatica delle foto su **tutto il PC** (tutti i dischi, saltando le cartelle di sistema) + cartelle scelte a mano e cartelle del **NAS**
- **Persone**: riconoscimento dei volti; dai il nome una volta e l'app riconosce la persona nelle altre foto
- **Luoghi** dalle coordinate GPS (senza internet), luoghi manuali, **mappa**
- **Generi** automatici (mare, montagna, ritratto, bambini, animali, cibo, feste, tramonto…) modificabili e personalizzabili
- **Migliori per album**: punteggio su nitidezza, luce, occhi aperti, sorrisi ed estetica
- **Ricerca a parole** in italiano («bambini in spiaggia al tramonto»)
- **Eventi** automatici, **linea del tempo**, **Accadde oggi**
- **Album** manuali e **automatici**; **esportazione** (cartella o ZIP, ridimensionamento, scritta, nomi a modello)
- **Importazione** da telefono/SD/chiavetta/NAS con controllo doppioni
- **Stampa** (10×15, 13×18, 4/6/9 per pagina, provini), **fotolibro PDF**, **galleria web**, **presentazione** con musica
- **Doppioni e da scartare** (copie, raffiche, sfocate, scure, occhi chiusi) → Cestino
- **Video come le foto**: data e GPS dai metadati del video, persone riconosciute nei fotogrammi, generi, ricerca a parole dentro i video, qualità (nitidezza, luce, stabilità, durata), doppioni, video brevissimi o mossi da scartare, riproduzione nell'app, fotogrammi migliori salvati come foto
- **Ritocchi** (ruota, ritaglia, raddrizza, migliora, B/N) salvati come copia
- **Rinomina in blocco**, file **XMP** per altri programmi, **video**, **backup del catalogo** (anche sul NAS), aggiornamento automatico

Le foto originali non vengono mai modificate.

## Compilazione
Su GitHub: a ogni aggiornamento del ramo main (versione in `sirjoefoto/core/config.py`) l'azione *Build Windows* produce `SirJoeFoto-Setup-x.y.z.exe` e la versione portatile.

In locale (Windows, Python 3.11):
```
pip install -r requirements.txt pyinstaller
pyinstaller SirJoeFoto.spec
"C:\Program Files (x86)\Inno Setup 6\ISCC.exe" installer\SirJoeFoto.iss
```

Al primo avvio l'app scarica i modelli AI (~450 MB) in `%LOCALAPPDATA%\SirJoeFoto\models`.
