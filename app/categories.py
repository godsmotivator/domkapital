from __future__ import annotations

OTHER = "Прочее"
INCOME = "Доход"
SAVINGS = "Копилка"            # money put aside (kind "saving")
UNSAVINGS = "Из копилки"       # money taken back out (kind "unsave")

# category -> keyword stems (lowercase, matched as prefix of a word)
CATEGORIES: dict[str, tuple[str, ...]] = {
    "Продукты": ("продукт", "магазин", "супермаркет", "хлеб", "молок", "овощ", "фрукт", "мяс", "яйц", "сыр", "пятёроч", "пятероч", "магнит", "лента"),
    "Кафе и рестораны": ("кофе", "кафе", "ресторан", "обед", "ужин", "завтрак", "пицц", "бургер", "суши", "фастфуд", "макдак", "перекус", "чай"),
    "Транспорт": ("такси", "метро", "автобус", "бензин", "топлив", "заправк", "проезд", "парковк", "трамвай", "электричк", "убер", "uber", "яндекс го"),
    "Жильё": ("аренд", "квартплат", "коммунал", "жкх", "свет", "вода", "газ", "интернет", "ипотек"),
    "Здоровье": ("аптек", "лекарств", "врач", "стоматолог", "анализ", "больниц", "витамин"),
    "Развлечения": ("кино", "театр", "концерт", "игр", "бар", "клуб", "подписк", "netflix", "spotify"),
    "Одежда": ("одежд", "обув", "куртк", "кроссовк", "футболк", "джинс"),
    "Связь": ("телефон", "мобильн", "сотов", "связь", "тариф"),
    "Подарки": ("подар", "цветы", "букет"),
    "Образование": ("курс", "книг", "обучен", "учёб", "учеб", "репетитор"),
}

# categories a user can pick for an expense
ALL_CATEGORIES = [*CATEGORIES.keys(), OTHER]


def categorize(text: str) -> str:
    words = text.lower().replace("ё", "е").split()
    for category, stems in CATEGORIES.items():
        for stem in stems:
            s = stem.replace("ё", "е")
            if any(w.startswith(s) for w in words):
                return category
    return OTHER


def find_category(name: str) -> str | None:
    """Match user input like «продукты» or «кафе» to a category name."""
    n = name.strip().lower().replace("ё", "е")
    if not n:
        return None
    for c in ALL_CATEGORIES:
        if c.lower().replace("ё", "е").startswith(n):
            return c
    return None


# extra choices in the category picker, after ALL_CATEGORIES (the order is part of the bot's callback data)
EXTRA_CATEGORIES = [INCOME, SAVINGS, UNSAVINGS]


def kind_for_category(category: str) -> str:
    return {INCOME: "income", SAVINGS: "saving", UNSAVINGS: "unsave"}.get(category, "expense")
