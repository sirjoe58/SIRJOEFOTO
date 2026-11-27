"""Da coordinate GPS a nome del luogo, senza internet."""
_rg = None

COUNTRIES = {"IT": "Italia", "FR": "Francia", "ES": "Spagna", "DE": "Germania", "AT": "Austria",
             "CH": "Svizzera", "GB": "Regno Unito", "US": "Stati Uniti", "GR": "Grecia", "PT": "Portogallo",
             "HR": "Croazia", "SI": "Slovenia", "NL": "Paesi Bassi", "BE": "Belgio", "SM": "San Marino",
             "VA": "Città del Vaticano", "MT": "Malta", "TN": "Tunisia", "EG": "Egitto", "TR": "Turchia",
             "MA": "Marocco", "AL": "Albania", "ME": "Montenegro", "CZ": "Repubblica Ceca", "HU": "Ungheria",
             "PL": "Polonia", "IE": "Irlanda", "DK": "Danimarca", "SE": "Svezia", "NO": "Norvegia",
             "BR": "Brasile", "AR": "Argentina", "MX": "Messico", "CU": "Cuba", "DO": "Rep. Dominicana",
             "TH": "Thailandia", "JP": "Giappone", "CN": "Cina", "IN": "India", "MV": "Maldive", "KE": "Kenya"}
REGIONS = {"Tuscany": "Toscana", "Lombardy": "Lombardia", "Piedmont": "Piemonte", "Sicily": "Sicilia",
           "Sardinia": "Sardegna", "Apulia": "Puglia", "Latium": "Lazio", "Aosta Valley": "Valle d'Aosta",
           "Trentino-Alto Adige": "Trentino-Alto Adige", "Friuli Venezia Giulia": "Friuli-Venezia Giulia",
           "Emilia-Romagna": "Emilia-Romagna", "The Marches": "Marche", "Marche": "Marche"}


def _load():
    global _rg
    if _rg is None:
        import reverse_geocoder as rg
        _rg = rg
    return _rg


def lookup(coords):
    """coords: lista di (lat, lon) -> lista di dict con name/city/region/country."""
    if not coords:
        return []
    rg = _load()
    res = rg.search(coords, mode=1, verbose=False)
    out = []
    for r in res:
        city = r.get("name", "")
        region = REGIONS.get(r.get("admin1", ""), r.get("admin1", ""))
        country = COUNTRIES.get(r.get("cc", ""), r.get("cc", ""))
        name = f"{city} ({region})" if r.get("cc") == "IT" else f"{city}, {country}"
        out.append({"name": name, "city": city, "region": region, "country": country,
                    "lat": float(r.get("lat", 0)), "lon": float(r.get("lon", 0))})
    return out
