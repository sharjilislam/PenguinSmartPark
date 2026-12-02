"""Walking estimates from the bundled OpenStreetMap pedestrian graph."""
import heapq
import json
import math
from functools import lru_cache
from pathlib import Path

CAMPUS = json.loads((Path(__file__).resolve().parent.parent / "data" / "campus.json").read_text(encoding="utf-8"))
GRAPH = CAMPUS["graph"]
BUILDINGS = {building["id"]: building["walk_node"] for building in CAMPUS["buildings"]}
WALK_METERS_PER_MINUTE = 80


@lru_cache(maxsize=None)
def walking_times(building):
    start = BUILDINGS[building]
    if start is None:
        return {}
    distances = {start: 0.0}
    queue = [(0.0, start)]
    while queue:
        distance, node = heapq.heappop(queue)
        if distance != distances[node]:
            continue
        for neighbor, length in GRAPH[node]:
            candidate = distance + length
            if candidate < distances.get(neighbor, math.inf):
                distances[neighbor] = candidate
                heapq.heappush(queue, (candidate, neighbor))
    return {
        lot["id"]: max(1, math.ceil(distances[lot["walk_node"]] / WALK_METERS_PER_MINUTE))
        for lot in CAMPUS["lots"] if lot["walk_node"] in distances
    }
