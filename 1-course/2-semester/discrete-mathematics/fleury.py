from collections import defaultdict
from typing import Dict, List, Tuple


class MultiGraph:

    def __init__(self) -> None:
        self.adj: Dict[object, List[object]] = defaultdict(list)

    def add_edge(self, u: object, v: object) -> None:
        self.adj[u].append(v)
        self.adj[v].append(u)

    def vertices(self) -> List[object]:
        return list(self.adj.keys())

    def degree(self, v: object) -> int:
        return len(self.adj[v])

    def edge_count(self) -> int:
        return sum(len(nb) for nb in self.adj.values()) // 2

    def remove_edge(self, u: object, v: object) -> None:
        self.adj[u].remove(v)
        self.adj[v].remove(u)

    def copy(self) -> "MultiGraph":
        g = MultiGraph()
        g.adj = defaultdict(list, {k: list(v) for k, v in self.adj.items()})
        return g

    def _reachable_count(self, start: object) -> int:
        visited = set()
        stack = [start]
        while stack:
            v = stack.pop()
            if v in visited:
                continue
            visited.add(v)
            for w in self.adj[v]:
                if w not in visited:
                    stack.append(w)
        return len(visited)

    def is_bridge(self, u: object, v: object) -> bool:
        if self.adj[u].count(v) > 1:
            return False

        before = self._reachable_count(u)
        self.remove_edge(u, v)
        after = self._reachable_count(u)
        self.add_edge(u, v)
        return after < before


def find_euler(graph: MultiGraph, start: object = None,
               verbose: bool = False) -> List[object]:
    if graph.edge_count() == 0:
        raise ValueError("Граф не содержит рёбер.")

    non_isolated = [v for v in graph.vertices() if graph.degree(v) > 0]
    if graph._reachable_count(non_isolated[0]) != len(non_isolated):
        raise ValueError("Граф несвязен — эйлеров маршрут не существует.")

    odd = [v for v in non_isolated if graph.degree(v) % 2 == 1]
    if len(odd) not in (0, 2):
        raise ValueError(
            f"Вершин нечётной степени: {len(odd)}. "
            "Эйлеров маршрут существует только при 0 (цикл) или 2 (цепь)."
        )

    if start is None:
        start = odd[0] if odd else non_isolated[0]
    elif odd and start not in odd:
        raise ValueError(
            "При наличии эйлеровой цепи старт должен быть в вершине "
            f"нечётной степени: {odd}."
        )

    g = graph.copy()
    route: List[object] = [start]
    current = start
    step = 0

    while g.edge_count() > 0:
        neighbours = g.adj[current]

        chosen = None
        if len(neighbours) == 1:
            chosen = neighbours[0]
        else:
            for w in neighbours:
                if not g.is_bridge(current, w):
                    chosen = w
                    break
            if chosen is None:
                chosen = neighbours[0]

        step += 1
        if verbose:
            bridge_note = " (мост, но выбора нет)" if g.is_bridge(current, chosen) else ""
            print(f"  шаг {step:>2}: {current} -> {chosen}{bridge_note}")

        g.remove_edge(current, chosen)
        current = chosen
        route.append(current)

    return route


def _demo() -> None:
    edges: List[Tuple[str, str]] = [
        ("x1", "x5"),
        ("x5", "x2"),
        ("x2", "x6"),
        ("x6", "x5"),
        ("x5", "x4"),
        ("x4", "x6"),
        ("x6", "x3"),
        ("x3", "x2"),
        ("x2", "x1"),
    ]

    g = MultiGraph()
    for u, v in edges:
        g.add_edge(u, v)

    print("=" * 70)
    print("АЛГОРИТМ ФЛЁРИ — пример из документа")
    print("=" * 70)
    print("Степени вершин:")
    for v in sorted(g.vertices()):
        print(f"  deg({v}) = {g.degree(v)}")
    print(f"Всего рёбер: {g.edge_count()}\n")

    print("Ход построения эйлерова цикла (старт x1):")
    route = find_euler(g, start="x1", verbose=True)

    print("\nЭйлеров цикл:")
    print("  " + " -> ".join(route))


if __name__ == "__main__":
    _demo()
