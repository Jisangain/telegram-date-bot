"""Countries: typed names or codes, flags, and which country a location is in (offline, from the
GeoNames list of cities, so no coordinates ever leave the server)."""
from __future__ import annotations

import math
import unicodedata

import geonamescache
import pycountry

# names people actually type, mapped to ISO codes
ALIASES = {
    "uk": "GB", "britain": "GB", "great britain": "GB", "england": "GB", "scotland": "GB", "wales": "GB",
    "northern ireland": "GB", "usa": "US", "america": "US", "united states of america": "US", "us": "US",
    "uae": "AE", "emirates": "AE", "ksa": "SA", "saudi": "SA", "bharat": "IN", "hindustan": "IN",
    "holland": "NL", "burma": "MM", "swaziland": "SZ", "ivory coast": "CI", "cape verde": "CV",
    "east timor": "TL", "drc": "CD", "congo kinshasa": "CD", "congo brazzaville": "CG", "korea": "KR",
    "kosovo": "XK", "macedonia": "MK", "czech republic": "CZ", "turkey": "TR", "vatican": "VA",
}
# shorter, everyday names than the ISO ones
DISPLAY = {
    "BO": "Bolivia", "BN": "Brunei", "CD": "DR Congo", "CG": "Congo", "CZ": "Czechia", "FM": "Micronesia",
    "GB": "United Kingdom", "IR": "Iran", "KP": "North Korea", "KR": "South Korea", "LA": "Laos",
    "MD": "Moldova", "MK": "North Macedonia", "PS": "Palestine", "RU": "Russia", "SY": "Syria",
    "TR": "Türkiye", "TW": "Taiwan", "TZ": "Tanzania", "US": "United States", "VA": "Vatican City",
    "VE": "Venezuela", "VN": "Vietnam", "XK": "Kosovo",
}


def _norm(text: str) -> str:
    text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    return " ".join(text.lower().replace(".", "").replace(",", " ").replace("'", "").split())


def _build_index() -> dict[str, str]:
    index: dict[str, str] = {}
    for c in pycountry.countries:
        for attr in ("alpha_2", "alpha_3", "name", "official_name", "common_name"):
            value = getattr(c, attr, None)
            if value:
                index.setdefault(_norm(value), c.alpha_2)
    for code, name in DISPLAY.items():
        index[_norm(name)] = code
    index.update({_norm(k): v for k, v in ALIASES.items()})
    return index


_INDEX = _build_index()


def name(code: str) -> str | None:
    code = (code or "").upper()
    if code in DISPLAY:
        return DISPLAY[code]
    c = pycountry.countries.get(alpha_2=code)
    return (getattr(c, "common_name", None) or c.name) if c else None


def flag(code: str) -> str:
    return "".join(chr(0x1F1E6 + ord(ch) - ord("A")) for ch in code.upper())


def label(code: str) -> str:
    return f"{flag(code)} {name(code)}"


def lookup(text: str, limit: int = 4) -> list[str]:
    """Country codes that match what someone typed: one for an exact name or code, a few
    guesses otherwise, none if nothing is close."""
    q = _norm(text or "")
    if not q or len(q) > 60:
        return []
    if q in _INDEX:
        return [_INDEX[q]]
    if len(q) < 3:
        return []
    try:
        found = pycountry.countries.search_fuzzy(q)
    except LookupError:
        found = []
    codes = []
    for c in found:
        if c.alpha_2 not in codes:
            codes.append(c.alpha_2)
    return codes[:limit]


_CITIES: list[tuple[float, float, str]] | None = None


def _cities() -> list[tuple[float, float, str]]:
    global _CITIES
    if _CITIES is None:
        _CITIES = [(math.radians(c["latitude"]), math.radians(c["longitude"]), c["countrycode"])
                   for c in geonamescache.GeonamesCache().get_cities().values()]
    return _CITIES


def from_coordinates(lat: float, lon: float, max_km: float = 300) -> str | None:
    """Country of the nearest town of 15,000+ people, or None if there's none within max_km
    (at sea, say). Can be wrong right at a border."""
    la, lo = math.radians(lat), math.radians(lon)
    cos_la = math.cos(la)
    best, code = math.inf, None
    for clat, clon, cc in _cities():
        h = math.sin((clat - la) / 2) ** 2 + cos_la * math.cos(clat) * math.sin((clon - lo) / 2) ** 2
        if h < best:
            best, code = h, cc
    km = 2 * 6371 * math.asin(math.sqrt(best))
    return code if code and km <= max_km and name(code) else None
