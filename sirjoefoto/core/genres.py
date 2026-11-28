"""Generi predefiniti e traduzione italiano → inglese per la ricerca a parole."""
import re

# Generi predefiniti: ogni genere ha più frasi (separate da |) che vengono mediate.
# Frasi e soglie tarate su 2000 foto reali con didascalia (vedi tools/calibra.py).
GENRES_VERSION = 2
DEFAULT_GENRES = [
    ('Paesaggio', 'a landscape|a natural landscape with fields and hills|a scenic view of nature|the countryside'),
    ('Mare e spiaggia', 'the sea and a beach|a sandy beach|the ocean with waves|people at the seaside'),
    ('Montagna', 'mountains|a mountain landscape|snowy mountain peaks|a hiking trail in the mountains'),
    ('Città', 'a city street with buildings|a town square|an urban street with traffic|city buildings'),
    ('Ritratto', "a portrait of a person|a close-up of a person's face|a person posing for a portrait"),
    ('Selfie', "a selfie|a person taking a selfie with a phone|a selfie taken at arm's length"),
    ('Gruppo di persone', 'a group of people|a group photo of friends|many people together|a family posing together'),
    ('Bambini', 'children|a child|a little kid playing|a baby'),
    ('Cani', 'a dog|a pet dog|a puppy'),
    ('Gatti', 'a cat|a pet cat|a kitten'),
    ('Altri animali', 'a bird|a horse|farm animals|a wild animal|an animal at the zoo'),
    ('Cibo', 'food|a meal on a plate|a dish of food on a table|pizza or pasta'),
    ('Feste e compleanni', 'a birthday party|a birthday cake with candles|people celebrating at a party'),
    ('Matrimonio', 'a wedding|a bride and groom|a wedding ceremony'),
    ('Natale', 'christmas decorations|a christmas tree|christmas celebration'),
    ('Tramonto', 'a sunset|a sunrise|the sky at sunset'),
    ('Notturna', 'a scene at night|city lights at night|a dark night scene'),
    ('Neve', 'snow|a snowy landscape in winter|people skiing in the snow'),
    ('Fiori e piante', 'flowers|a close-up of flowers|plants in a garden|a vase of flowers'),
    ('Sport', 'people playing sports|a sports match|an athlete playing|a tennis or soccer game'),
    ('Bicicletta', 'a bicycle|a person riding a bike|mountain biking'),
    ('Auto e moto', 'a car|a motorcycle|a parked car on the street'),
    ('Barche', 'boats|a boat on the water|boats in a harbor'),
    ('Monumenti e arte', 'a monument|a church|a statue|a historic building|a museum'),
    ('Interni', 'a room interior|a kitchen|a living room|a bedroom'),
    ('Concerti e musica', 'a concert|a musician playing guitar|musical instruments|a band on stage'),
    ('Vecchie foto', 'an old vintage photograph|an old black and white photo|a faded old print photo'),
    ('Documenti', 'a document|a page of text|a receipt|a scanned paper document'),
    ('Screenshot', 'a screenshot|a screenshot of a phone screen|a screenshot of a computer screen'),
]

TEMPLATES = ['a photo of {}.', 'a picture of {}.', '{}']
BACKGROUND = ['a photo.', 'a picture.', 'an image.', 'a photo of something.', 'a snapshot.', 'a random photo of an everyday scene.']
# generi rari che l'app tende a vedere dove non ci sono: serve più sicurezza
STRICT = {"Matrimonio": 0.95, "Feste e compleanni": 0.8, "Natale": 0.8, "Notturna": 0.7,
          "Concerti e musica": 0.7, "Vecchie foto": 0.7, "Documenti": 0.6, "Screenshot": 0.6,
          "Monumenti e arte": 0.6}
# generi decisi dai volti trovati (numero e grandezza), non dall'aspetto generale
PERSON_GENRES = ("Ritratto", "Selfie", "Gruppo di persone")
FIRST_MIN = 0.40   # sicurezza minima per il primo genere
SECOND_MIN = 0.35  # e per il secondo (al massimo 2 generi per foto)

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
