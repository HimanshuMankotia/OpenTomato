"""Editable sample inventory. Coordinates are demo pickup pins, never user GPS."""

import argparse
import json
import secrets
from pathlib import Path
from uuid import uuid4

from psycopg.types.json import Jsonb

from tomato.accounts import config, digest

# city, locality, initial pickup, fictional restaurant, photo, menu in whole INR
SAMPLES = [
    (
        "Bengaluru",
        "Indiranagar",
        12.9784,
        77.6408,
        "Dose & Co",
        0,
        "Masala dosa:115|Ghee podi dosa:145|Filter coffee:55|Thatte idli:85",
    ),
    (
        "Bengaluru",
        "Koramangala",
        12.9354,
        77.6144,
        "Garden Dum",
        1,
        "Veg biryani:215|Paneer biryani:245|Chicken biryani:275|Boondi raita:55",
    ),
    (
        "Bengaluru",
        "Church Street",
        12.9753,
        77.6046,
        "Brick Oven Club",
        2,
        "Margherita pizza:245|Mushroom pizza:315|Garlic bread:105|Lime soda:65",
    ),
    (
        "Bengaluru",
        "HSR Layout",
        12.9121,
        77.6446,
        "Momo Lane",
        3,
        "Veg momos:135|Chicken momos:165|Chilli noodles:195|Iced tea:70",
    ),
    (
        "Bengaluru",
        "Jayanagar",
        12.9285,
        77.5837,
        "Tiffin House",
        4,
        "Idli sambar:85|Medu vada:65|Masala dosa:105|Filter coffee:50",
    ),
    (
        "Mumbai",
        "Dadar",
        19.0181,
        72.8422,
        "Shivaji Snacks",
        5,
        "Vada pav:45|Cheese vada pav:75|Misal pav:135|Cutting chai:25",
    ),
    (
        "Mumbai",
        "Juhu",
        19.0972,
        72.8274,
        "Butter & Pav",
        6,
        "Pav bhaji:165|Cheese pav bhaji:215|Tawa pulao:175|Extra pav:35",
    ),
    (
        "Mumbai",
        "Bandra West",
        19.0605,
        72.8362,
        "Toast Society",
        7,
        "Paneer sandwich:175|Bombay sandwich:135|Cold coffee:95|Chilli toast:125",
    ),
    (
        "Mumbai",
        "Lower Parel",
        18.9944,
        72.8258,
        "Mill Yard Pizza",
        2,
        "Basil pizza:290|Paneer pizza:320|Pesto pasta:260|Garlic bread:125",
    ),
    (
        "Mumbai",
        "Andheri West",
        19.1365,
        72.8295,
        "Konkan Spice",
        8,
        "Butter chicken:295|Chicken biryani:270|Garlic naan:65|Sol kadhi:85",
    ),
    (
        "Delhi",
        "Connaught Place",
        28.6315,
        77.2167,
        "Circle Kitchen",
        8,
        "Butter chicken:345|Paneer tikka:255|Dal makhani:210|Butter naan:55",
    ),
    (
        "Delhi",
        "Karol Bagh",
        28.6518,
        77.1901,
        "Bhature Bazaar",
        9,
        "Chole bhature:150|Stuffed kulcha:130|Chole rice:155|Sweet lassi:85",
    ),
    (
        "Delhi",
        "Lajpat Nagar",
        28.5704,
        77.2433,
        "Rajma Room",
        10,
        "Rajma rice:155|Kadhi rice:150|Aloo paratha:95|Curd:45",
    ),
    (
        "Delhi",
        "Chandni Chowk",
        28.6562,
        77.2301,
        "Gali Chaat",
        11,
        "Aloo chaat:105|Papdi chaat:120|Dahi bhalla:135|Jalebi:75",
    ),
    (
        "Delhi",
        "Hauz Khas",
        28.5494,
        77.2001,
        "Steam Basket",
        3,
        "Veg momos:140|Chicken momos:175|Tandoori momos:185|Chilli potato:165",
    ),
    (
        "Hyderabad",
        "Banjara Hills",
        17.4133,
        78.4474,
        "Deccan Dum",
        12,
        "Chicken dum biryani:295|Mutton biryani:385|Veg biryani:235|Mirchi ka salan:65",
    ),
    (
        "Hyderabad",
        "Madhapur",
        17.4488,
        78.3915,
        "Copper Handi",
        13,
        "Paneer butter masala:255|Dal tadka:195|Jeera rice:145|Garlic naan:65",
    ),
    (
        "Hyderabad",
        "Charminar",
        17.3616,
        78.4747,
        "Old City Grill",
        14,
        "Chicken kebab:255|Seekh kebab:280|Paneer tikka:225|Rumali roti:50",
    ),
    (
        "Hyderabad",
        "Secunderabad",
        17.4399,
        78.4983,
        "Rose & Saffron",
        15,
        "Gulab jamun:95|Double ka meetha:125|Apricot delight:155|Irani chai:45",
    ),
    (
        "Hyderabad",
        "Gachibowli",
        17.4401,
        78.3489,
        "Saffron Rice Club",
        1,
        "Veg biryani:205|Paneer biryani:240|Chicken biryani:280|Onion raita:55",
    ),
]


def generate(directory):
    directory.mkdir(parents=True, exist_ok=True)
    records = []
    lines = []
    for index, (city, area, _, _, name, *_) in enumerate(SAMPLES):
        email = f"kitchen-{secrets.token_hex(6)}@opentomato.demo"
        password = secrets.token_urlsafe(24)
        salt = secrets.token_bytes(16)
        records.append([index, str(uuid4()), email, salt.hex(), digest(password, salt).hex()])
        lines.append(f"{name} ({city}, {area}) | {email} | {password}")
    with (directory / "kitchens.txt").open("x", encoding="utf-8") as out:
        out.write("\n".join(lines) + "\n")
    for part in range(2):
        with (directory / f"KITCHENS_{part + 1}").open("x", encoding="utf-8") as out:
            json.dump(records[part * 10 : part * 10 + 10], out, separators=(",", ":"))


def seed(c):
    settings = config()
    for actor in settings.get("users", {}).values():
        if "sample" not in actor:
            continue
        seed_kitchen(c, settings["fleet"], actor["id"], SAMPLES[actor["sample"]])


def seed_kitchen(c, fleet, uid, sample):
    city, area, lat, lng, name, photo, dishes = sample
    menu = [
        {"name": dish, "price": int(price)}
        for dish, price in (entry.split(":") for entry in dishes.split("|"))
    ]
    c.execute(
        """INSERT INTO actors(id,fleet,role,lat,lng) VALUES (%s,%s,'restaurant',%s,%s)
                 ON CONFLICT DO NOTHING""",
        (uid, fleet, lat, lng),
    )
    c.execute(
        """INSERT INTO kitchens(id,name,city,area,photo,menu)
                 VALUES (%s,%s,%s,%s,%s,%s) ON CONFLICT DO NOTHING""",
        (uid, name, city, area, photo, Jsonb(menu)),
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("private_directory", type=Path)
    generate(parser.parse_args().private_directory)
