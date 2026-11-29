"""Location service (SRS 3.13): one Haversine function, labels, radius search.

No maps API, no geocoding, no key. Distance is always to the school pickup point.
Seed coordinates are approximate locality coordinates (seed location data).
"""
from __future__ import annotations

import math

from app.rules import round_half_up

EARTH_RADIUS_KM = 6371.0088

# Approximate LGA centroids for the manual "state and LGA" option (FR-58).
# Seed location data, labelled as such in the README.
LGAS = {
    "Lagos": {"Ikeja": (6.6018, 3.3515), "Kosofe": (6.5930, 3.3960),
              "Lagos Island": (6.4541, 3.3947), "Eti-Osa": (6.4590, 3.6015),
              "Surulere": (6.5000, 3.3500), "Alimosho": (6.6100, 3.2950),
              "Lagos Mainland": (6.5050, 3.3780)},
    "Oyo": {"Ibadan North": (7.4160, 3.9050), "Ibadan South-West": (7.3700, 3.8700),
            "Ogbomosho North": (8.1330, 4.2500)},
    "Kano": {"Nassarawa": (12.0000, 8.5500), "Fagge": (12.0050, 8.5180),
             "Kano Municipal": (11.9960, 8.5170), "Tarauni": (11.9700, 8.5500)},
    "Rivers": {"Port Harcourt": (4.8156, 7.0498), "Obio-Akpor": (4.8500, 6.9900)},
    "FCT": {"Abuja Municipal": (9.0333, 7.4833), "Bwari": (9.2800, 7.3800),
            "Gwagwalada": (8.9400, 7.0800)},
    "Imo": {"Owerri Municipal": (5.4836, 7.0333), "Owerri North": (5.5000, 7.0800)},
}

RANGE_LABELS = [(2, "Under 2 km"), (5, "2 to 5 km"), (10, "5 to 10 km"),
                (25, "10 to 25 km"), (math.inf, "Over 25 km")]


def distance_km(a: tuple[float, float] | None, b: tuple[float, float] | None) -> float | None:
    """The ONLY distance function in BookLoop (FR-61). Straight-line Haversine, km."""
    if not a or not b or None in a or None in b:
        return None
    lat1, lon1 = map(math.radians, a)
    lat2, lon2 = map(math.radians, b)
    dlat, dlon = lat2 - lat1, lon2 - lon1
    h = math.sin(dlat / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin(dlon / 2) ** 2
    return 2 * EARTH_RADIUS_KM * math.asin(math.sqrt(h))


def round_browser_coord(x: float) -> float:
    """FR-58: browser location rounded to 3 decimal places (about 100 m)."""
    return round_half_up(float(x), 3)


def range_label(km: float | None) -> str | None:
    if km is None:
        return None
    for limit, label in RANGE_LABELS:
        if km < limit:
            return label
    return RANGE_LABELS[-1][1]


def distance_text(km: float | None) -> str | None:
    """FR-59 display rules. Never travel time, never road distance."""
    if km is None:
        return None
    if km < 0.5:
        return "Same school area"
    figure = f"{round_half_up(km, 1):.1f} km" if km < 10 else f"{int(round_half_up(km))} km"
    if km <= 2:
        return f"{figure} - Very close"
    return figure


def area_label(lga: str, state: str) -> str:
    return f"{lga}, {state}"


def annotate_distances(buyer_loc: dict | None, listings: list[dict]) -> list[dict]:
    """FR-57 to FR-62: add distance_km, distance_text, range_label to each listing dict.

    buyer_loc: {"lat", "lon", "source"} or None. Listing dicts need pickup_lat/lon,
    pickup_lga and pickup_state. Missing coordinates fall back to the area label.
    """
    point = (buyer_loc["lat"], buyer_loc["lon"]) if buyer_loc else None
    for item in listings:
        pickup = (item.get("pickup_lat"), item.get("pickup_lon"))
        km = distance_km(point, pickup) if point and None not in pickup else None
        item["distance_km"] = km
        item["distance_text"] = distance_text(km)
        item["range_label"] = range_label(km)
        item["area_label"] = area_label(item.get("pickup_lga", ""), item.get("pickup_state", ""))
    return listings
