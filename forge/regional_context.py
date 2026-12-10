"""Coarse authored orientation overlays; not an observation source or facility map."""
from decimal import Decimal

REGIONS = {
    "atlantic": ("Northeast corridor orientation", -76, -69, 39, 44),
    "pacific": ("Pacific Coast orientation", -125, -116, 32, 49),
}
SCOPE = ("Author-selected angular bounds, not an official region, station coverage or a map of facilities. "
         "Membership is a coordinate check, not exposure, risk, a spatial join with events or safety advice.")


def overlay(key, stations):
    if type(key) is not str or key not in REGIONS:
        raise ValueError("Choose an available generalized geographic context.")
    label, west, east, south, north = REGIONS[key]
    membership = {}
    for site in stations:
        lat, lon = site["latitude_deg"], site["longitude_deg"]
        if lat is None or lon is None:
            value = "unknown"
        else:
            value = "within" if (west <= Decimal(lon) <= east and south <= Decimal(lat) <= north) else "outside"
        membership[site["id"]] = value
    return {"schema": "s03-authored-orientation-v1", "id": key, "label": label, "scope": SCOPE,
            "bounds": dict(west=west, east=east, south=south, north=north),
            "station_membership": membership}
