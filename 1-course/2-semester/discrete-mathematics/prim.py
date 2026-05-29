import heapq
from typing import Dict, List, Tuple, Hashable

Edge = Tuple[Hashable, Hashable, float]


def prim(graph: Dict[Hashable, List[Tuple[Hashable, float]]],
         start: Hashable = None, verbose: bool = False
         ) -> Tuple[List[Edge], float]:
    if not graph:
        return [], 0.0
    if start is None:
        start = next(iter(graph))

    visited = {start}
    mst_edges: List[Edge] = []
    total = 0.0

    heap: List[Tuple[float, Hashable, Hashable]] = []
    for v, w in graph[start]:
        heapq.heappush(heap, (w, start, v))

    if verbose:
        print(f"Старт с вершины {start}")

    while heap and len(visited) < len(graph):
        w, u, v = heapq.heappop(heap)
        if v in visited:
            continue

        visited.add(v)
        mst_edges.append((u, v, w))
        total += w
        if verbose:
            print(f"  + ребро {u}—{v} (вес {w}); сумма = {total}")

        for nxt, nw in graph[v]:
            if nxt not in visited:
                heapq.heappush(heap, (nw, v, nxt))

    if len(visited) < len(graph):
        raise ValueError("Граф несвязен — остовное дерево не существует.")

    return mst_edges, total


def _demo() -> None:
    edges = [
        ("A", "B", 4), ("A", "C", 4),
        ("B", "C", 2), ("B", "D", 5),
        ("C", "D", 8), ("C", "E", 10),
        ("D", "E", 2), ("D", "F", 6),
        ("E", "F", 3),
    ]
    graph: Dict[Hashable, List[Tuple[Hashable, float]]] = {}
    for u, v, w in edges:
        graph.setdefault(u, []).append((v, w))
        graph.setdefault(v, []).append((u, w))

    print("=" * 70)
    print("АЛГОРИТМ ПРИМА — минимальное остовное дерево")
    print("=" * 70)
    mst, total = prim(graph, start="A", verbose=True)

    print("\nРёбра минимального остовного дерева:")
    for u, v, w in mst:
        print(f"  {u}—{v}: {w}")
    print(f"\nСуммарный вес остова: {total}")


if __name__ == "__main__":
    _demo()
