"""Edition markets. Missing provider keys inherit, empty lists opt out."""
from __future__ import annotations

import re
from typing import Any

from ..i18n import LocalizedValueError, Msg

KEY = "edition_markets"
PROVIDERS = ("musicbrainz", "discogs", "itunes")
COUNTRIES = {
    "XW": "Worldwide", "XE": "Europe", "US": "US", "JP": "Japan", "IT": "Italy", "GB": "UK",
    "AU": "Australia", "AT": "Austria", "BE": "Belgium", "BR": "Brazil", "CA": "Canada",
    "CL": "Chile", "CN": "China", "CO": "Colombia", "CZ": "Czech Republic", "DK": "Denmark",
    "FI": "Finland", "FR": "France", "DE": "Germany", "GR": "Greece", "HK": "Hong Kong",
    "HU": "Hungary", "IS": "Iceland", "IN": "India", "ID": "Indonesia", "IE": "Ireland",
    "IL": "Israel", "KR": "South Korea", "MY": "Malaysia", "MX": "Mexico", "NL": "Netherlands",
    "NZ": "New Zealand", "NO": "Norway", "PE": "Peru", "PH": "Philippines", "PL": "Poland",
    "PT": "Portugal", "RO": "Romania", "RU": "Russia", "SG": "Singapore", "ZA": "South Africa",
    "ES": "Spain", "SE": "Sweden", "CH": "Switzerland", "TW": "Taiwan", "TH": "Thailand",
    "TR": "Turkey", "UA": "Ukraine", "VN": "Vietnam", "AR": "Argentina", "SK": "Slovakia",
    "HR": "Croatia", "BG": "Bulgaria", "EE": "Estonia", "LV": "Latvia", "LT": "Lithuania",
    "LU": "Luxembourg", "SI": "Slovenia", "CY": "Cyprus", "MT": "Malta", "AE": "United Arab Emirates",
}
NAMES = {name.casefold(): code for code, name in COUNTRIES.items()}
NAMES.update({"usa": "US", "united states": "US", "united kingdom": "GB", "world": "XW"})
Config = dict[str, list[str] | bool]


def validate(value: object) -> Config:
    if isinstance(value, dict) and all(
        isinstance(items, bool) if key == "strict" else
        key in ("global", *PROVIDERS) and isinstance(items, list) and len(items) <= 6
        and all(isinstance(item, str) and item in COUNTRIES for item in items)
        and len(set(items)) == len(items) for key, items in value.items()
    ):
        return value
    raise LocalizedValueError(Msg("intl.markets_invalid"))


def configured(config: Config, provider: str) -> list[str]:
    codes = config.get(provider, config.get("global", []))
    return codes if isinstance(codes, list) else []


def strict(config: Config, provider: str) -> bool:
    return bool(config.get("strict") and configured(config, provider))


def allowed(config: Config, provider: str, country: Any) -> bool:
    codes = order(config, provider)
    return not strict(config, provider) or rank(codes, country) < len(codes)


def stores(config: Config, *fallback: str) -> list[str]:
    codes = order(config, "itunes")
    return codes if strict(config, "itunes") else list(dict.fromkeys([*codes, *fallback]))


def order(config: Config, provider: str) -> list[str]:
    codes = configured(config, provider)
    return [c for c in codes if provider != "itunes" or c not in ("XW", "XE")]


def rank(codes: list[str], country: Any) -> int:
    if not codes or not isinstance(country, str):
        return len(codes)
    places = {NAMES.get(s.strip().casefold(), s.strip().upper()) for s in re.split("[,&/]", country)}
    return next((i for i, code in enumerate(codes) if code in places), len(codes))


def query(term: str, codes: list[str]) -> str:
    return f"({term}) AND (" + " OR ".join(f"country:{code}" for code in codes) + ")"
