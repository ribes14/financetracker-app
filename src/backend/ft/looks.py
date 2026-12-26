"""The colours and icons that a category or a group can have. Here are only their keys: the page has the drawings (looks.js).

One that has none written goes by its name, as always: the first ones of the app have their own, and any other one has its first
letter and a colour that depends on the name. That is why it is written down when the name changes."""
COLORS = ("green", "teal", "blue", "indigo", "purple", "pink", "red", "orange", "amber", "olive", "brown", "gray")
LETTER = "letter"
ICONS = (LETTER, "cart", "bag", "train", "send", "glass", "receipt", "house", "dumbbell", "heart", "chart", "card", "fork", "cup", "car", "fuel", "plane", "bed",
         "shirt", "laptop", "phone", "bolt", "drop", "film", "music", "game", "book", "gift", "child", "paw", "wrench", "pill", "scissors", "coins", "shield", "star")
NAMED = {"Grocery": ("green", "cart"), "Shopping": ("pink", "bag"), "Transportation": ("blue", "train"), "Travel": ("teal", "send"), "Entertainment": ("purple", "glass"),
         "Bills": ("amber", "receipt"), "Home": ("brown", "house"), "Gym": ("orange", "dumbbell"), "Wellness": ("red", "heart"), "Investment": ("indigo", "chart"),
         "Debts": ("gray", "card"),
         "Groceries": ("green", "cart"), "Dining": ("orange", "fork"), "Restaurants": ("orange", "fork"), "Coffee": ("brown", "cup"), "Transit": ("blue", "train"),
         "Car": ("indigo", "car"), "Fuel": ("red", "fuel"), "Flights": ("teal", "plane"), "Clothing": ("pink", "shirt"), "Tech": ("gray", "laptop"),
         "Rent": ("brown", "house"), "Subscriptions": ("indigo", "music"), "Pharmacy": ("red", "pill"), "Health": ("red", "heart"), "Gifts": ("pink", "gift"),
         "Pets": ("amber", "paw")}
TINTS = ("blue", "purple", "teal", "amber", "pink", "green", "orange", "brown")


def of_name(name: str) -> tuple:
    """(colour, icon) of a category that has nothing written. looks.js does the same sum."""
    if name in NAMED:
        return NAMED[name]
    n = 7
    for c in name:
        n = (n * 31 + ord(c)) % 9973
    return TINTS[n % len(TINTS)], LETTER
