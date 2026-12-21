"""Bill-of-materials fixtures, generation and traversal."""

from __future__ import annotations

import datetime as dt
import itertools
from collections import defaultdict
from dataclasses import dataclass, field
from decimal import Decimal

import numpy as np

FOREVER = dt.date(9999, 12, 31)
CORE_MATERIALS: tuple[tuple[str, str, str, str | None], ...] = (
    ("RM-221", "Polysorbate 80 NF, low-peroxide", "RAW", "25 kg"),
    ("RM-222", "Benzalkonium chloride 50%", "RAW", "5 L"),
    ("RM-230", "Cyclosporine USP, micronized", "RAW", "1 kg"),
    ("RM-231", "Castor oil USP", "RAW", "200 L"),
    ("RM-232", "Glycerin USP", "RAW", "200 L"),
    ("RM-240", "Latanoprost API", "RAW", "10 g"),
    ("RM-241", "Sodium phosphate buffer salts", "RAW", "25 kg"),
    ("RM-250", "Carbomer copolymer type A", "RAW", "10 kg"),
    ("CMP-310", "Emulsifier premix (PS80/castor oil)", "COMPONENT", "200 L"),
    ("CMP-501", "Dropper bottle LDPE 5 mL", "COMPONENT", "1000 ea"),
    ("CMP-505", "Dropper bottle LDPE 2.5 mL", "COMPONENT", "1000 ea"),
    ("CMP-510", "Dropper bottle LDPE 10 mL", "COMPONENT", "1000 ea"),
    ("SEMI-031", "Cyclosporine emulsion concentrate", "SEMI", "200 L"),
    ("SEMI-044", "Cyclosporine 0.1% bulk emulsion", "SEMI", "500 L"),
    ("SEMI-045", "Cyclosporine 0.05% bulk emulsion", "SEMI", "500 L"),
    ("SEMI-071", "Latanoprost 0.005% bulk solution", "SEMI", "500 L"),
    ("FILL-1001", "Lacrivia 5 mL filled bottle (unlabeled)", "FILL", "5 mL"),
    ("FILL-1002", "Lacrivia 10 mL filled bottle (unlabeled)", "FILL", "10 mL"),
    ("FILL-1003", "Cyclosporine 0.05% 5 mL filled bottle (unlabeled)", "FILL", "5 mL"),
    ("FILL-2001", "Oculon 2.5 mL filled bottle (unlabeled)", "FILL", "2.5 mL"),
    ("FILL-2002", "Oculon 5 mL filled bottle (unlabeled)", "FILL", "5 mL"),
    ("KIT-100", "Ophthalmic pack kit (label, carton, leaflet)", "KIT", "1 ea"),
    ("FG-1001", "Lacrivia 0.1% ophthalmic emulsion 5 mL", "FG", "5 mL"),
    ("FG-1002", "Lacrivia 0.1% ophthalmic emulsion 10 mL", "FG", "10 mL"),
    ("FG-1003", "Cyclosporine 0.05% ophthalmic emulsion 5 mL", "FG", "5 mL"),
    ("FG-2001", "Oculon 0.005% ophthalmic solution 2.5 mL", "FG", "2.5 mL"),
    ("FG-2002", "Oculon 0.005% ophthalmic solution 5 mL", "FG", "5 mL"),
)
# (parent, child, qty per)
CORE_EDGES: tuple[tuple[str, str, str], ...] = (
    ("FG-1001", "FILL-1001", "1"),
    ("FG-1001", "KIT-100", "1"),
    ("FG-1002", "FILL-1002", "1"),
    ("FG-1002", "KIT-100", "1"),
    ("FG-1003", "FILL-1003", "1"),
    ("FG-1003", "KIT-100", "1"),
    ("FG-2001", "FILL-2001", "1"),
    ("FG-2001", "KIT-100", "1"),
    ("FG-2002", "FILL-2002", "1"),
    ("FG-2002", "KIT-100", "1"),
    ("FILL-1001", "SEMI-044", "0.005"),
    ("FILL-1001", "CMP-501", "1"),
    ("FILL-1002", "SEMI-044", "0.01"),
    ("FILL-1002", "CMP-510", "1"),
    ("FILL-1003", "SEMI-045", "0.005"),
    ("FILL-1003", "CMP-501", "1"),
    ("FILL-2001", "SEMI-071", "0.0025"),
    ("FILL-2001", "CMP-505", "1"),
    ("FILL-2002", "SEMI-071", "0.005"),
    ("FILL-2002", "CMP-501", "1"),
    ("SEMI-044", "SEMI-031", "0.25"),
    ("SEMI-044", "RM-232", "0.02"),
    ("SEMI-044", "RM-241", "0.01"),
    ("SEMI-045", "SEMI-031", "0.125"),
    ("SEMI-045", "RM-232", "0.02"),
    ("SEMI-045", "RM-241", "0.01"),
    ("SEMI-031", "CMP-310", "0.4"),
    ("SEMI-031", "RM-230", "0.004"),
    ("CMP-310", "RM-221", "0.35"),
    ("CMP-310", "RM-231", "0.65"),
    ("SEMI-031", "RM-222", "0.0002"),
    ("SEMI-071", "RM-240", "0.00005"),
    ("SEMI-071", "RM-241", "0.01"),
    ("SEMI-071", "RM-250", "0.002"),
)
# Expired edges: (parent, child, qty, eff_from, eff_to)
CORE_EXPIRED: tuple[tuple[str, str, str, dt.date, dt.date], ...] = (
    ("SEMI-071", "CMP-310", "0.05", dt.date(2021, 1, 1), dt.date(2025, 3, 31)),
    ("SEMI-044", "RM-250", "0.002", dt.date(2020, 1, 1), dt.date(2024, 6, 30)),
)
DEDICATED_CHAIN = ("INT-0901", "INT-0902", "SEMI-0901", "SEMI-0902")
N_DEDICATED_FG = 11
N_GENERIC_FG = 69
GENERIC_LAYERS: tuple[tuple[str, int], ...] = (
    ("FILL", 120),
    ("SEMI", 200),
    ("SEMI", 200),
    ("INTERMEDIATE", 200),
    ("INTERMEDIATE", 200),
    ("INTERMEDIATE", 150),
    ("INTERMEDIATE", 120),
    ("COMPONENT", 450),
    ("RAW", 1640),
)
N_GENERIC_KITS = 20
EXTRA_CHILDREN_LAMBDA = 2.15
N_GENERIC_EXPIRED = 240
N_GENERIC_SINGLE = 21
N_GENERIC_SINGLE_ONE_ROW = 6
N_EXTRA_UNQUALIFIED = 35

FRANCHISE_FG = (
    "Multipurpose lens solution {n} 360 mL",
    "Hydrogen peroxide lens care {n} 300 mL",
    "Sodium hyaluronate 1% viscoelastic {n} 0.85 mL",
    "Dispersive viscoelastic {n} 0.5 mL",
    "Ocular vitamin softgels {n} 60 ct",
    "Omega-3 eye health capsules {n} 90 ct",
    "Rewetting drops {n} 15 mL",
)
RAW_WORDS = (
    "Sodium chloride",
    "Boric acid",
    "Edetate disodium",
    "Hypromellose",
    "Polyvinyl alcohol",
    "Povidone K30",
    "Sodium citrate",
    "Trehalose",
    "Tromethamine",
    "Mannitol",
    "Sorbitol",
    "Hyaluronic acid",
    "Vitamin E acetate",
    "Fish oil concentrate",
    "Lutein ester",
    "Zinc oxide",
    "Purified water",
    "Gelatin",
    "Poloxamer 407",
    "Hydrochloric acid",
)
COMPONENT_WORDS = (
    "Vial",
    "Dropper tip",
    "Screw cap",
    "Tamper band",
    "Carton",
    "Leaflet",
    "Label stock",
    "Blister foil",
    "Syringe barrel",
    "Plunger stopper",
    "Bottle HDPE",
    "Lens case",
)


@dataclass
class _Bom:
    materials: list[tuple[str, str, str, str | None]] = field(default_factory=list)
    edges: list[tuple[str, str, Decimal, dt.date, dt.date]] = field(
        default_factory=list
    )
    layer_of: dict[str, int] = field(default_factory=dict)


def _date_between(rng: np.random.Generator, lo: dt.date, hi: dt.date) -> dt.date:
    return lo + dt.timedelta(days=int(rng.integers((hi - lo).days + 1)))


def _qty(rng: np.random.Generator) -> Decimal:
    value = float(rng.lognormal(-1.0, 1.2))
    return Decimal(f"{min(value, 999.0):.6f}")


def _dec(text: str) -> Decimal:
    return Decimal(text).quantize(Decimal("0.000001"))


def _build_bom(rng: np.random.Generator) -> tuple[_Bom, list[list[str]]]:
    bom = _Bom()
    bom.materials.extend(CORE_MATERIALS)
    current_from = (dt.date(2019, 1, 1), dt.date(2025, 6, 30))
    for parent, child, qty in CORE_EDGES:
        eff = _date_between(rng, *current_from)
        bom.edges.append((parent, child, _dec(qty), eff, FOREVER))
    for parent, child, qty, eff_from, eff_to in CORE_EXPIRED:
        bom.edges.append((parent, child, _dec(qty), eff_from, eff_to))

    kits = [f"KIT-{101 + i}" for i in range(N_GENERIC_KITS)]
    for kit in kits:
        bom.materials.append((kit, "Pack kit (label, carton, insert)", "KIT", "1 ea"))

    # Dedicated chain from CMP-310 to FG-3001..FG-3011, depth 7 from RM-221.
    chain_desc = (
        ("INT-0901", "Surfactant blend intermediate", "INTERMEDIATE", "200 L"),
        ("INT-0902", "Conditioned surfactant intermediate", "INTERMEDIATE", "200 L"),
        ("SEMI-0901", "Lens care base solution", "SEMI", "1000 L"),
        ("SEMI-0902", "Lens care buffered bulk", "SEMI", "1000 L"),
    )
    bom.materials.extend(chain_desc)
    chain = ("CMP-310", *DEDICATED_CHAIN)
    for child, parent in itertools.pairwise(chain):
        eff = _date_between(rng, *current_from)
        bom.edges.append((parent, child, _qty(rng), eff, FOREVER))
    fg_ids: list[str] = []
    for i in range(N_DEDICATED_FG + N_GENERIC_FG):
        fg = f"FG-{3001 + i}"
        fg_ids.append(fg)
        template = FRANCHISE_FG[i % len(FRANCHISE_FG)]
        desc = template.format(n=f"{chr(65 + i // len(FRANCHISE_FG))}")
        pack = desc.rsplit(" ", 2)[-2] + " " + desc.rsplit(" ", 1)[-1]
        bom.materials.append((fg, desc.replace(" " + pack, ""), "FG", pack))
        kit = kits[int(rng.integers(len(kits)))]
        bom.edges.append(
            (fg, kit, _dec("1"), _date_between(rng, *current_from), FOREVER)
        )
    for i in range(N_DEDICATED_FG):
        fill = f"FILL-{4001 + i}"
        bom.materials.append((fill, f"Lens care filled unit {i + 1}", "FILL", None))
        eff = _date_between(rng, *current_from)
        bom.edges.append((fill, DEDICATED_CHAIN[-1], _qty(rng), eff, FOREVER))
        bom.edges.append((fg_ids[i], fill, _dec("1"), eff, FOREVER))

    # Generic layered DAG for FG-3012 onward.
    layers: list[list[str]] = [fg_ids[N_DEDICATED_FG:]]
    counters = {"FILL": 5001, "SEMI": 1001, "INTERMEDIATE": 1001}
    counters |= {"COMPONENT": 1001, "RAW": 1001}
    prefix = {
        "FILL": "FILL",
        "SEMI": "SEMI",
        "INTERMEDIATE": "INT",
        "COMPONENT": "CMP",
        "RAW": "RM",
    }
    for typ, count in GENERIC_LAYERS:
        ids = []
        for _ in range(count):
            mid = f"{prefix[typ]}-{counters[typ]:04d}"
            counters[typ] += 1
            ids.append(mid)
            bom.materials.append((mid, *_generic_desc(rng, typ, mid)))
        layers.append(ids)
    for k, ids in enumerate(layers):
        for mid in ids:
            bom.layer_of[mid] = k
    pairs: set[tuple[str, str]] = set()

    def add_edge(parent: str, child: str) -> None:
        if (parent, child) in pairs:
            return
        pairs.add((parent, child))
        eff = _date_between(rng, *current_from)
        bom.edges.append((parent, child, _qty(rng), eff, FOREVER))

    for k in range(1, len(layers)):
        for mid in layers[k]:
            if k == 1 or rng.random() < 0.6:
                src = k - 1
            else:
                src = int(rng.integers(max(0, k - 4), k - 1))
            parents = layers[src]
            add_edge(parents[int(rng.integers(len(parents)))], mid)
    deepest = len(layers) - 1
    for k in range(deepest):
        for mid in layers[k]:
            for _ in range(int(rng.poisson(EXTRA_CHILDREN_LAMBDA))):
                if k + 1 == deepest or rng.random() < 0.75:
                    tgt = k + 1
                else:
                    tgt = int(rng.integers(k + 2, deepest + 1))
                pool = layers[tgt]
                add_edge(mid, pool[int(rng.integers(len(pool)))])
    expired_keys: set[tuple[str, str, dt.date]] = set()
    for _ in range(N_GENERIC_EXPIRED):
        k = int(rng.integers(deepest))
        parent = layers[k][int(rng.integers(len(layers[k])))]
        child = layers[k + 1][int(rng.integers(len(layers[k + 1])))]
        eff_from = _date_between(rng, dt.date(2017, 1, 1), dt.date(2018, 12, 31))
        eff_to = _date_between(rng, dt.date(2022, 1, 1), dt.date(2025, 8, 31))
        expired_qty = _qty(rng)
        if (parent, child, eff_from) in expired_keys:
            continue
        expired_keys.add((parent, child, eff_from))
        bom.edges.append((parent, child, expired_qty, eff_from, eff_to))
    return bom, layers


def _generic_desc(
    rng: np.random.Generator, typ: str, mid: str
) -> tuple[str, str, str | None]:
    num = mid.split("-")[1]
    if typ == "RAW":
        word = RAW_WORDS[int(rng.integers(len(RAW_WORDS)))]
        pack = ("25 kg", "50 kg", "200 L", "1 kg", "10 kg")[int(rng.integers(5))]
        return f"{word} grade {num}", typ, pack
    if typ == "COMPONENT":
        word = COMPONENT_WORDS[int(rng.integers(len(COMPONENT_WORDS)))]
        return f"{word} {num}", typ, "1000 ea"
    if typ == "INTERMEDIATE":
        return f"Process intermediate {num}", typ, "200 L"
    if typ == "SEMI":
        return f"Bulk solution {num}", typ, "1000 L"
    return f"Filled unit {num}", typ, None


def _descendants(edges: list[tuple[str, str]], start: str) -> set[str]:
    children: dict[str, list[str]] = defaultdict(list)
    for p, c in edges:
        children[p].append(c)
    seen: set[str] = set()
    stack = [start]
    while stack:
        node = stack.pop()
        for c in children.get(node, []):
            if c not in seen:
                seen.add(c)
                stack.append(c)
    return seen
