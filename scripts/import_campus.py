"""Build a compact, attributed campus dataset from an OpenStreetMap XML extract."""
import argparse
import json
import math
import re
import xml.etree.ElementTree as ET
from pathlib import Path

CAMPUS_MAP = "https://ysu.edu/sites/default/files/PPD_Map.pdf"
PARKING_RULES = "https://ysu.edu/parking-services/rules-regulations"
BBOX = "-80.655,41.102,-80.640,41.109"
WALKABLE = {
    "footway", "path", "pedestrian", "steps", "living_street", "residential",
    "service", "unclassified", "tertiary", "secondary", "primary",
}


def tags(element):
    return {tag.get("k"): tag.get("v") for tag in element.findall("tag")}


def meters(a, b):
    lat = (a[0] + b[0]) / 2
    return 111195 * math.hypot(a[0] - b[0], (a[1] - b[1]) * math.cos(math.radians(lat)))


def nearest(points, candidates):
    return min(((meters(point, coord), key) for point in points
                for key, coord in candidates.items()), default=(math.inf, None))


def main(source, target):
    root = ET.parse(source).getroot()
    nodes = {e.get("id"): (float(e.get("lat")), float(e.get("lon"))) for e in root.findall("node")}
    node_elements = {e.get("id"): e for e in root.findall("node")}
    ways = {e.get("id"): e for e in root.findall("way")}
    graph = {}
    driving = set()
    for way in ways.values():
        t = tags(way)
        if t.get("highway") not in WALKABLE or t.get("area") == "yes":
            continue
        if t.get("access") in {"private", "no"} and t.get("foot") not in {"yes", "designated"}:
            continue
        if t.get("foot") == "no" or t.get("construction"):
            continue
        refs = [nd.get("ref") for nd in way.findall("nd")]
        for a, b in zip(refs, refs[1:]):
            if a not in nodes or b not in nodes or a == b:
                continue
            length = round(meters(nodes[a], nodes[b]), 2)
            graph.setdefault(a, {})[b] = length
            graph.setdefault(b, {})[a] = length
            if t.get("highway") not in {"footway", "path", "pedestrian", "steps"} and t.get("motor_vehicle") != "no":
                driving.update((a, b))
    walk_nodes = {key: nodes[key] for key in graph}
    driving_nodes = {key: nodes[key] for key in driving}
    lots, buildings = [], []
    seen_lots = set()
    for element in (*ways.values(), *root.findall("relation")):
        t = tags(element)
        refs = [nd.get("ref") for nd in element.findall("nd")]
        for member in element.findall("member"):
            if member.get("role") == "outer" and member.get("ref") in ways:
                refs.extend(nd.get("ref") for nd in ways[member.get("ref")].findall("nd"))
        points = [nodes[key] for key in refs if key in nodes]
        if not points:
            continue
        center = tuple(sum(point[i] for point in points) / len(points) for i in range(2))
        if not (41.102 <= center[0] <= 41.109 and -80.655 <= center[1] <= -80.640):
            continue
        entrances = [nodes[key] for key in refs if key in node_elements and
                     tags(node_elements[key]).get("entrance") in {"main", "yes"}]
        distance, walk_node = nearest(entrances or points, walk_nodes)
        anchor = walk_node if distance <= 45 else None
        osm = f"https://www.openstreetmap.org/{element.tag}/{element.get('id')}"
        code = re.match(r"^([MFV]\d+)\b", t.get("ref") or t.get("name", ""))
        if t.get("amenity") == "parking" and code:
            code = code.group(1)
            if code in seen_lots:
                continue
            seen_lots.add(code)
            number = int(code[1:])
            prefix = code[0]
            roles = {"M": ["STUDENT", "FACULTY_STAFF"], "F": ["FACULTY_STAFF"],
                     "V": ["VISITOR"]}[prefix]
            if code == "M30":
                roles.append("VISITOR")
            deck = code in {"M30", "M60"} or t.get("parking") == "multi-storey"
            _, drive_node = nearest(points, driving_nodes)
            lat, lon = nodes[drive_node]
            lots.append({
                "id": {"M": 100, "F": 200, "V": 300}[prefix] + number,
                "name": {"M30": "M30 · Wick Avenue Deck", "M60": "M60 · Fifth Avenue Deck"}.get(code, code),
                "code": code, "roles": roles, "structure": "Deck" if deck else "Surface lot",
                "capacity": 240 if deck else 48, "ada": 8 if deck else 4,
                "directions": "453 Wick Avenue, Youngstown, OH" if code == "M30" else f"{lat:.6f},{lon:.6f}",
                "entrance_verified": code == "M30", "walk_node": anchor, "osm": osm,
                "lat": round(center[0], 6), "lon": round(center[1], 6),
            })
        name = t.get("name")
        if name and (t.get("building") in {"university", "college"} or t.get("amenity") == "library"):
            buildings.append({"id": element.get("id"), "name": name, "walk_node": anchor,
                              "lat": round(center[0], 6), "lon": round(center[1], 6), "osm": osm})
    data = {
        "sources": [CAMPUS_MAP, PARKING_RULES, "https://www.openstreetmap.org/copyright"],
        "lots": sorted(lots, key=lambda lot: lot["id"]),
        "buildings": sorted(buildings, key=lambda b: b["name"]),
        "graph": {key: [[neighbor, length] for neighbor, length in sorted(edges.items())]
                  for key, edges in sorted(graph.items())},
    }
    target.write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")) + "\n", encoding="utf-8")
    print(f"{len(lots)} lots, {len(buildings)} buildings, {len(graph)} pedestrian nodes")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("--output", type=Path, default=Path("data/campus.json"))
    args = parser.parse_args()
    main(args.source, args.output)
