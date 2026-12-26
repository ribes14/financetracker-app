"""What a shop sells, by its name, for somebody who has not chosen any category yet.

It is a list inside the app: nothing is looked up anywhere. It is the last thing that is asked, after your rules and what you chose for
others like it (ft/categories.py), and only for the categories that you have. What it does not know stays without a category."""
import re
from typing import Iterable, Optional

from .user_rules import plain
from .util import norm

# kind of spending -> the names that its category can have, the most exact first
NAMES = {
    "groceries": "Groceries|Grocery|Supermarket|Supermercado|Food|Comida", "coffee": "Coffee|Cafe|Cafes|Dining|Restaurants|Food",
    "dining": "Dining|Restaurants|Restaurant|Restaurantes|Eating out|Food|Comida", "transit": "Transit|Public transport|Transport|Transportation|Transporte",
    "fuel": "Fuel|Gasolina|Combustible|Car|Coche|Transport|Transportation|Transporte", "car": "Car|Coche|Transport|Transportation|Transporte",
    "flights": "Flights|Vuelos|Travel|Trips|Viajes", "trips": "Trips|Travel|Viajes|Hotels", "bills": "Bills|Utilities|Facturas|Home|Hogar",
    "clothing": "Clothing|Clothes|Ropa|Shopping|Compras", "tech": "Tech|Technology|Electronics|Tecnologia|Shopping|Compras",
    "online": "Online shopping|Shopping|Compras", "house": "Household|Furniture|Home|Hogar|Casa|Online shopping|Shopping|Compras",
    "subscriptions": "Subscriptions|Suscripciones|Entertainment|Ocio", "leisure": "Going out|Entertainment|Leisure|Ocio",
    "pharmacy": "Pharmacy|Farmacia|Health|Salud|Wellness", "health": "Health and care|Health|Salud|Wellness", "gym": "Gym|Gimnasio|Sport|Deporte|Health|Wellness",
    "rent": "Rent|Alquiler|Home|Hogar", "cash": "Cash|Efectivo", "fees": "Fees and taxes|Fees|Comisiones", "people": "People|Personas",
}

# The first one that fits decides, so what is more exact goes first ('uber eats' before 'uber')
_SHOPS = [(kind, re.compile(rf"(?<![a-z0-9])(?:{words})")) for kind, words in (
    ("fees", r"fee - |tax - |comision(?:es)?\b|commission\b|plan (?:premium|metal|plus|ultra) fee|(?:premium|metal|plus|ultra) plan fee|mantenimiento (?:de )?cuenta"),
    ("cash", r"cash (?:withdrawal|machine)|atm\b|cajero\b|retirada (?:de )?efectivo|reintegro\b|disposicion (?:de )?efectivo|efectivo\b"),
    ("rent", r"alquiler\b|rent\b|arrendamiento\b|hipoteca\b|mortgage\b"),
    ("dining", r"uber ?\*? ?eats|ubereats|glovo|just ?eat|deliveroo|too good to go|telepizza|domino'?s|mc ?donald|burger king|kfc\b|popeyes|five guys|goiko|vips\b|foster'?s|ginos\b|"
               r"100 montaditos|la tagliatella|subway\b|taco bell|pizza|kebab|sushi|ramen|restaurant|ristorante|trattoria|taqueria|hamburgues|burger|taberna|tasca\b|asador|meson\b|bodega\b|tapas"),
    ("coffee", r"starbucks|costa coffee|tim hortons|dunkin|cafeteria|caffe|cafes?\b|coffee|granier\b|pret a manger|greggs"),
    ("groceries", r"mercadona|carrefour|lidl\b|aldi\b|dia\b|alcampo|auchan|eroski|consum\b|bonpreu|esclat\b|caprabo|hipercor|ahorramas|froiz\b|gadis\b|masymas|condis\b|sorli\b|supeco|"
                  r"coviran|spar\b|tesco|sainsbury|asda\b|morrisons|waitrose|dunnes|supervalu|centra\b|albert heijn|jumbo\b|rewe\b|edeka|kaufland|penny\b|monoprix|intermarche|leclerc|"
                  r"pingo doce|continente\b|esselunga|conad\b|biedronka|supermerc|supermark|supermarch|hipermerc|fruteria|frutas\b|panaderia|pasteleria|bakery|carniceria|pescaderia|charcuteria|alimentacion|ametller"),
    ("fuel", r"repsol|cepsa|moeve\b|galp\b|petronor|ballenoil|plenoil|petroprix|shell\b|bp\b|esso\b|texaco|circle k|gasoliner|gasolina|diesel|e\.?s\. |estacion (?:de )?servicio|petrol|aral\b|totalenergies"),
    ("flights", r"ryanair|vueling|iberia\b|easyjet|air europa|volotea|wizz ?air|lufthansa|air france|klm\b|british airways|aer lingus|tap (?:air )?portugal|transavia|norwegian air|binter|airlines?\b|airways\b"),
    ("trips", r"booking\.?(?:com)?\b|airbnb|hostelworld|expedia|agoda|trivago|hotels?\b|hostels?\b|hostal\b|edreams|trip\.com|nh hot|melia\b|ibis\b|tripadvisor|getyourguide|civitatis"),
    ("transit", r"uber\b|cabify|bolt\b|free ?now|lyft\b|taxi|renfe\b|ouigo|iryo\b|metro\b|tmb\b|emt\b|fgc\b|rodalies|cercanias|bus\b|autobus|alsa\b|flixbus|blablacar|tfl\b|transport for|"
                r"leap card|irish rail|dublin bus|bicing|bicimad|lime\b|dott\b|tranvia|ratp\b|sncf\b|trainline|trenitalia|deutsche bahn|db vertrieb"),
    ("car", r"parking|aparcamiento|parkin?g?\b|easypark|elparking|telpark|saba\b|empark|autopista|peaje|toll\b|autolavado|car wash|itv\b|taller\b|midas\b|norauto|feu vert|dgt\b|neumatic|europcar|sixt\b|hertz\b|avis\b"),
    ("gym", r"gym\b|gimnasio|fitness|basic ?-?fit|mcfit|vivagym|altafit|synergym|crossfit|padel|playtomic|decathlon|sprinter\b|myprotein|hsn\b|polideportivo|pilates|yoga"),
    ("subscriptions", r"netflix|spotify|hbo|disney ?(?:plus|\+)|prime video|amazon prime|amzn ?prime|apple\.com/bill|itunes|icloud|google (?:one|play|storage|youtube)|youtube|dazn\b|filmin|twitch|patreon|"
                      r"openai|chatgpt|claude\.ai|anthropic|github|notion\b|dropbox|adobe|microsoft ?\*?365|audible|deezer|tidal\b|crunchyroll|playstation|nintendo|xbox|steam(?:games|powered)?\b|movistar plus"),
    ("bills", r"iberdrola|endesa|naturgy|holaluz|octopus energy|totalenergies clientes|curenergia|energia|electric ireland|aigues|aguas de|canal de isabel|vodafone|movistar|orange\b|yoigo|masmovil|"
              r"digi\b|pepephone|lowi\b|simyo|o2\b|jazztel|telefonica|finetwork|electricity|electricidad|internet\b|broadband|insurance|seguros?\b|mapfre|axa\b|allianz|linea directa|mutua\b|comunidad (?:de )?prop"),
    ("clothing", r"zara\b(?! home)|h ?& ?m\b|hm\.com|primark|penneys|mango\b|pull ?(?:&|and) ?bear|bershka|stradivarius|massimo dutti|uniqlo|shein\b|zalando|vinted|asos\b|nike\b|adidas|foot ?locker|jd sports|"
                 r"springfield|cortefiel|lefties|kiabi|oysho|c&a\b|levi'?s|zapater|calzados|parfois|scalpers|el ganso"),
    ("tech", r"media ?markt|pc ?componentes|apple store|fnac\b|worten|xiaomi|samsung|coolmod|currys|back ?market|phone house|game stores?\b|cex\b"),
    ("house", r"ikea|leroy merlin|bauhaus|bricomart|obramat|brico ?depot|bricodepot|maisons du monde|zara home|jysk|conforama|ferreteria|homestore|tiger\b|muebles"),
    ("pharmacy", r"farmacia|pharmacy|farma\b|parafarmacia|boots\b|apotheke|pharmacie"),
    ("health", r"dentista|dental|dentist|clinica|hospital|sanitas|adeslas|fisio|optica\b|opticians|general optica|medic|psicolog|peluquer|barber|hairdresser|druni|primor\b|sephora|rituals"),
    ("leisure", r"cines?\b|cinema|cinesa|yelmo|odeon\b|teatro|theatre|museo|museum|ticketmaster|entradas|eventbrite|fever\b|dice\.fm|concert|discoteca|sala |pubs?\b|bars?\b|cervecer|irish pub|bowling|bolera|karaoke|fnac spectacles"),
    ("online", r"amazon|amzn|aliexpress|ebay|temu\b|el corte ingles|etsy\b|wallapop|miravia|allegro\b|flying tiger|paypal|correos\b|seur\b"),
    ("people", r"bizum"),
)]

# The kind of shop that some banks write next to a payment (ISO 18245)
_CODES = {**dict.fromkeys(("5411", "5422", "5441", "5451", "5462", "5499"), "groceries"), **dict.fromkeys(("5811", "5812", "5814"), "dining"), "5813": "leisure",
          **dict.fromkeys(("5541", "5542", "5983"), "fuel"), **dict.fromkeys(("4111", "4112", "4121", "4131"), "transit"), **dict.fromkeys(("4784", "7523", "7538", "7542", "7512", "5533"), "car"),
          "4511": "flights", "4722": "trips", "7011": "trips", **dict.fromkeys(("4814", "4900", "6300"), "bills"), **dict.fromkeys(("4899", "5815", "5816", "5817", "5818", "5968"), "subscriptions"),
          **dict.fromkeys(("5611", "5621", "5631", "5641", "5651", "5655", "5661", "5691", "5699"), "clothing"), **dict.fromkeys(("5732", "5734", "5045", "5722"), "tech"),
          **dict.fromkeys(("5200", "5211", "5251", "5712", "5719"), "house"), **dict.fromkeys(("5912", "5122"), "pharmacy"),
          **dict.fromkeys(("8011", "8021", "8042", "8043", "8062", "8099", "7230", "7298", "5977"), "health"), **dict.fromkeys(("7997", "7941", "5941"), "gym"),
          **dict.fromkeys(("7832", "7922", "7929", "7991", "7996", "7998", "7999"), "leisure"), **dict.fromkeys(("6010", "6011"), "cash"),
          **dict.fromkeys(("5262", "5310", "5311", "5331", "5399", "5964", "5999"), "online")}


def kind_of(text: str, code: str = "") -> Optional[str]:
    words = plain(text)
    return next((kind for kind, fits in _SHOPS if fits.search(words)), None) or (_CODES.get(code) or ("flights" if "3000" <= code <= "3299" else "car" if "3351" <= code <= "3441" else
                                                                                                    "trips" if "3501" <= code <= "3999" else None) if len(code or "") == 4 else None)


def guess(text: str, allowed: Iterable[str], code: str = "", person: bool = False) -> Optional[str]:
    """One of your categories for this payment, or None. `person`: the bank says that it was sent to somebody."""
    kind = "people" if person else kind_of(text, code)
    if not kind:
        return None
    mine = {norm(c): c for c in allowed}
    return next((mine[norm(n)] for n in NAMES[kind].split("|") if norm(n) in mine), None)
