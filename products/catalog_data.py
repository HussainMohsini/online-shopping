"""Deterministic demo catalogue definition (all prices in Afghani, AFN).

Brand names are invented placeholders. 17 categories x 8 product types x 10
variants = 1,360 distinct products available; ``seed_catalog`` takes the first N.
"""

import random
from dataclasses import dataclass

DEFAULT_BRANDS = [
    "Pamir",
    "Noor",
    "Aria",
    "Safa",
    "Bamyan",
    "Kabul Star",
    "Helmand",
    "Balkh",
    "Sahar",
    "Zarin",
]
RUG_BRANDS = [
    "Herat",
    "Mazar",
    "Kunduz",
    "Kandahar",
    "Bamyan",
    "Balkh",
    "Ghazni",
    "Khost",
    "Faryab",
    "Takhar",
]
CLOTHING_COLORS = [
    "Black",
    "White",
    "Navy",
    "Grey",
    "Olive",
    "Maroon",
    "Beige",
    "Blue",
    "Green",
    "Brown",
]
BRIGHT_COLORS = [
    "Black",
    "White",
    "Red",
    "Blue",
    "Green",
    "Silver",
    "Pink",
    "Purple",
    "Orange",
    "Teal",
]


@dataclass(frozen=True)
class CategorySpec:
    name: str
    prefix: str
    blurb: str
    types: list  # (type name, min AFN, max AFN)
    options: list
    brands: list = None


CATEGORIES = [
    CategorySpec(
        "Mobile & Accessories",
        "MOB",
        "Phones and everyday accessories with local warranty support.",
        [
            ("Smartphone", 9000, 60000),
            ("Phone Case", 150, 900),
            ("Screen Protector", 100, 500),
            ("Power Bank", 1200, 4500),
            ("Wall Charger", 400, 1800),
            ("Wireless Charger", 800, 3000),
            ("Phone Stand", 200, 900),
            ("Selfie Stick", 250, 1200),
        ],
        BRIGHT_COLORS,
    ),
    CategorySpec(
        "Computers & Laptops",
        "CMP",
        "Computers and peripherals for work, study and gaming.",
        [
            ("Laptop", 25000, 90000),
            ("Wireless Mouse", 300, 1500),
            ("Keyboard", 600, 3500),
            ("Monitor", 9000, 30000),
            ("USB Flash Drive", 300, 1500),
            ("External Hard Drive", 3500, 9000),
            ("Laptop Stand", 700, 2500),
            ("Webcam", 1200, 5000),
        ],
        ["Black", "Silver", "Grey", "White", "Blue", "Red"],
    ),
    CategorySpec(
        "Audio",
        "AUD",
        "Clear sound for music, calls and film.",
        [
            ("Wireless Headphones", 1500, 9000),
            ("Earbuds", 600, 4500),
            ("Bluetooth Speaker", 1200, 8000),
            ("Soundbar", 5000, 20000),
            ("Studio Microphone", 1000, 6000),
            ("Gaming Headset", 2000, 9000),
            ("Portable Radio", 500, 2500),
            ("Car Speaker", 1500, 6000),
        ],
        BRIGHT_COLORS,
    ),
    CategorySpec(
        "Men's Clothing",
        "MEN",
        "Comfortable, durable clothing for men.",
        [
            ("T-Shirt", 300, 900),
            ("Polo Shirt", 500, 1500),
            ("Jeans", 900, 2800),
            ("Perahan Tunban Set", 1500, 5000),
            ("Winter Jacket", 2500, 9000),
            ("Hooded Sweatshirt", 1000, 3000),
            ("Dress Shirt", 700, 2200),
            ("Waistcoat", 1200, 4000),
        ],
        CLOTHING_COLORS,
    ),
    CategorySpec(
        "Women's Clothing",
        "WOM",
        "Elegant clothing for every season.",
        [
            ("Dress", 1200, 6000),
            ("Silk Scarf", 300, 1500),
            ("Blouse", 500, 2000),
            ("Maxi Skirt", 600, 2200),
            ("Cardigan", 900, 3000),
            ("Embroidered Kameez", 2000, 8000),
            ("Winter Coat", 3000, 11000),
            ("Pashmina Shawl", 1500, 7000),
        ],
        ["Black", "Maroon", "Navy", "Pink", "Purple", "Teal", "Cream", "Red", "Green", "Beige"],
    ),
    CategorySpec(
        "Footwear",
        "FTW",
        "Shoes built for comfort and long wear.",
        [
            ("Running Shoes", 1500, 6000),
            ("Leather Sandals", 600, 2500),
            ("Casual Sneakers", 1200, 4500),
            ("Leather Boots", 2500, 8000),
            ("Formal Shoes", 2000, 7000),
            ("House Slippers", 200, 900),
            ("Sports Sandals", 500, 1800),
            ("Kids School Shoes", 700, 2200),
        ],
        ["Black", "Brown", "White", "Navy", "Grey", "Beige", "Red", "Blue"],
    ),
    CategorySpec(
        "Home & Kitchen",
        "HOM",
        "Practical cookware and kitchen essentials.",
        [
            ("Cooking Pot Set", 1500, 6500),
            ("Pressure Cooker", 1800, 5500),
            ("Non-stick Frying Pan", 600, 2500),
            ("Tea Kettle", 500, 2200),
            ("Dinner Set", 2500, 9000),
            ("Thermos Flask", 500, 2000),
            ("Blender", 1800, 6500),
            ("Rice Cooker", 2200, 7500),
        ],
        ["Silver", "Black", "Red", "White", "Gold", "Green"],
    ),
    CategorySpec(
        "Furniture",
        "FUR",
        "Solid furniture for the home and office.",
        [
            ("Dining Chair", 1800, 6000),
            ("Office Chair", 4500, 18000),
            ("Wooden Table", 6000, 30000),
            ("Bookshelf", 3500, 14000),
            ("Armchair", 9000, 30000),
            ("Bed Frame", 12000, 45000),
            ("Wardrobe", 15000, 55000),
            ("TV Stand", 5000, 20000),
        ],
        ["Brown", "Black", "White", "Beige", "Grey", "Purple"],
    ),
    CategorySpec(
        "Books & Stationery",
        "BKS",
        "Books and stationery for school, office and home.",
        [
            ("Notebook", 80, 400),
            ("Ballpoint Pen Set", 60, 350),
            ("Novel", 250, 900),
            ("Dictionary", 400, 1800),
            ("School Textbook", 500, 2500),
            ("Sketchbook", 150, 700),
            ("Desk Organizer", 250, 1200),
            ("Pocket Planner", 150, 600),
        ],
        ["Blue", "Red", "Green", "Black", "Orange", "Purple", "Teal", "Brown"],
    ),
    CategorySpec(
        "Toys & Games",
        "TOY",
        "Safe, fun toys and games for children.",
        [
            ("Building Blocks", 400, 2500),
            ("Remote Control Car", 900, 4500),
            ("Jigsaw Puzzle", 250, 1200),
            ("Plush Teddy Bear", 400, 2200),
            ("Board Game", 500, 2500),
            ("Fashion Doll", 350, 1800),
            ("Toy Train Set", 1200, 5000),
            ("Art and Craft Kit", 300, 1500),
        ],
        ["Red", "Blue", "Yellow", "Green", "Pink", "Orange", "Purple"],
    ),
    CategorySpec(
        "Sports & Outdoors",
        "SPT",
        "Equipment for training, play and the outdoors.",
        [
            ("Football", 400, 1800),
            ("Volleyball", 450, 1700),
            ("Cricket Bat", 900, 6500),
            ("Yoga Mat", 400, 1800),
            ("Dumbbell Set", 1200, 6500),
            ("Badminton Racket", 500, 2800),
            ("Jump Rope", 100, 500),
            ("Camping Tent", 3500, 15000),
        ],
        ["Red", "Blue", "Green", "Orange", "Black", "Yellow", "Purple"],
    ),
    CategorySpec(
        "Beauty & Personal Care",
        "BEA",
        "Gentle personal care for the whole family.",
        [
            ("Shampoo", 150, 700),
            ("Body Lotion", 200, 900),
            ("Perfume", 600, 6500),
            ("Hair Oil", 300, 1500),
            ("Face Cream", 250, 1500),
            ("Rose Water", 150, 700),
            ("Sunscreen", 300, 1400),
            ("Liquid Hand Soap", 100, 450),
        ],
        ["Pink", "Blue", "Green", "Purple", "Orange", "Teal", "Gold"],
    ),
    CategorySpec(
        "Grocery & Food",
        "GRO",
        "Quality pantry staples and dried fruits.",
        [
            ("Basmati Rice", 450, 1800),
            ("Green Tea", 150, 600),
            ("Black Tea", 120, 500),
            ("Saffron", 600, 4500),
            ("Raisins", 200, 900),
            ("Almonds", 400, 1800),
            ("Pistachios", 600, 3000),
            ("Honey", 350, 1800),
        ],
        ["Premium Grade", "Family Pack", "Organic", "Value Pack", "Gift Box", "Export Quality"],
    ),
    CategorySpec(
        "Bags & Luggage",
        "BAG",
        "Bags and luggage for school, work and travel.",
        [
            ("Backpack", 700, 3500),
            ("Laptop Bag", 800, 3800),
            ("Travel Duffel", 900, 4200),
            ("Handbag", 800, 4500),
            ("Shoulder Bag", 600, 3200),
            ("Leather Wallet", 250, 1600),
            ("Suitcase", 3500, 12000),
            ("School Bag", 500, 2200),
        ],
        ["Black", "Navy", "Brown", "Maroon", "Olive", "Grey", "Red", "Teal"],
    ),
    CategorySpec(
        "Tools & Hardware",
        "TLS",
        "Reliable tools for the workshop and the home.",
        [
            ("Claw Hammer", 250, 1100),
            ("Screwdriver Set", 300, 1500),
            ("Adjustable Wrench", 250, 1200),
            ("Cordless Drill", 3500, 12000),
            ("Tape Measure", 80, 450),
            ("Pliers Set", 300, 1400),
            ("Tool Box", 600, 3000),
            ("Hand Saw", 250, 1200),
        ],
        ["Red", "Black", "Orange", "Blue", "Yellow", "Grey"],
    ),
    CategorySpec(
        "Carpets & Textiles",
        "TXT",
        "Hand-finished carpets and home textiles.",
        [
            ("Hand-knotted Wool Rug", 15000, 90000),
            ("Prayer Mat", 400, 2500),
            ("Kilim Runner", 3500, 18000),
            ("Cotton Bed Sheet", 800, 3200),
            ("Wool Blanket", 1500, 6500),
            ("Cushion Cover Set", 350, 1600),
            ("Curtain Panel", 700, 3200),
            ("Table Cloth", 300, 1500),
        ],
        ["Deep Red", "Navy Blue", "Forest Green", "Burgundy", "Cream", "Brown", "Teal"],
        RUG_BRANDS,
    ),
    CategorySpec(
        "Jewelry & Watches",
        "JEW",
        "Jewelry and watches, gift-ready.",
        [
            ("Silver Ring", 400, 2800),
            ("Lapis Lazuli Pendant", 600, 4500),
            ("Gold-plated Necklace", 900, 6000),
            ("Bracelet", 300, 2500),
            ("Earrings", 250, 2200),
            ("Wrist Watch", 1200, 12000),
            ("Cufflinks", 300, 1500),
            ("Pearl Set", 1500, 9000),
        ],
        ["Silver", "Gold", "Black", "Blue", "Red", "White", "Green"],
    ),
]

VARIANTS_PER_TYPE = 10

# Storefront catalogue prices are half the original demo ranges (more realistic AFN).
PRICE_SCALE = 0.5


def round_afn(value):
    """Round to a price a shopkeeper would actually set."""
    step = 5 if value < 500 else 10 if value < 5000 else 50
    return max(step, int(round(value / step)) * step)


def build_catalog(count):
    """Yield up to ``count`` product dicts, interleaving categories."""
    total = len(CATEGORIES) * len(CATEGORIES[0].types) * VARIANTS_PER_TYPE
    for n in range(min(count, total)):
        cat = CATEGORIES[n % len(CATEGORIES)]
        k = n // len(CATEGORIES)
        type_index, variant = k % len(cat.types), k // len(cat.types)
        type_name, low, high = cat.types[type_index]
        brand = (cat.brands or DEFAULT_BRANDS)[variant]
        option_index = (variant + type_index) % len(cat.options)
        option = cat.options[option_index]
        sku = f"{cat.prefix}-{type_index + 1:02d}{variant + 1:02d}"
        rng = random.Random(sku)
        roll = rng.random()
        stock = 0 if roll < 0.04 else rng.randint(1, 5) if roll < 0.14 else rng.randint(6, 250)
        name = f"{brand} {type_name} - {option}"
        yield {
            "category": cat,
            "sku": sku,
            "name": name,
            "price": round_afn(rng.uniform(low, high) * PRICE_SCALE),
            "stock": stock,
            "description": f"{name}. {cat.blurb}\nBrand: {brand}. Option: {option}.",
            "photo_type": type_name,
        }
