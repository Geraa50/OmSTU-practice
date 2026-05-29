from typing import List, Optional, Tuple

INF = float("inf")


def floyd(weight: List[List[float]], verbose: bool = False
          ) -> Tuple[List[List[float]], List[List[Optional[int]]]]:
    n = len(weight)

    dist: List[List[float]] = [row[:] for row in weight]
    nxt: List[List[Optional[int]]] = [
        [j if (i != j and weight[i][j] != INF) else None for j in range(n)]
        for i in range(n)
    ]

    if verbose:
        print("Исходная матрица D (D^0):")
        _print_matrix(dist)

    for k in range(n):
        for i in range(n):
            if dist[i][k] == INF:
                continue
            for j in range(n):
                through_k = dist[i][k] + dist[k][j]
                if through_k < dist[i][j]:
                    dist[i][j] = through_k
                    nxt[i][j] = nxt[i][k]

        if verbose:
            print(f"\nМатрица D^{k + 1} (разрешены промежуточные вершины 1..{k + 1}):")
            _print_matrix(dist)

    for i in range(n):
        if dist[i][i] < 0:
            raise ValueError(
                f"Обнаружен контур отрицательной длины (вершина {i + 1}). "
                "Алгоритм Флойда неприменим."
            )

    return dist, nxt


def reconstruct_path(nxt: List[List[Optional[int]]], i: int, j: int
                     ) -> Optional[List[int]]:
    if i == j:
        return [i]
    if nxt[i][j] is None:
        return None
    path = [i]
    while i != j:
        i = nxt[i][j]
        if i is None:
            return None
        path.append(i)
    return path


def _fmt(x: float) -> str:
    return "∞" if x == INF else str(int(x) if float(x).is_integer() else x)


def _print_matrix(m: List[List[float]]) -> None:
    n = len(m)
    header = "      " + "".join(f"{j + 1:>6}" for j in range(n))
    print(header)
    for i in range(n):
        row = "".join(f"{_fmt(m[i][j]):>6}" for j in range(n))
        print(f"{i + 1:>4}  {row}")


def _demo() -> None:
    D = [
        [   0,  10,  18,   8, INF, INF],
        [  10,   0,  16,   9,  21, INF],
        [ INF,  16,   0, INF, INF,  15],
        [   7,   9, INF,   0, INF,  12],
        [ INF, INF, INF, INF,   0,  23],
        [ INF, INF,  15, INF,  23,   0],
    ]

    print("=" * 70)
    print("АЛГОРИТМ ФЛОЙДА — пример из документа (6 вершин)")
    print("=" * 70)

    dist, nxt = floyd(D, verbose=True)

    print("\n" + "-" * 70)
    print("ИТОГ: матрица длин кратчайших путей (D^6):")
    _print_matrix(dist)

    print("\nТаблица кратчайших путей между всеми парами вершин:")
    for i in range(len(D)):
        for j in range(len(D)):
            if i == j:
                continue
            path = reconstruct_path(nxt, i, j)
            if path is None:
                print(f"  {i + 1} -> {j + 1}:  пути нет")
            else:
                human = "-".join(str(v + 1) for v in path)
                print(f"  d{i + 1}-{j + 1} = {human:<14} (длина {_fmt(dist[i][j])})")


if __name__ == "__main__":
    _demo()
