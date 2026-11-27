"""Generi predefiniti e traduzione italiano → inglese per la ricerca a parole."""
import re

DEFAULT_GENRES = [
    ("Paesaggio", "a landscape photo of nature"),
    ("Mare e spiaggia", "a photo of the sea and a beach"),
    ("Montagna", "a photo of mountains"),
    ("Città", "a photo of a city street with buildings"),
    ("Ritratto", "a portrait photo of one person"),
    ("Selfie", "a selfie taken with a phone"),
    ("Gruppo di persone", "a photo of a group of people"),
    ("Bambini", "a photo of children"),
    ("Cani", "a photo of a dog"),
    ("Gatti", "a photo of a cat"),
    ("Altri animali", "a photo of a wild animal or bird"),
    ("Cibo", "a photo of food or a meal on a table"),
    ("Feste e compleanni", "a photo of a party or a birthday celebration with cake"),
    ("Matrimonio", "a wedding photo with bride and groom"),
    ("Natale", "a photo of christmas tree and decorations"),
    ("Tramonto", "a photo of a sunset or sunrise"),
    ("Notturna", "a photo taken at night with lights"),
    ("Neve", "a photo of snow in winter"),
    ("Fiori e piante", "a close-up photo of flowers or plants"),
    ("Sport", "a photo of people playing sports"),
    ("Bicicletta", "a photo of a bicycle or mountain biking"),
    ("Auto e moto", "a photo of a car or a motorcycle"),
    ("Barche", "a photo of boats in a harbor"),
    ("Monumenti e arte", "a photo of a monument, church, statue or museum"),
    ("Interni", "a photo of a room interior of a house"),
    ("Concerti e musica", "a photo of a concert or musical instruments"),
    ("Vecchie foto", "an old vintage black and white or faded photograph"),
    ("Documenti", "a photo of a document, receipt or page of text"),
    ("Screenshot", "a screenshot of a phone or computer screen"),
]

IT_EN = {
    # luoghi e natura
    "mare": "sea", "spiaggia": "beach", "spiagge": "beaches", "sabbia": "sand", "onde": "waves", "onda": "wave",
    "montagna": "mountain", "montagne": "mountains", "monti": "mountains", "collina": "hill", "colline": "hills",
    "lago": "lake", "fiume": "river", "bosco": "forest", "boschi": "forests", "foresta": "forest", "alberi": "trees",
    "albero": "tree", "prato": "meadow", "campagna": "countryside", "campo": "field", "campi": "fields",
    "cielo": "sky", "nuvole": "clouds", "sole": "sun", "tramonto": "sunset", "alba": "sunrise", "luna": "moon",
    "stelle": "stars", "notte": "night", "sera": "evening", "pioggia": "rain", "neve": "snow", "ghiaccio": "ice",
    "nebbia": "fog", "arcobaleno": "rainbow", "temporale": "storm", "cascata": "waterfall", "isola": "island",
    "porto": "harbor", "scogli": "rocks", "scoglio": "rock", "pineta": "pine forest", "deserto": "desert",
    "città": "city", "citta": "city", "strada": "street", "strade": "streets", "piazza": "square", "palazzo": "building",
    "palazzi": "buildings", "chiesa": "church", "duomo": "cathedral", "torre": "tower", "castello": "castle",
    "ponte": "bridge", "museo": "museum", "statua": "statue", "fontana": "fountain", "monumento": "monument",
    "giardino": "garden", "parco": "park", "casa": "house", "cucina": "kitchen", "salotto": "living room",
    "camera": "bedroom", "bagno": "bathroom", "ristorante": "restaurant", "bar": "bar", "negozio": "shop",
    "mercato": "market", "stazione": "train station", "aeroporto": "airport", "ospedale": "hospital",
    "scuola": "school", "ufficio": "office", "stadio": "stadium", "piscina": "swimming pool", "ombrellone": "beach umbrella",
    "ombrelloni": "beach umbrellas", "lettini": "sunbeds", "stabilimento": "beach resort", "pontile": "pier",
    # persone
    "persona": "person", "persone": "people", "gente": "people", "uomo": "man", "uomini": "men", "donna": "woman",
    "donne": "women", "bambino": "child", "bambina": "little girl", "bambini": "children", "bimbi": "kids",
    "neonato": "newborn baby", "neonata": "newborn baby", "ragazzo": "boy", "ragazza": "girl", "ragazzi": "young people",
    "anziano": "old man", "anziana": "old woman", "nonno": "grandfather", "nonna": "grandmother", "nonni": "grandparents",
    "famiglia": "family", "amici": "friends", "coppia": "couple", "sposi": "bride and groom", "sposa": "bride",
    "sposo": "groom", "gruppo": "group", "folla": "crowd", "ritratto": "portrait", "faccia": "face", "viso": "face",
    "sorriso": "smile", "sorridente": "smiling", "sorridenti": "smiling", "abbraccio": "hug", "bacio": "kiss",
    # animali
    "cane": "dog", "cani": "dogs", "gatto": "cat", "gatti": "cats", "cavallo": "horse", "cavalli": "horses",
    "uccello": "bird", "uccelli": "birds", "gabbiano": "seagull", "gabbiani": "seagulls", "pesce": "fish", "pesci": "fish",
    "mucca": "cow", "mucche": "cows", "pecore": "sheep", "galline": "chickens", "farfalla": "butterfly",
    "cucciolo": "puppy", "cuccioli": "puppies", "animali": "animals", "animale": "animal",
    # oggetti e attività
    "macchina": "car", "auto": "car", "automobile": "car", "moto": "motorcycle", "motorino": "scooter",
    "bici": "bicycle", "bicicletta": "bicycle", "mountain bike": "mountain bike", "barca": "boat", "barche": "boats",
    "nave": "ship", "aereo": "airplane", "treno": "train", "pullman": "bus", "autobus": "bus", "tenda": "tent",
    "campeggio": "camping", "fuoco": "fire", "falò": "bonfire", "torta": "cake", "candeline": "candles",
    "regalo": "gift", "regali": "gifts", "palloncini": "balloons", "festa": "party", "feste": "parties",
    "compleanno": "birthday", "matrimonio": "wedding", "battesimo": "baptism", "comunione": "first communion",
    "laurea": "graduation", "natale": "christmas", "presepe": "nativity scene", "capodanno": "new year fireworks",
    "fuochi": "fireworks", "carnevale": "carnival", "maschera": "mask", "maschere": "masks", "pasqua": "easter",
    "cena": "dinner", "pranzo": "lunch", "colazione": "breakfast", "cibo": "food", "pizza": "pizza", "pasta": "pasta",
    "gelato": "ice cream", "vino": "wine", "birra": "beer", "caffè": "coffee", "caffe": "coffee", "frutta": "fruit",
    "dolce": "dessert", "dolci": "desserts", "tavola": "table", "tavolo": "table", "piatto": "plate",
    "calcio": "soccer", "pallone": "ball", "partita": "match", "corsa": "running", "nuoto": "swimming",
    "sci": "skiing", "tennis": "tennis", "gara": "race", "concerto": "concert", "chitarra": "guitar",
    "musica": "music", "ballo": "dance", "ballare": "dancing", "vacanza": "vacation", "vacanze": "vacation",
    "viaggio": "trip", "gita": "trip", "escursione": "hiking", "passeggiata": "walk", "fiori": "flowers",
    "fiore": "flower", "rose": "roses", "piante": "plants", "pianta": "plant", "orto": "vegetable garden",
    "documento": "document", "documenti": "documents", "scontrino": "receipt", "foglio": "paper sheet",
    "schermo": "screen", "telefono": "phone", "computer": "computer", "libro": "book", "libri": "books",
    "occhiali": "glasses", "cappello": "hat", "vestito": "dress", "costume": "swimsuit",
    # aggettivi
    "rosso": "red", "rossa": "red", "blu": "blue", "azzurro": "light blue", "verde": "green", "giallo": "yellow",
    "bianco": "white", "bianca": "white", "nero": "black", "nera": "black", "arancione": "orange", "viola": "purple",
    "rosa": "pink", "grigio": "gray", "colorato": "colorful", "colorati": "colorful", "bianco e nero": "black and white",
    "vecchia": "old", "vecchio": "old", "vecchie": "old", "antico": "ancient", "moderno": "modern",
    "grande": "big", "piccolo": "small", "bello": "beautiful", "bella": "beautiful", "felice": "happy",
    "triste": "sad", "buio": "dark", "luminoso": "bright", "estate": "summer", "inverno": "winter",
    "autunno": "autumn", "primavera": "spring", "dall'alto": "aerial view", "panorama": "panoramic view",
    "panoramica": "panoramic view", "vista": "view", "primo piano": "close-up",
    # preposizioni utili
    "sul": "on the", "sulla": "on the", "in": "in", "al": "at the", "alla": "at the", "con": "with",
    "sotto": "under", "sopra": "above", "vicino": "near", "davanti": "in front of", "dietro": "behind",
    "e": "and", "che": "", "di": "of", "del": "of the", "della": "of the", "dei": "of the", "delle": "of the",
    "il": "the", "lo": "the", "la": "the", "i": "the", "gli": "the", "le": "the", "un": "a", "una": "a", "uno": "a",
    "foto": "photo", "fotografia": "photo", "immagine": "image",
}


def translate_it(text: str) -> str:
    t = text.lower().strip()
    out = []
    # prima le espressioni di più parole
    for k in sorted((k for k in IT_EN if " " in k), key=len, reverse=True):
        if k in t:
            t = t.replace(k, f" __{IT_EN[k].replace(' ', '_')}__ ")
    for w in re.findall(r"__[\w']+__|[\w'àèéìòù]+", t):
        if w.startswith("__"):
            out.append(w.strip("_").replace("_", " "))
        else:
            w2 = w.split("'")[-1] if "'" in w else w
            out.append(IT_EN.get(w, IT_EN.get(w2, w)))
    s = " ".join(x for x in out if x)
    return re.sub(r"\s+", " ", s).strip()


def search_prompt(text: str) -> str:
    en = translate_it(text)
    if not en.startswith(("a ", "an ", "the ", "photo")):
        en = "a photo of " + en
    return en
