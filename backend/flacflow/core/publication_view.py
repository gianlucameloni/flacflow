"""Album-level evidence for local comparisons. No automatic edition decisions."""

from .external_ids import ALBUM_IDS
from .publication import RELEASE_FIELDS, evidence, value_key

FIELDS = ("EDITION", "DATE", "ORIGINALDATE", "LABEL", *RELEASE_FIELDS, *ALBUM_IDS, "MASTERING", "REMASTERDATE")


def identifiers(rows: list[dict]) -> dict[str, str | None]:
    barcode = evidence(rows, "BARCODE", store=True)["value"]
    return {"barcode_key": value_key("BARCODE", barcode) if barcode and barcode.strip("0 -") else None,
            "discogs_id": evidence(rows, "DISCOGS_RELEASE_ID")["value"]}


def summary(rows: list[dict]) -> dict:
    result = {}
    for key in FIELDS:
        item = evidence(rows, key, store=True)
        if not item["sources"]:
            continue
        status = "conflict" if item["conflict"] else "complete" if item["value"] else "partial"
        result[key] = {"status": status, "value": item["value"], "sources": item["sources"]}
    return result


def differences(left: dict, right: dict) -> list[str]:
    return [k for k in FIELDS if (a := left.get(k, {}).get("value")) and (b := right.get(k, {}).get("value"))
            and value_key(k, a) != value_key(k, b)]
