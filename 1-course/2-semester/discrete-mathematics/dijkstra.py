import heapq
from typing import Dict, Hashable, List, Optional, Tuple

INF = float("inf")


def dijkstra(graph: Dict[Hashable, List[Tuple[Hashable, float]]],
             source: Hashable, verbose: bool = False
             ) -> Tuple[Dict[Hashable, float], Dict[Hashable, Optional[Hashable]]]:
    dist: Dict[Hashable, float] = {v: INF for v in graph}
    prev: Dict[Hashable, Optional[Hashable]] = {v: None for v in graph}
    dist[source] = 0.0

    heap: List[Tuple[float, Hashable]] = [(0.0, source)]
    finalized = set()

    while heap:
        d, u = heapq.heappop(heap)
        if u in finalized:
            continue
        finalized.add(u)
        if verbose:
            print(f"  фиксируем {u}: dist = {d}")

        for v, w in graph.get(u, []):
            if w < 0:
                raise ValueError(
                    f"Отрицательный вес ребра {u}->{v} ({w}). "
                    "Алгоритм Дейкстры неприменим."
                )
            if v in finalized:
                continue
            nd = d + w
            if nd < dist[v]:
                dist[v] = nd
                prev[v] = u
                heapq.heappush(heap, (nd, v))

    return dist, prev


def shortest_path(prev: Dict[Hashable, Optional[Hashable]],
                  source: Hashable, target: Hashable) -> Optional[List[Hashable]]:
    if target not in prev:
        return None
    path: List[Hashable] = []
    v: Optional[Hashable] = target
    while v is not None:
        path.append(v)
        if v == source:
            break
        v = prev[v]
    path.reverse()
    return path if path and path[0] == source else None


def _demo() -> None:
    edges = [
        ("A", "B", 7), ("A", "C", 9), ("A", "F", 14),
        ("B", "C", 10), ("B", "D", 15),
        ("C", "D", 11), ("C", "F", 2),
        ("D", "E", 6),
        ("F", "E", 9),
    ]
    graph: Dict[Hashable, List[Tuple[Hashable, float]]] = {}
    for u, v, w in edges:
        graph.setdefault(u, []).append((v, w))
        graph.setdefault(v, [])

    print("=" * 70)
    print("АЛГОРИТМ ДЕЙКСТРЫ — кратчайшие пути из вершины A")
    print("=" * 70)
    dist, prev = dijkstra(graph, source="A", verbose=True)

    print("\nКратчайшие расстояния из A и сами пути:")
    for v in sorted(graph):
        d = "∞" if dist[v] == INF else dist[v]
        path = shortest_path(prev, "A", v)
        path_str = " -> ".join(path) if path else "—"
        print(f"  A -> {v}: длина {d:<3}  путь: {path_str}")


if __name__ == "__main__":
    _demo()
