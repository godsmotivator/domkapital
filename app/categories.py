from __future__ import annotations

from dataclasses import replace

OTHER = "Прочее"
INCOME = "Доход"
SAVINGS = "Копилка"            # money put aside (kind "saving")
UNSAVINGS = "Из копилки"       # money taken back out (kind "unsave")

# category -> words. «молок» matches the start of a word, «=бар» only the whole word, «за свет» is a phrase.
# The longest match wins: «газировка» is food although «газ» is a utility bill.
_WORDS: dict[str, str] = {
    "Продукты": """
        продукт, магазин, супермаркет, гастроном, базар, рынок, еда, еды, еду, провизи, хлеб, лаваш, булк, батон, =шоти, пури,
        молок, молоч, кефир, мацони, йогурт, сметан, творог, сыр, сулугуни, =масло, =масла, яйц, яиц,
        мяс, говядин, свинин, баранин, курин, курица, курицу, =кура, фарш, колбас, сосиск, ветчин, бекон,
        рыб, креветк, овощ, картошк, картофел, помидор, томат, огурц, огурец, =лук, морков, капуст, =перец, чеснок,
        зелень, петрушк, кинза, укроп, баклажан, кабачок, кабачк, гриб, фасол, фрукт, яблок, банан, апельсин, мандарин,
        лимон, виноград, клубник, арбуз, дыня, дыню, персик, груш, гранат, орех, изюм, сухофрукт, семечк,
        круп, =рис, гречк, макарон, спагетти, мука, муку, =соль, сахар, =мед, =меду, специ, приправ, соус, кетчуп,
        майонез, уксус, консерв, пельмен, полуфабрикат, заморозк, морожен, шоколад, конфет, печенье, печеньк, вафл,
        сладост, торт, пирожн, чипс, сухарик, снэк, жвачк, =вода, =воду, =воды, газировк, лимонад, =кола, =колу,
        =сок, =соки, компот, энергетик, пиво, пивас, =вино, водк, коньяк, виски, чача, алкогол, сигарет, табак, =стики,
        никора, nikora, карфур, carrefour, =спар, =spar, агрохаб, гудвил, goodwill, фреска, пятерочк, магнит, =лента
    """,
    "Кафе и рестораны": """
        кофе, кофейн, капучино, латте, эспрессо, американо, =чай, чаю, чайхан, кафе, кафешк, ресторан, столов,
        обед, ужин, завтрак, ланч, перекус, пицц, бургер, суши, ролл, фастфуд, макдак, макдональд, mcdonald,
        =kfc, кфс, вендис, wendy, шаурм, шаверм, донер, кебаб, хачапури, хинкал, шашлык, люля, лобиани,
        хотдог, хот-дог, самса, самсу, плов, лагман, манты, =суп, =супы, салат, пирожок, пирожк, круассан, пончик,
        десерт, доставк еды, доставка еды, wolt, волт, glovo, глово, чаевы, официант, бариста, смузи, милкшейк,
        =бар, =бара, =баре, =пивная, пивнушк, банкет
    """,
    "Транспорт": """
        такси, taxi, =болт, =bolt, яндекс го, убер, uber, метро, автобус, маршрутк, троллейбус, трамвай, электричк,
        поезд, проезд, билет на поезд, билет на автобус, самолет, авиабилет, перелет, аэропорт, трансфер,
        самокат, scooter, велосипед, прокат велосипед, фуникулер, канатк, паром, мопед
    """,
    "Машина": """
        бензин, =газ для машины, на газ, топлив, солярк, дизел, заправк, заправил, =азс, wissol, виссол, гульф, gulf,
        socar, сокар, rompetrol, ромпетрол, лукойл, парковк, паркинг, стоянк, мойк, автомойк, помыл машину,
        машин, =авто, автомобил, автосервис, =сто, шиномонтаж, шины, шину, резин, колес, аккумулятор, антифриз,
        омывайк, моторное масло, замена масла, масло в машину, тосол, тормозн, колодк, свечи зажигани, фары, фару,
        запчаст, диагностик машины, техосмотр, техосмотор, страховка машины, автострахов, эвакуатор, штраф,
        права водител, ремонт машины, ремонт авто, тонировк, химчистка салона, дворники
    """,
    "Жильё": """
        квартир, аренд, квартплат, коммунал, жкх, =свет, за свет, электричеств, электроэнерг, за воду, водоканал,
        горячая вода, =газ, за газ, отоплен, мусор, вывоз мусора, домофон, лифт, ипотек, хозяин квартир, хозяйк,
        риелтор, залог за, =жилье, =жилья, общежити, =дом за, telasi, теласи, gwp, =tbilisi energy
    """,
    "Дом и быт": """
        хозтовар, бытовая хими, бытовую хими, порошок, стиральн, кондиционер для белья, моющ, средство для,
        туалетная бумага, туалетную бумагу, салфетк, бумажные полотенц, губк, тряпк, швабр, веник, мешки для мусора,
        пакет, посуд, тарелк, кружк, чашк, стакан, вилк, ложк, кастрюл, сковород, чайник, мебель, диван, кроват,
        матрас, =стол, =стул, стулья, шкаф, полк, ковер, штор, подушк, одеял, постельн, белье постельн, полотенц,
        лампочк, лампа, лампу, батарейк, розетк, удлинител, инструмент, отвертк, дрел, гвозд, шуруп, краск, обои,
        ремонт, сантехник, сантехнич, электрик, уборк, клининг, химчистк, прачечн, стирк, техник, холодильник,
        пылесос, утюг, микроволновк, телевизор, цветок в горшк, икеа, ikea, доставка мебели, ключи, замок
    """,
    "Здоровье": """
        аптек, лекарств, таблетк, врач, доктор, стоматолог, зубной, =зуб, анализ, =узи, =мрт, рентген, клиник,
        больниц, поликлиник, укол, капельниц, прививк, витамин, бад, мазь, бинт, пластыр, капли, сироп, антибиотик,
        обезболива, парацетамол, ибупрофен, =очки, линзы, оптик, медицин, медосмотр, психолог, терапевт, гинеколог,
        массаж лечебн, спортзал, тренажерк, фитнес, тренировк, тренер, абонемент в зал, бассейн, протеин, psp, pharmacy
    """,
    "Красота и уход": """
        стрижк, постриг, подстриг, барбер, парикмахер, салон красоты, маникюр, педикюр, ногти, ресниц, брови,
        эпиляц, депиляц, косметик, косметолог, крем, шампун, бальзам для волос, гель для душа, мыло, зубная паста,
        зубную пасту, зубная щетка, дезодорант, парфюм, духи, туалетная вода, помад, тушь, бритв, бритье,
        пена для бритья, уход за, массаж, =спа, солярий, сауна, баня, баню, тату
    """,
    "Одежда": """
        одежд, обув, куртк, пальто, пуховик, кроссовк, ботинк, туфл, сапог, тапочк, сланц, сандал, футболк, майк,
        рубашк, =поло, свитер, свитшот, кофт, толстовк, худи, джинс, брюк, штаны, штанов, шорт, юбк, плать, костюм,
        пиджак, носки, носков, трусы, трусов, белье, лифчик, колготк, шапк, кепк, шарф, перчатк, ремень, сумк,
        рюкзак, кошелек, чемодан, часы, украшен, кольцо, серьг, цепочк, зонт, ателье, ремонт обуви,
        zara, зара, =h&m, waikiki, вайкики, nike, найк, adidas, адидас
    """,
    "Связь": """
        телефон, мобильн, сотов, связь, тариф, интернет, вайфай, wifi, wi-fi, роуминг, симк, =сим, пополнить номер,
        пополнил номер, на номер, баланс телефона, безлимит, магти, magti, силькнет, silknet, селфи, celfie,
        cellfie, билайн, мегафон, ucell, юсел, ремонт телефона, чехол, защитное стекло, зарядк, наушник
    """,
    "Развлечения": """
        кино, кинотеатр, театр, концерт, =музей, выставк, зоопарк, аквапарк, аттракцион, парк развлеч, боулинг,
        бильярд, караоке, квест, =игра, =игры, =игру, игровой, playstation, плейстейшн, steam, стим, =клуб,
        ночной клуб, дискотек, кальян, подписк, netflix, нетфликс, spotify, спотифай, youtube premium, ютуб,
        отдых, экскурс, турпоход, рыбалк, охот, пикник, пляж, отель, гостиниц, хостел, казино, ставк, букмекер,
        лотере, хобби, телеграм премиум, telegram premium
    """,
    "Подарки": """
        подар, цветы, цветов, букет, розы, открытк, сувенир, на свадьбу, на день рождения, на юбилей, презент
    """,
    "Образование": """
        курс, книг, учебник, обучен, учеба, учебу, учебы, репетитор, школ, за школу, универ, институт, колледж,
        семинар, тренинг, вебинар, урок, лекци, экзамен, канцеляр, тетрад, ручк, =курсы, английск, автошкол
    """,
    # money and things for one's own people; counted only when nothing above fits (see categorize)
    "Семья": """
        =жене, =жена, =жену, =жены, =мужу, =муж, =маме, =мама, =маму, =мамы, =папе, =папа, =папу, =сыну, =сын,
        =дочке, =дочери, =дочь, =дочка, =брату, =брат, =сестре, =сестра, =бабушке, =дедушке, родител, =детям, =дети,
        =ребенку, =ребенок, семье, семью, для семьи, карманн, алимент, садик, детсад, детский сад, игрушк,
        памперс, подгузник, детское питани, коляск, нян, свекров, свекр, тещ, тесть
    """,
}

PEOPLE = "Семья"   # «цветы жене» is a gift and «кофе маме» is a cafe: the thing comes before the person


def _words(block: str) -> tuple[str, ...]:
    return tuple(w for w in (" ".join(part.split()) for part in block.split(",")) if w)


CATEGORIES: dict[str, tuple[str, ...]] = {name: _words(block) for name, block in _WORDS.items()}

# categories a user can pick for an expense
ALL_CATEGORIES = [*CATEGORIES.keys(), OTHER]


def _clean(text: str) -> list[str]:
    words = (w.strip(".,!?:;«»\"'()") for w in text.lower().replace("ё", "е").split())
    return [w for w in words if w]


def _score(entry: str, words: list[str], line: str) -> int:
    """How much of the text this entry explains; 0 = not there."""
    exact, entry = entry.startswith("="), entry.lstrip("=").replace("ё", "е")
    if " " in entry:
        found = f" {entry} " in line if exact else f" {entry}" in line
        return 100 + len(entry) if found else 0
    if exact:
        return len(entry) + 1 if entry in words else 0
    return len(entry) if any(w.startswith(entry) for w in words) else 0


def categorize(text: str) -> str:
    words = _clean(text)
    line = f" {' '.join(words)} "
    best, category = 0, OTHER
    for name, entries in CATEGORIES.items():
        if name == PEOPLE:
            continue
        for entry in entries:
            score = _score(entry, words, line)
            if score > best:
                best, category = score, name
    if best:
        return category
    return PEOPLE if any(_score(e, words, line) for e in CATEGORIES[PEOPLE]) else OTHER


def phrase_key(description: str) -> str:
    """What a correction is remembered by: the words of the description, without numbers."""
    return " ".join(w for w in _clean(description) if not w.replace(".", "").replace(",", "").isdigit())[:80]


def apply_learned(items: list, learned: dict[str, str]) -> list:
    """What the person once re-labelled keeps that label; it is stronger than any guess."""
    out = []
    for e in items:
        name = learned.get(phrase_key(e.description)) if e.kind == "expense" else None
        out.append(replace(e, category=name) if name else e)
    return out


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


# --- the user's own categories ------------------------------------------------
def _norm(text: str) -> str:
    return text.lower().replace("ё", "е")


def match_custom(description: str, custom: list[dict]) -> str | None:
    """Find the user's category by its name or hint words («садик, игрушки») at the start of a word."""
    words = [w.strip(".,!?:;«»") for w in _norm(description).split()]
    for c in custom:
        for hint in [c["name"], *c.get("keywords", "").split(",")]:
            hint = _norm(hint.strip())
            if not hint:
                continue
            if " " in hint:
                if hint in _norm(description):
                    return c["name"]
                continue
            stem = hint[:-1] if len(hint) > 4 else hint  # «аренда» also matches «аренду»
            if any(w.startswith(stem) if len(stem) > 3 else w == stem for w in words):
                return c["name"]
    return None


def apply_custom(items: list, custom: list[dict]) -> list:
    """Own categories win over the built-in guess for expenses."""
    if not custom:
        return items
    out = []
    for e in items:
        name = match_custom(e.description, custom) if e.kind == "expense" else None
        out.append(replace(e, category=name) if name else e)
    return out
