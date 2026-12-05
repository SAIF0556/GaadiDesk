"""Deterministic synthetic fleet: 1,200 vehicles with the spec 10.2 mix, 40 confusable near-duplicate pairs, fixed demo plates."""

from __future__ import annotations

import random

from app.matching.plate_regex import canonicalise, parse_plate
from app.matching.weighted_lev import weighted_distance

SERIES_LETTERS = "ABCDEFGHJKLMNPQRSTUVWXYZ"  # no I, no O
HUBS = {"MH": ["Pune", "Mumbai"], "KA": ["Bengaluru"], "DL": ["Delhi"], "TG": ["Hyderabad"], "TS": ["Hyderabad"], "UP": ["Lucknow"],
        "HR": ["Gurugram"], "GJ": ["Ahmedabad"], "TN": ["Chennai"]}
OTHER_HUBS = ["Jaipur", "Kolkata", "Kochi", "Chandigarh", "Bhopal", "Patna", "Bhubaneswar", "Vijayawada"]
MODELS = ["Hatch EV", "Sedan EV", "Compact EV", "SUV EV", "Sedan CNG", "Hatch CNG", "MPV CNG", "Compact CNG"]
STD_STATES = [("MH", 30), ("KA", 15), ("DL", 12), ("TG", 6), ("TS", 2), ("UP", 8), ("HR", 7), ("GJ", 5), ("TN", 5)]
OTHER_STATES = ["RJ", "PB", "WB", "KL", "AP", "MP", "BR", "OD", "OR", "UK", "UA", "DN", "CH"]  # 4% of the fleet
RTO_RANGE = {"MH": (1, 50), "KA": (1, 70), "DL": (1, 13), "TG": (1, 40), "TS": (1, 40), "UP": (11, 99), "HR": (1, 99),
             "GJ": (1, 38), "TN": (1, 99)}
LOOKALIKE_DIGIT = {"0": "8", "8": "0", "1": "7", "7": "1", "5": "6", "6": "5", "3": "8", "2": "7"}

# fixed demo plates (spec 10.2). status, hub, make_model
DEMO = {
    "MH01EW6115": ("active", "Pune"), "MH01EW6175": ("active", "Pune"),
    "MH04GH8812": ("active", "Mumbai"), "MH04GH8817": ("active", "Mumbai"),
    "MH12QW4471": ("under_maintenance", "Pune"), "KA05MJ1234": ("active", "Bengaluru"),
    "DL01CAB2234": ("active", "Delhi"), "22BH1234AA": ("active", "Bengaluru"),
    "MH02AB7781": ("active", "Mumbai"), "TG09EA1234": ("active", "Hyderabad"),
    "OD02AB4321": ("active", "Bhubaneswar"), "UK07CD1111": ("active", "Dehradun"),
    # samples/fixed_entities.json: the labelled eval scenarios rely on these rows (see tests/unit/mocks/test_fixed_entities.py)
    "DL03CAB1234": ("active", "Delhi"), "MH12RS4408": ("active", "Pune"), "MH43PQ2290": ("active", "Pune"),
    "MH29BV8120": ("active", "Pune"), "MH47ZA5532": ("active", "Mumbai"), "MH15NV6605": ("active", "Pune"),
    "MH14TX5520": ("active", "Pune"), "MH20KL7712": ("active", "Mumbai"), "MH31DE9087": ("active", "Pune"),
    "KA03MP4410": ("under_maintenance", "Bengaluru"),
}
# eval plates that must resolve to exactly one vehicle: nothing else may sit within weighted cost 1.0 of them
EVAL_PLATES = ["DL03CAB1234", "MH12RS4408", "MH43PQ2290", "MH29BV8120", "MH47ZA5532", "MH15NV6605", "MH14TX5520", "MH20KL7712",
               "MH31DE9087", "KA03MP4410"]
# (query, exempt plates, minimum weighted cost every OTHER vehicle must keep from the query)
DEMO_GUARDS = [
    ("MH04GH88I2", {"MH04GH8812", "MH04GH8817"}, 2.0),
    ("KA05MJ9999", {"KA05MJ1234"}, 4.01),
    ("MH01EW6115", {"MH01EW6115", "MH01EW6175"}, 1.0),
    ("DL01CAB2234", {"DL01CAB2234"}, 1.0),
    ("TS09EA1234", {"TG09EA1234"}, 1.1),
    ("OR02AB4321", {"OD02AB4321"}, 1.1),
    ("UA07CD1111", {"UK07CD1111"}, 1.1),
    ("22BH1234AA", {"22BH1234AA"}, 1.0),
    *[(plate, {plate}, 1.0) for plate in EVAL_PLATES],
]
SUFFIX_UNIQUE = {"6115": "MH01EW6115"}


def display(state: str, rto: int, series: str, num: int, kind: str) -> str:
    if kind == "bh":
        return f"{rto:02d} BH {num:04d} {series}"
    if kind == "temp":
        return f"T {rto:02d}26 {state} {num:04d} {series}"
    if state == "DL":  # Delhi: unpadded RTO and a category letter first
        return f"DL {rto}{series[0]} {series[1:]} {num:04d}".replace("  ", " ")
    return f"{state} {rto:02d} {series} {num:04d}"


def _row(canon: str, rng: random.Random, status: str | None = None, hub: str | None = None) -> dict:
    p = parse_plate(canon)
    assert p, canon
    state = p["state"]
    hubs = HUBS.get(state) or (OTHER_HUBS if state == "BH" or state not in HUBS else HUBS[state])
    st = status or rng.choices(["active", "under_maintenance", "inactive", "pending_approval"], [78, 8, 9, 5])[0]
    return {"reg_canonical": canon, "reg_display": display(state, p["rto"], p["series"], p["num"], p["kind"]), "state": state,
            "rto": p["rto"], "series": p["series"], "num": p["num"], "kind": p["kind"], "status": st,
            "chassis_last6": "".join(rng.choice("0123456789ABCDEFGHJKLMNPRSTUVWXYZ") for _ in range(6)),
            "make_model": rng.choice(MODELS), "hub": hub or rng.choice(hubs),
            "created_at": f"2026-{rng.choice([9, 10, 11]):02d}-{rng.randint(1, 28):02d}"}


def _series(rng: random.Random, state: str) -> str:
    if state == "DL":
        return rng.choice("CTY") + "".join(rng.choice(SERIES_LETTERS) for _ in range(2))
    return "".join(rng.choice(SERIES_LETTERS) for _ in range(rng.choices([1, 2, 3], [20, 70, 10])[0]))


def _std_plate(rng: random.Random, state: str | None = None) -> tuple[str, str, int, str, int]:
    if state is None:
        names, weights = zip(*STD_STATES)
        state = rng.choices(names + ("OTHER",), list(weights) + [4])[0]
        if state == "OTHER":
            state = rng.choice(OTHER_STATES)
    lo, hi = RTO_RANGE.get(state, (1, 30))
    return state, state, rng.randint(lo, hi), _series(rng, state), rng.randint(1, 9999)


def _canon_std(state: str, rto: int, series: str, num: int) -> str:
    return canonicalise(f"{state}{rto:02d}{series}{num:04d}")


def _digit_variant(rng: random.Random, num: int, lookalike: bool) -> int | None:
    s = f"{num:04d}"
    idx = [i for i, ch in enumerate(s) if (ch in LOOKALIKE_DIGIT if lookalike else True)]
    if not idx:
        return None
    i = rng.choice(idx)
    new = LOOKALIKE_DIGIT[s[i]] if lookalike else rng.choice([d for d in "0123456789" if d != s[i]])
    out = int(s[:i] + new + s[i + 1:])
    return out if 1 <= out <= 9999 else None


def gen_vehicles(rng: random.Random, total: int = 1200) -> dict:
    plates: dict[str, dict] = {}
    pairs: list[dict] = []

    def add(canon: str, status: str | None = None, hub: str | None = None) -> bool:
        if canon in plates or not parse_plate(canon):
            return False
        plates[canon] = _row(canon, rng, status, hub)
        return True

    for canon, (status, hub) in DEMO.items():
        add(canon, status, hub)
    pairs.append({"a": "MH01EW6115", "b": "MH01EW6175", "kind": "digit"})
    pairs.append({"a": "MH04GH8812", "b": "MH04GH8817", "kind": "digit"})

    kinds = ["digit", "lookalike", "delhi_rto", "series"]
    i = 0
    while len(pairs) < 40 and i < 2000:
        i += 1
        kind = kinds[(len(pairs) - 2) % 4]
        if kind == "delhi_rto":
            state, _, rto, series, num = _std_plate(rng, "DL")
            rto2 = rto + 2 if rto + 2 <= 13 else rto - 2
            a, b = _canon_std(state, rto, series, num), _canon_std(state, rto2, series, num)
        else:
            state, _, rto, series, num = _std_plate(rng)
            a = _canon_std(state, rto, series, num)
            if kind in ("digit", "lookalike"):
                n2 = _digit_variant(rng, num, kind == "lookalike")
                if n2 is None:
                    continue
                b = _canon_std(state, rto, series, n2)
            else:
                pos = rng.randrange(1 if state == "DL" else 0, len(series))  # Delhi keeps its category letter
                repl = rng.choice([c for c in SERIES_LETTERS if c != series[pos]])
                b = _canon_std(state, rto, series[:pos] + repl + series[pos + 1:], num)
        if a in plates or b in plates or a == b:
            continue
        if add(a) and add(b):
            pairs.append({"a": a, "b": b, "kind": kind})

    n_bh, n_temp = round(total * 0.05), round(total * 0.01)
    while sum(1 for p in plates.values() if p["kind"] == "bh") < n_bh:
        add(f"{rng.randint(21, 26):02d}BH{rng.randint(1000, 9999):04d}{rng.choice(SERIES_LETTERS)}{rng.choice(SERIES_LETTERS)}")
    while sum(1 for p in plates.values() if p["kind"] == "temp") < n_temp:
        st = rng.choice(["MH", "KA", "DL", "UP"])
        add(f"T{rng.randint(1, 12):02d}26{st}{rng.randint(1000, 9999):04d}{rng.choice(SERIES_LETTERS)}")
    while len(plates) < total:
        state, _, rto, series, num = _std_plate(rng)
        add(_canon_std(state, rto, series, num))

    # keep the demo cases unambiguous: no other vehicle may sit close to a demo query (spec 10.2 demo plates)
    protected = set(DEMO)
    for query, exempt, min_cost in DEMO_GUARDS:
        for canon in list(plates):
            if canon in exempt or canon in protected:
                continue
            if weighted_distance(canonicalise(query), canon)[0] < min_cost:
                del plates[canon]
    for suffix, owner in SUFFIX_UNIQUE.items():
        for canon in list(plates):
            if canon.endswith(suffix) and canon != owner:
                del plates[canon]
    pairs = [p for p in pairs if p["a"] in plates and p["b"] in plates]

    # top the fleet back up to `total` without re-breaking the guards
    while len(plates) < total:
        state, _, rto, series, num = _std_plate(rng)
        canon = _canon_std(state, rto, series, num)
        if canon in plates or any(weighted_distance(canonicalise(q), canon)[0] < m for q, ex, m in DEMO_GUARDS if canon not in ex):
            continue
        if any(canon.endswith(s) for s in SUFFIX_UNIQUE):
            continue
        add(canon)
    rows = sorted(plates.values(), key=lambda r: r["reg_canonical"])
    return {"vehicles": rows, "near_dup_pairs": pairs}
