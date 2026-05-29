from typing import Dict, Hashable, List, Tuple

Edge = Tuple[Hashable, Hashable, float]


class DSU:

    def __init__(self, items) -> None:
        self.parent: Dict[Hashable, Hashable] = {x: x for x in items}
        self.rank: Dict[Hashable, int] = {x: 0 for x in items}

    def find(self, x: Hashable) -> Hashable:
        root = x
        while self.parent[root] != root:
            root = self.parent[root]
        while self.parent[x] != root:
            self.parent[x], x = root, self.parent[x]
        return root

    def union(self, a: Hashable, b: Hashable) -> bool:
        ra, rb = self.find(a), self.find(b)
        if ra == rb:
            return False
        if self.rank[ra] < self.rank[rb]:
            ra, rb = rb, ra
        self.parent[rb] = ra
        if self.rank[ra] == self.rank[rb]:
            self.rank[ra] += 1
        return True


def kruskal(vertices: List[Hashable], edges: List[Edge],
            verbose: bool = False) -> Tuple[List[Edge], float]:
    dsu = DSU(vertices)
    mst_edges: List[Edge] = []
    total = 0.0

    for u, v, w in sorted(edges, key=lambda e: e[2]):
        if dsu.union(u, v):
            mst_edges.append((u, v, w))
            total += w
            if verbose:
                print(f"  + ребро {u}—{v} (вес {w}); сумма = {total}")
        else:
            if verbose:
                print(f"  - ребро {u}—{v} (вес {w}) отброшено: образует цикл")
        if len(mst_edges) == len(vertices) - 1:
            break

    if len(mst_edges) != len(vertices) - 1:
        raise ValueError("Граф несвязен — остовное дерево не существует.")

    return mst_edges, total


def _demo() -> None:
    vertices = ["A", "B", "C", "D", "E", "F"]
    edges: List[Edge] = [
        ("A", "B", 4), ("A", "C", 4),
        ("B", "C", 2), ("B", "D", 5),
        ("C", "D", 8), ("C", "E", 10),
        ("D", "E", 2), ("D", "F", 6),
        ("E", "F", 3),
    ]

    print("=" * 70)
    print("АЛГОРИТМ КРАСКАЛА — минимальное остовное дерево")
    print("=" * 70)
    print("Рассматриваем рёбра в порядке возрастания веса:")
    mst, total = kruskal(vertices, edges, verbose=True)

    print("\nРёбра минимального остовного дерева:")
    for u, v, w in mst:
        print(f"  {u}—{v}: {w}")
    print(f"\nСуммарный вес остова: {total}")


if __name__ == "__main__":
    _demo()
