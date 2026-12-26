"""Where to start with the groups of categories: a proposal for the ones that you have, and a first set for an empty app.
Nothing is saved here. The page shows it, and what you accept goes to Storage.arrange."""
import re

from .user_rules import plain

# (group, colour, icon, words that a category of that group may have in its name, in English and Spanish)
FAMILIES = (
    ("Food", "green", "fork", "grocer|supermarket|food|dining|restaurant|eating|coffee|cafe|lunch|dinner|snack|takeaway|delivery|bakery|bars?$|comida|supermercado|restaurante|cena|panaderia"),
    ("Transport", "blue", "car", "transport|transit|travel|trip|flight|fuel|petrol|diesel|gasolin|taxi|uber|train|metro|^bus|^cars?$|parking|toll|viaje|vuelo|tren|coche|transporte|combustible"),
    ("Home", "brown", "house", "home|house|rent$|mortgage|bill|utilit|electric|^water|^gas$|internet|phone|furniture|clean|repair|casa|hogar|alquiler|hipoteca|factura|luz$|agua|telefono|muebles"),
    ("Health", "red", "heart", "health|gym|sport|fitness|wellness|pharmacy|doctor|dentist|beauty|hair|salud|gimnasio|deporte|farmacia|medico|dentista|peluqueria|belleza"),
    ("Shopping", "pink", "bag", "shopping|cloth|shoe|tech|electronic|gadget|gift|amazon|compras|ropa|zapato|tecnologia|electronica|regalo"),
    ("Leisure", "purple", "film", "entertain|leisure|fun$|movie|cinema|music|game|book|hobb|subscription|stream|party|concert|event|ocio|cine|musica|juego|libro|suscripcion|fiesta|concierto"),
    ("Money", "gray", "coins", "invest|debt|loan|fee|tax|bank|insurance|saving|deuda|prestamo|comision|impuesto|banco|seguro|ahorro|inversion"),
)

STARTER = (
    ("Food", "green", "fork", (("Groceries", "green", "cart"), ("Dining", "orange", "fork"), ("Coffee", "brown", "cup"))),
    ("Transport", "blue", "car", (("Transit", "blue", "train"), ("Car", "indigo", "car"), ("Fuel", "red", "fuel"), ("Flights", "teal", "plane"))),
    ("Home", "brown", "house", (("Rent", "brown", "house"), ("Bills", "amber", "receipt"), ("Household", "teal", "wrench"))),
    ("Shopping", "pink", "bag", (("Clothing", "pink", "shirt"), ("Tech", "gray", "laptop"), ("Online shopping", "amber", "bag"))),
    ("Leisure", "purple", "film", (("Going out", "purple", "glass"), ("Subscriptions", "indigo", "music"), ("Trips", "teal", "bed"))),
    ("Health", "red", "heart", (("Pharmacy", "red", "pill"), ("Gym", "orange", "dumbbell"), ("Health and care", "pink", "heart"))),
    ("Money", "gray", "coins", (("People", "blue", "send"), ("Cash", "green", "coins"), ("Fees and taxes", "gray", "receipt"))),
)


def starter() -> dict:
    """The first set: every category in it is new."""
    new = lambda name, color, icon: {"name": name, "color": color, "icon": icon}
    return {"groups": [{**new(name, color, icon), "categories": [new(*c) for c in cats]} for name, color, icon, cats in STARTER], "loose": []}


def suggest(categories: list) -> dict:
    """A group for the categories that go together by their names. One that would be alone stays without a group: a group of one says nothing.
    `categories`: [{"id", "category", "color", "icon"}]"""
    found, loose = {}, []
    for c in categories:
        words = plain(c["category"])
        # the first word that fits, and not the first family: "Travel insurance" is a trip
        best = min(((m.start(), n) for n, f in enumerate(FAMILIES) if (m := re.search(rf"\b(?:{f[3]})", words))), default=None)
        found.setdefault(best[1], []).append(c) if best else loose.append(c)
    groups = []
    for n, mine in sorted(found.items()):
        if len(mine) < 2:
            loose += mine
        else:
            name, color, icon, _ = FAMILIES[n]
            groups.append({"name": name, "color": color, "icon": icon, "categories": [{"id": c["id"]} for c in mine]})
    order = {c["id"]: n for n, c in enumerate(categories)}
    return {"groups": groups, "loose": [{"id": c["id"]} for c in sorted(loose, key=lambda c: order[c["id"]])]}
