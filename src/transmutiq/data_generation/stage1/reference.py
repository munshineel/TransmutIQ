"""Static reference data for the fictional NordWerk GmbH world.

Everything here is invented. Person names are combinations of common first and
last names and do not describe real people. Company names are composed from
generic words; any resemblance to a real business is coincidental. Banks are
fictional, all e-mail domains use the reserved ``.example`` top-level domain
(RFC 2606), and phone numbers use reserved/fictional ranges.
"""

from __future__ import annotations

from decimal import Decimal

from transmutiq.data_generation.models import SupplierCategory as Cat

COMPANY = {
    "company_id": "NW01",
    "legal_name": "NordWerk GmbH",
    "legal_form": "GmbH",
    "street": "Hafenkante 27",
    "postal_code": "28217",
    "city": "Bremen",
    "country": "DE",
    "vat_id_first8": "29384756",
    "commercial_register": "Amtsgericht Bremen, HRB 00000 (fiktiv)",
    "industry_code": "28.29",
    "industry_description": "Herstellung von Maschinen und Antriebskomponenten (fiktive Zuordnung nach WZ 2008)",
    "founded_year": 1987,
    "employees_total": 640,
    "email_domain": "nordwerk-gmbh.example",
}

FIRST_NAMES = [
    "Anna", "Lukas", "Sophie", "Jonas", "Marie", "Felix", "Laura", "Paul", "Lea", "Tim",
    "Julia", "Jan", "Katharina", "Niklas", "Sarah", "Moritz", "Lisa", "David", "Hannah", "Simon",
    "Elif", "Mehmet", "Ayse", "Marek", "Olga", "Tobias", "Nina", "Stefan", "Claudia", "Martin",
    "Sabine", "Thomas", "Petra", "Andreas", "Birgit", "Frank", "Ines", "Kai", "Miriam", "Ole",
]
LAST_NAMES = [
    "Hoffmann", "Becker", "Schulz", "Wagner", "Richter", "Neumann", "Schmitt", "Krüger", "Weber",
    "Meyer", "Fischer", "Wolf", "Schröder", "Koch", "Bauer", "Klein", "Hartmann", "Lange", "Werner",
    "Krause", "Lehmann", "Köhler", "Yilmaz", "Kowalski", "Brandt", "Vogel", "Jansen", "Peters",
    "Friedrich", "Böhm", "Sommer", "Engel", "Kühn", "Pohl", "Franke", "Albrecht", "Lorenz", "Heinrich",
]
FOREIGN_CONTACT_NAMES = {
    "AT": ["Florian Gruber", "Theresa Huber", "Lukas Pichler"],
    "NL": ["Daan de Vries", "Sanne Bakker", "Pieter Visser"],
    "FR": ["Camille Laurent", "Julien Moreau", "Élodie Girard"],
    "IT": ["Giulia Romano", "Marco Ricci", "Chiara Esposito"],
    "PL": ["Katarzyna Nowak", "Piotr Wiśniewski", "Agnieszka Zielińska"],
    "CZ": ["Tomáš Novák", "Petra Dvořáková", "Jan Svoboda"],
    "DK": ["Mette Nielsen", "Søren Jensen", "Freja Hansen"],
    "CH": ["Reto Meier", "Andrea Keller", "Urs Brunner"],
    "GB": ["Oliver Bennett", "Charlotte Hughes", "James Whitfield"],
}

# country -> list of (city, postal codes, streets)
CITIES: dict[str, list[tuple[str, list[str], list[str]]]] = {
    "DE": [
        ("Bremen", ["28195", "28217", "28309"], ["Überseering", "Hafenstraße", "Am Wall", "Weserufer"]),
        ("Hamburg", ["20457", "21079", "22113"], ["Großer Grasbrook", "Billstraße", "Neuländer Kamp", "Ausschläger Weg"]),
        ("Hannover", ["30159", "30179", "30519"], ["Am Kanal", "Vahrenwalder Straße", "Hildesheimer Straße"]),
        ("Dortmund", ["44135", "44147", "44263"], ["Werkstraße", "Huckarder Straße", "Phoenixseestraße"]),
        ("Duisburg", ["47051", "47119", "47229"], ["Hafenstraße", "Ruhrorter Straße", "Gewerbepark Nord"]),
        ("Stuttgart", ["70173", "70376", "70565"], ["Industriestraße", "Pragstraße", "Vaihinger Markt"]),
        ("Nürnberg", ["90402", "90431", "90451"], ["Lorenzer Platz", "Fürther Straße", "Südring"]),
        ("Leipzig", ["04109", "04129", "04356"], ["Messeallee", "Maximilianallee", "Torgauer Straße"]),
        ("Bielefeld", ["33602", "33609", "33719"], ["Niedermühlenkamp", "Eckendorfer Straße", "Ostring"]),
        ("Kiel", ["24103", "24106", "24145"], ["Holstenbrücke", "Wik-Hafen", "Ostring"]),
        ("Köln", ["50667", "50829", "51063"], ["Rheinuferstraße", "Industriestraße", "Deutz-Mülheimer Straße"]),
        ("München", ["80331", "80807", "81829"], ["Landsberger Straße", "Frankfurter Ring", "Messestadt"]),
        ("Mannheim", ["68159", "68169", "68219"], ["Hafenstraße", "Industriestraße", "Neckarauer Straße"]),
        ("Osnabrück", ["49074", "49084", "49090"], ["Hafenringstraße", "Pagenstecherstraße", "Fürstenauer Weg"]),
        ("Chemnitz", ["09111", "09114", "09131"], ["Annaberger Straße", "Blankenauer Straße", "Neefestraße"]),
        ("Kassel", ["34117", "34123", "34127"], ["Sandershäuser Straße", "Wolfhager Straße", "Industriepark"]),
    ],
    "AT": [("Linz", ["4020", "4030"], ["Industriezeile", "Wiener Straße"]), ("Graz", ["8010", "8020"], ["Puchstraße", "Lastenstraße"])],
    "NL": [("Rotterdam", ["3011 AB", "3089 KM"], ["Waalhaven", "Coolsingel"]), ("Eindhoven", ["5611 AZ", "5652 AH"], ["Hurksestraat", "Zernikestraat"])],
    "FR": [("Strasbourg", ["67000", "67100"], ["Rue du Port", "Route du Rhin"]), ("Lyon", ["69007", "69009"], ["Rue de Gerland", "Quai Rambaud"])],
    "IT": [("Milano", ["20121", "20139"], ["Via Toscana", "Via Rubattino"]), ("Brescia", ["25121", "25126"], ["Via Dalmazia", "Via Orzinuovi"])],
    "PL": [("Poznań", ["60-101", "61-131"], ["ul. Głogowska", "ul. Krańcowa"]), ("Wrocław", ["50-001", "53-611"], ["ul. Robotnicza", "ul. Strzegomska"])],
    "CZ": [("Plzeň", ["301 00", "326 00"], ["Průmyslová", "Nádražní"]), ("Brno", ["602 00", "614 00"], ["Vídeňská", "Hájecká"])],
    "DK": [("Aarhus", ["8000", "8200"], ["Havnegade", "Industrivej"])],
    "CH": [("Basel", ["4051", "4057"], ["Hochbergerstrasse", "Klybeckstrasse"]), ("Winterthur", ["8400", "8404"], ["Zürcherstrasse", "Industriestrasse"])],
    "GB": [("Birmingham", ["B4 6AT", "B11 2LH"], ["Industrial Road", "Fazeley Street"]), ("Leeds", ["LS1 4DY", "LS9 0RU"], ["Kirkstall Road", "Cross Green Lane"])],
}

FOREIGN_COUNTRY_WEIGHTS: list[tuple[str, int]] = [
    ("AT", 5), ("NL", 4), ("PL", 4), ("CZ", 3), ("FR", 3), ("IT", 3), ("DK", 1), ("CH", 3), ("GB", 2),
]
COUNTRY_CURRENCY = {"CH": "CHF", "GB": "GBP"}  # all others EUR
COUNTRY_LEGAL_FORMS = {
    "DE": ["GmbH", "GmbH", "GmbH & Co. KG", "KG", "AG", "e.K."],
    "AT": ["GmbH", "GesmbH"], "NL": ["B.V."], "FR": ["SAS", "SARL"], "IT": ["S.r.l.", "S.p.A."],
    "PL": ["Sp. z o.o."], "CZ": ["s.r.o."], "DK": ["ApS", "A/S"], "CH": ["AG", "GmbH"], "GB": ["Ltd"],
}
IBAN_LENGTHS = {"DE": 22, "AT": 20, "NL": 18, "FR": 27, "IT": 27, "PL": 28, "CZ": 24, "DK": 18, "CH": 21, "GB": 22}

# Fictional banks: (name, 4-letter BIC prefix) per country.
BANKS: dict[str, list[tuple[str, str]]] = {
    "DE": [
        ("Hanseatische Gewerbebank eG (fiktiv)", "HGWB"), ("Nordsee Handelsbank AG (fiktiv)", "NSHB"),
        ("Süddeutsche Industriebank AG (fiktiv)", "SDIB"), ("Rhein-Ruhr Sparkasse (fiktiv)", "RRSK"),
        ("Mittelstandsbank Weser eG (fiktiv)", "MBWE"), ("Elbtal Volksbank eG (fiktiv)", "ETVB"),
    ],
    "AT": [("Donau Gewerbebank AG (fiktiv)", "DGWB")], "NL": [("Maas Handelsbank N.V. (fiktiv)", "MHBN")],
    "FR": [("Banque Rhénane SA (fictive)", "BRHN")], "IT": [("Banca Padana S.p.A. (fittizia)", "BPAD")],
    "PL": [("Bank Warta S.A. (fikcyjny)", "BWAR")], "CZ": [("Vltava Banka a.s. (fiktivní)", "VLTB")],
    "DK": [("Kattegat Bank A/S (fiktiv)", "KTGB")], "CH": [("Rheinbank Basel AG (fiktiv)", "RHBB")],
    "GB": [("Midlands Trade Bank plc (fictional)", "MTBK")],
}

# Name stems per category: (stem, optional trading name pattern)
SUPPLIER_STEMS: dict[Cat, list[str]] = {
    Cat.RAW_MATERIALS: ["Stahlhandel", "Metallhandel", "Aluminiumwerk", "Kupferhandel", "Rohstoffe", "Blechcenter"],
    Cat.COMPONENTS: ["Präzisionsteile", "Antriebstechnik", "Elektrotechnik", "Kunststofftechnik", "Hydraulik", "Lagertechnik", "Sensorik", "Dichtungstechnik"],
    Cat.MRO: ["Industriebedarf", "Werkzeughandel", "Arbeitsschutz", "Schmierstoffe", "Technischer Handel"],
    Cat.LOGISTICS: ["Logistik", "Spedition", "Transporte", "Frachtdienst"],
    Cat.IT_SERVICES: ["IT-Service", "Systemhaus", "Software & Beratung", "Datentechnik"],
    Cat.PACKAGING: ["Verpackungen", "Kartonagen", "Palettenwerk", "Folientechnik"],
    Cat.ENERGY: ["Energievertrieb", "Stadtwerke-Partner", "Gasversorgung"],
    Cat.FACILITY_SERVICES: ["Gebäudedienste", "Facility Management", "Sicherheitsdienst", "Gebäudetechnik"],
    Cat.OFFICE_SUPPLIES: ["Bürobedarf", "Büroservice", "Druck & Papier"],
    Cat.CATERING: ["Großküchenbedarf", "Frischedienst", "Lebensmittelhandel"],
}
FOREIGN_STEMS: dict[str, list[str]] = {
    "AT": ["Metallwerke", "Antriebe", "Kunststoff"], "NL": ["Logistics", "Packaging", "Components"],
    "FR": ["Composants", "Métallurgie", "Emballages"], "IT": ["Meccanica", "Componenti", "Acciai"],
    "PL": ["Metal", "Komponenty", "Logistyka"], "CZ": ["Strojírny", "Komponenty", "Kovovýroba"],
    "DK": ["Hydraulik", "Teknik"], "CH": ["Präzision", "Messtechnik", "Antriebe"],
    "GB": ["Engineering", "Precision Components", "Industrial Supplies"],
}
NAME_PREFIXES = [
    "Brenner", "Kessler", "Ostwind", "Lindqvist", "Thalberg", "Vogt & Söhne", "Datenwerk", "Grünfeld",
    "Hollmann", "Sauber & Co.", "Albers", "Nordlicht", "Weserland", "Falkenrath", "Morgenstern",
    "Eichholz", "Rheintal", "Hansen & Partner", "Steinbach", "Lohmann", "Wiesner", "Kranich",
    "Seewald", "Berghoff", "Mühlenkamp", "Rautenberg", "Fehrmann", "Ostermann", "Silbermann",
    "Taubert", "Wendland", "Keppler", "Burgdorf", "Elbing", "Hagedorn", "Ilse", "Jürgens",
    "Kampmann", "Lindemann", "Marquardt", "Nolte", "Overbeck", "Pahl", "Quast", "Reinhold",
    "Sander", "Tegtmeyer", "Uhlig", "Vollmer", "Westphal", "Zeller", "Ahrens", "Brinkmann",
    "Claasen", "Dreyer", "Ehlers", "Freese", "Gerdes", "Harms", "Iwersen", "Janssen", "Kruse",
]
FOREIGN_PREFIXES = [
    "Alpen", "Danubia", "Vistula", "Moravia", "Lago", "Rhône", "Zuiderzee", "Kattegat", "Helvetia",
    "Midland", "Pennine", "Tatra", "Carinthia", "Adria", "Brabant", "Lorraine", "Bohemia", "Jura",
]

# category -> list of (material description, unit, unit price range EUR, quantity range)
ITEM_CATALOG: dict[Cat, list[tuple[str, str, tuple[str, str], tuple[int, int]]]] = {
    Cat.RAW_MATERIALS: [
        ("Stahlblech S235JR 2 mm", "t", ("850", "1150"), (2, 30)),
        ("Aluminiumprofil EN AW-6060", "m", ("9", "16"), (100, 1200)),
        ("Rundstahl C45 Ø 40 mm", "t", ("980", "1320"), (1, 12)),
        ("Kupferband Cu-ETP 0,5 mm", "kg", ("8", "13"), (100, 900)),
    ],
    Cat.COMPONENTS: [
        ("Kugellager 6204-2RS", "Stk", ("4", "9"), (200, 2000)),
        ("Steuerplatine Typ K7", "Stk", ("38", "75"), (20, 400)),
        ("Spritzgussgehäuse PA6-GF30", "Stk", ("2", "6"), (500, 5000)),
        ("Getriebemotor 0,75 kW", "Stk", ("310", "460"), (2, 40)),
        ("Hydraulikzylinder HZ-50", "Stk", ("180", "290"), (4, 60)),
        ("Induktiver Sensor M12", "Stk", ("18", "34"), (50, 600)),
        ("O-Ring-Sortiment NBR 70", "Satz", ("25", "48"), (10, 120)),
    ],
    Cat.MRO: [
        ("Hydrauliköl HLP 46 (200-l-Fass)", "Fass", ("380", "520"), (1, 12)),
        ("Schutzhandschuhe EN 388", "Paar", ("2", "5"), (200, 1500)),
        ("Spiralbohrer-Satz HSS-Co", "Satz", ("55", "120"), (5, 60)),
        ("Schweißdraht SG2 1,0 mm", "Spule", ("28", "45"), (10, 120)),
    ],
    Cat.LOGISTICS: [
        ("LKW-Transport Bremen–München", "Tour", ("900", "1600"), (1, 12)),
        ("Seefracht-Vorlauf Hafen Bremerhaven", "Container", ("420", "780"), (1, 8)),
        ("Expresszustellung Ersatzteile", "Sendung", ("85", "240"), (2, 30)),
    ],
    Cat.IT_SERVICES: [
        ("Wartung ERP-Schnittstelle", "Std", ("95", "140"), (8, 80)),
        ("Lizenzgebühr MES-Software (Monat)", "Monat", ("1200", "2600"), (1, 1)),
        ("Netzwerk-Support Werk Bremen", "Std", ("85", "125"), (4, 40)),
    ],
    Cat.PACKAGING: [
        ("Wellpappkarton 600×400×400", "Stk", ("1", "3"), (1000, 8000)),
        ("Europalette neu (EPAL)", "Stk", ("14", "22"), (50, 400)),
        ("Stretchfolie 23 µm", "Rolle", ("12", "19"), (20, 200)),
    ],
    Cat.ENERGY: [
        ("Erdgas Prozesswärme", "MWh", ("45", "85"), (40, 400)),
        ("Strom Grundlast Werk Bremen", "MWh", ("95", "160"), (60, 500)),
    ],
    Cat.FACILITY_SERVICES: [
        ("Unterhaltsreinigung Werkhalle", "Monat", ("2800", "4200"), (1, 1)),
        ("Werkschutz Nachtdienst", "Std", ("26", "38"), (60, 400)),
        ("Wartung Lüftungsanlage", "Pauschal", ("650", "1400"), (1, 2)),
    ],
    Cat.OFFICE_SUPPLIES: [
        ("Kopierpapier A4 80 g", "Karton", ("18", "29"), (10, 120)),
        ("Tonerkartusche Laserdrucker", "Stk", ("45", "110"), (2, 30)),
    ],
    Cat.CATERING: [
        ("Kantinenlebensmittel Frischware", "Lieferung", ("380", "1450"), (1, 4)),
        ("Brot- und Backwaren Kantine", "Lieferung", ("120", "480"), (1, 6)),
    ],
}
GOODS_CATEGORIES = [Cat.RAW_MATERIALS, Cat.COMPONENTS, Cat.MRO, Cat.PACKAGING, Cat.OFFICE_SUPPLIES, Cat.CATERING]
SERVICE_CATEGORIES = [Cat.LOGISTICS, Cat.IT_SERVICES, Cat.ENERGY, Cat.FACILITY_SERVICES]
CATEGORY_WEIGHTS: dict[Cat, int] = {
    Cat.RAW_MATERIALS: 14, Cat.COMPONENTS: 26, Cat.MRO: 12, Cat.PACKAGING: 8, Cat.OFFICE_SUPPLIES: 4,
    Cat.CATERING: 3, Cat.LOGISTICS: 10, Cat.IT_SERVICES: 8, Cat.ENERGY: 4, Cat.FACILITY_SERVICES: 7,
}

# Payment terms: code -> (German text, English text, days, discount pct, discount days)
PAYMENT_TERMS: dict[str, tuple[str, str, int, Decimal, int]] = {
    "NET14": ("Zahlbar innerhalb von 14 Tagen ohne Abzug", "Payable within 14 days net", 14, Decimal("0"), 0),
    "NET30": ("Zahlbar innerhalb von 30 Tagen ohne Abzug", "Payable within 30 days net", 30, Decimal("0"), 0),
    "NET45": ("Zahlbar innerhalb von 45 Tagen ohne Abzug", "Payable within 45 days net", 45, Decimal("0"), 0),
    "NET60": ("Zahlbar innerhalb von 60 Tagen ohne Abzug", "Payable within 60 days net", 60, Decimal("0"), 0),
    "2/14NET30": (
        "14 Tage 2 % Skonto, 30 Tage netto", "2% discount within 14 days, 30 days net", 30, Decimal("0.02"), 14,
    ),
    "3/10NET45": (
        "10 Tage 3 % Skonto, 45 Tage netto", "3% discount within 10 days, 45 days net", 45, Decimal("0.03"), 10,
    ),
}
PAYMENT_TERMS_WEIGHTS = [("NET30", 34), ("2/14NET30", 22), ("NET45", 14), ("NET14", 10), ("NET60", 12), ("3/10NET45", 8)]

# Monthly invoice volume weights (Jan..Dec): quarter-end and December peaks, August holiday dip.
MONTH_WEIGHTS = [8, 9, 11, 9, 9, 11, 8, 6, 10, 10, 11, 13]
WAREHOUSES = ["WH-BRE-01 Hauptlager Bremen", "WH-BRE-02 Rohmateriallager", "WH-BRE-03 Ersatzteillager"]
