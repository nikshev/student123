"""Draw a circuit FROM its SPICE netlist — the very text ngspice receives — to check the wiring.

`schematic(circuit)` takes a PySpice Circuit and shows the drawing; `draw(text)` returns
(PNG, problems) for tests. Topology it understands: one source between a node and ground, passive branches
running from that node to ground (series chain = one branch, parallel = several).
What the walk can't place is reported in red under the drawing:
  * a dead end — a node touched by one element only (forgot to connect it, typo in a node name);
  * a fork in the middle of a branch;
  * an element not connected to the source at all.
"""
from __future__ import annotations

import io
import math
import re
from collections import defaultdict

import matplotlib
import schemdraw
import schemdraw.elements as elm

BG, TXT, NODE, BAD = "#1c1f27", "#ebebf0", "#78c8e6", "#ff5a64"   # BG = output-area panel of the shooting theme
GND = {"0", "gnd"}
PREFIX = [(1e-6, "мк"), (1e-3, "м"), (1, ""), (1e3, "к")]
UNIT = {"R": "Ом", "L": "Гн", "C": "Ф"}
NUM = re.compile(r"^([-+\d.eE]+)")


def eng(v: float, unit: str) -> str:
    for k, p in reversed(PREFIX):
        if abs(v) >= k * 0.999:
            return f"{v / k:.4g} {p}{unit}".replace(".", ",")
    return f"{v:.3g} {unit}"


def parse(text: str) -> list[dict]:
    els = []
    for line in text.splitlines():
        s = line.strip()
        if not s or s[0] in ".*":
            continue
        name, n1, n2, *rest = s.split()
        n1, n2 = ("0" if n1.lower() in GND else n1), ("0" if n2.lower() in GND else n2)
        raw = " ".join(rest)
        kind = name[0].upper()
        if kind == "V":
            m = re.search(r"SIN\(\s*\S+\s+([-+\d.eE]+)\S*\s+([-+\d.eE]+)", raw, re.I)
            lab = f"{float(m[1]) / math.sqrt(2):.0f} В\n{float(m[2]):.0f} Гц" if m else raw
        else:
            lab = eng(float(NUM.match(raw)[1]), UNIT[kind])
        els.append(dict(name=name, kind=kind, n=(n1, n2), lab=f"{name}\n{lab}"))
    return els


def branches(els: list[dict]):
    """→ (source, top node, [(elements, nodes, reaches_ground)], [problem, ...])."""
    src = next(e for e in els if e["kind"] == "V")
    top = src["n"][0] if src["n"][1] == "0" else src["n"][1]
    passive = [e for e in els if e is not src]
    problems = []
    while True:      # prune dead ends: a node touched by one element only (not the source's nodes)
        deg = defaultdict(list)
        for e in passive:
            for n in e["n"]:
                deg[n].append(e)
        dead = [(n, es[0]) for n, es in deg.items() if len(es) == 1 and n not in (top, "0")]
        if not dead:
            break
        for n, e in dead:
            if e in passive:
                problems.append(f"{e['name']} ({e['n'][0]}–{e['n'][1]}): вузол {n} нікуди не веде — обрив")
                passive.remove(e)
    adj = defaultdict(list)
    for e in passive:
        for n in e["n"]:
            adj[n].append(e)
    out, used = [], set()
    for first in adj[top]:
        if id(first) in used:
            continue
        path, node = [first], (first["n"][1] if first["n"][0] == top else first["n"][0])
        nodes = [top, node]
        while node not in ("0", top):
            nxt = [x for x in adj[node] if x not in path]
            if len(nxt) != 1:
                problems.append(f"вузол {node}: розгалуження на {len(nxt)} елементи посеред гілки")
                break
            path.append(nxt[0])
            node = nxt[0]["n"][1] if nxt[0]["n"][0] == node else nxt[0]["n"][0]
            nodes.append(node)
        out.append((path, nodes, node == "0"))
        used.update(id(x) for x in path)
    for e in passive:
        if id(e) not in used:
            problems.append(f"{e['name']} ({e['n'][0]}–{e['n'][1]}) не з'єднаний із джерелом")
    return src, top, out, problems


def _part(e):
    return {"R": elm.Resistor, "L": elm.Inductor2, "C": elm.Capacitor}[e["kind"]]()


def draw(text: str, fontsize: int = 20) -> tuple[bytes, list[str]]:
    """Netlist text → (PNG bytes, problems)."""
    els = parse(text)
    src, top, brs, problems = branches(els)
    U = 3.0
    with schemdraw.Drawing(show=False) as d:
        d.config(fontsize=fontsize, unit=U, color=TXT, bgcolor=BG, lw=2.5, margin=0.5)
        if len(brs) == 1 and brs[0][2]:
            chain, nodes, _ = brs[0]
            s = d.add(elm.SourceSin().up().label(src["lab"], loc="bottom", ofst=0.4))
            d.add(elm.Dot().label(nodes[0], loc="top", color=NODE))
            for e, n in zip(chain[:-1], nodes[1:]):
                d.add(_part(e).right().label(e["lab"], loc="top"))
                d.add(elm.Dot().label(n, loc="top", color=NODE))
            d.add(_part(chain[-1]).down().length(s.end[1] - s.start[1]).label(chain[-1]["lab"], loc="bottom"))
            d.add(elm.Line().to(s.start))
            d.add(elm.Ground().at(s.start))
        else:
            H = U * max([len(p) for p, _, _ in brs] or [1])
            s = d.add(elm.SourceSin().up().length(H).label(src["lab"], loc="bottom", ofst=0.4))
            x0, ytop = s.end
            G = 1.6 * U          # branch pitch: room for a «254,6 мГн» label beside each part
            for k, (chain, nodes, ok) in enumerate(brs):
                x = x0 + G * (k + 1)
                col = TXT if ok else BAD
                d.add(elm.Line().at((x - G, ytop)).to((x, ytop)))
                d.add(elm.Dot().at((x, ytop)))
                if ok:
                    d.add(elm.Line().at((x - G, 0)).to((x, 0)))
                y = ytop
                for e, n in zip(chain, nodes[1:]):
                    d.add(_part(e).at((x, y)).down().color(col).label(e["lab"], loc="bottom", color=col))
                    y -= U
                    if n != "0":
                        d.add(elm.Dot(open=not ok).label(n, loc="right", color=NODE if ok else BAD))
                if ok and y > 0:
                    d.add(elm.Line().at((x, y)).to((x, 0)))
                if ok:
                    d.add(elm.Dot().at((x, 0)))
            d.add(elm.Label().at((x0, ytop + 0.7)).label(top, color=NODE))
            d.add(elm.Ground().at((x0, 0)))
        for i, p in enumerate(problems):
            d.add(elm.Label().at((0, -2.0 - 0.9 * i)).label("⚠ " + p, halign="left", color=BAD))
        png = d.get_imagedata("png")
    return png, problems


MAX_WIDTH = 940    # css px: the output area of the shooting notebook


def schematic(circuit) -> None:
    """Show the drawing of `circuit` (a PySpice Circuit) and say whether the wiring is whole."""
    from IPython.display import Image, display
    from PIL import Image as PILImage
    png, problems = draw(str(circuit))
    w = PILImage.open(io.BytesIO(png)).width          # 1 png px = 1 css px → same font in every drawing
    display(Image(png, width=min(w, MAX_WIDTH)))
    if not problems:
        print("✓ обривів немає: кожна гілка доходить до землі")
