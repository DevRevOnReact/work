"""Display geography of a listing, independent of candidate work eligibility."""
import re
from typing import Any, Literal

from .domain import _countries, _EEA

RegionFilter = Literal["", "EMEA", "EUROPE", "USA", "CANADA", "ASIA", "OTHER"]
REGIONS = ("EMEA", "EUROPE", "USA", "CANADA", "ASIA", "OTHER")
EUROPE = _EEA | {"united kingdom", "switzerland", "serbia", "ukraine", "belarus", "moldova", "albania", "montenegro", "north macedonia", "bosnia"}
EMEA = {"georgia", "armenia", "azerbaijan", "turkey", "israel", "uae", "south africa", "egypt", "nigeria", "kenya", "ghana", "morocco", "saudi arabia", "qatar"}
ASIA = {"india", "japan", "singapore", "china", "south korea", "indonesia", "philippines", "thailand",
        "vietnam", "malaysia", "taiwan", "pakistan", "bangladesh", "sri lanka", "nepal", "kazakhstan"}
CODES = {"us": "united states", "usa": "united states", "ca": "canada", "can": "canada",
    "gb": "united kingdom", "gbr": "united kingdom", "de": "germany", "deu": "germany", "fr": "france",
    "es": "spain", "pt": "portugal", "pl": "poland", "nl": "netherlands", "it": "italy", "se": "sweden",
    "ge": "georgia", "am": "armenia", "tr": "turkey", "il": "israel", "ae": "uae", "za": "south africa",
    "in": "india", "ind": "india", "jp": "japan", "sg": "singapore", "cn": "china", "kr": "south korea",
    "ph": "philippines", "vn": "vietnam", "id": "indonesia", "my": "malaysia", "th": "thailand"}
EXTRA = {"china": r"china|китай", "south korea": r"south korea|republic of korea|южная корея",
    "indonesia": r"indonesia|индонезия", "philippines": r"philippines|филиппины", "thailand": r"thailand|таиланд",
    "vietnam": r"viet ?nam|вьетнам", "malaysia": r"malaysia|малайзия", "taiwan": r"taiwan|тайвань",
    "pakistan": r"pakistan|пакистан", "bangladesh": r"bangladesh|бангладеш", "sri lanka": r"sri lanka|шри.ланка",
    "nepal": r"nepal|непал", "kazakhstan": r"kazakhstan|казахстан"}
EXTRA.update({name: re.escape(name) for name in (EUROPE | EMEA)})
CITIES = {"USA": r"new york(?: city)?|san francisco|los angeles|seattle|boston|austin|chicago|atlanta|california|texas",
    "EMEA": r"dubai|abu dhabi|doha|riyadh|nairobi|lagos|cape town|johannesburg|tbilisi|batumi|yerevan|istanbul|tel aviv",
    "CANADA": r"toronto|montr[eé]al|vancouver|ottawa|calgary|ontario|qu[eé]bec|british columbia",
    "EUROPE": r"london|berlin|paris|amsterdam|madrid|barcelona|lisbon|stockholm|warsaw|prague|vienna|dublin|copenhagen",
    "ASIA": r"tokyo|seoul|beijing|shanghai|hong kong|bangalore|bengaluru|mumbai|hyderabad|new delhi|bangkok|jakarta|manila"}


def listing_regions(job: dict[str, Any]) -> list[str]:
    restrictions = job.get("remote_countries")
    structured = isinstance(restrictions, list)
    if structured:
        if not restrictions:
            return ["OTHER"]  # Explicit worldwide scope is not a country restriction.
        text = "\n".join(str(value) for value in restrictions)
        countries = {CODES.get(str(value).casefold(), "") for value in restrictions}
    else:
        text = str(job.get("location") or "")
        countries = set()
    countries |= _countries(text)
    us_label = re.search(r"\bUS(?:A)?\b|U\.S\.", text) or re.search(r"united states|сша|\busa\b|\bus[ -]only\b", text, re.I)
    if not structured and not us_label:
        countries.discard("united states")  # Do not classify the pronoun in e.g. "Work with us".
    countries |= {name for name, pattern in EXTRA.items() if re.search(r"(?<!\w)(?:" + pattern + r")(?!\w)", text, re.I)}
    regions = set()
    if re.search(r"\bEMEA\b|middle east|африк|ближний восток|\bafrica\b", text, re.I) or countries & EMEA:
        regions.add("EMEA")
    if re.search(r"\beurope(?:an union)?\b|\bEU\b|\bEEA\b|европ", text, re.I) or countries & EUROPE:
        regions.add("EUROPE")
    if "united states" in countries or re.search(r"\bU\.?S\.?A?\.?\b|united states", text):
        regions.add("USA")
    if "canada" in countries:
        regions.add("CANADA")
    if countries & ASIA or re.search(r"\bASIA\b|\bAPAC\b|\bAPJ\b|азия|азиат", text, re.I):
        regions.add("ASIA")
    if not regions and not structured and not (countries - {""}):
        if re.search(r"ontario|qu[eé]bec|british columbia", text, re.I):
            regions.add("CANADA")
        elif re.search(r"\b(?:california|texas)\b", text, re.I):
            regions.add("USA")
        else:
            regions |= {key for key, pattern in CITIES.items() if re.search(r"(?<!\w)(?:" + pattern + r")(?!\w)", text, re.I)}
    # Mixed listings can occupy several sections. Company office addresses and
    # technology names in descriptions never determine the display region.
    return [region for region in REGIONS if region in regions] or ["OTHER"]
