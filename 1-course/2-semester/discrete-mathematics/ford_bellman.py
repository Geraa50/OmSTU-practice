from typing import List, Optional, Tuple

INF = float("inf")


def ford_bellman(C: List[List[float]], source: int = 0, verbose: bool = False
                 ) -> Tuple[List[List[float]], List[float]]:
    n = len(C)

    table: List[List[float]] = [[INF] * n for _ in range(n)]
    table[0][source] = 0.0

    if verbose:
        print(f"Шаг 2 (k=0): λ_{source + 1}(0)=0, остальные = ∞")

    for k in range(1, n):
        prev = table[k - 1]
        cur = table[k]
        cur[source] = 0.0

        for i in range(n):
            if i == source:
                continue
            best = prev[i]
            for j in range(n):
                if prev[j] != INF and C[j][i] != INF:
                    cand = prev[j] + C[j][i]
                    if cand < best:
                        best = cand
            cur[i] = best

        if verbose:
            print(f"Шаг 3 (k={k}): " +
                  ", ".join(f"λ_{i + 1}({k})={_fmt(cur[i])}" for i in range(n)))

    dist = table[n - 1][:]

    prev = table[n - 1]
    for i in range(n):
        if i == source:
            continue
        for j in range(n):
            if prev[j] != INF and C[j][i] != INF and prev[j] + C[j][i] < prev[i]:
                raise ValueError(
                    "Обнаружен контур отрицательной длины — "
                    "минимальный путь не определён."
                )

    return table, dist


def restore_path(C: List[List[float]], table: List[List[float]],
                 source: int, target: int, verbose: bool = False
                 ) -> Optional[List[int]]:
    n = len(C)
    if table[n - 1][target] == INF:
        return None

    path = [target]
    s = target
    k = n - 1
    while s != source:
        lam_s = table[k][s]
        found = None
        for r in range(n):
            if C[r][s] != INF and table[k - 1][r] != INF:
                if table[k - 1][r] + C[r][s] == lam_s:
                    found = r
                    if verbose:
                        print(f"  для x{s + 1}: предшественник x{r + 1} "
                              f"(λ_{r + 1}({k - 1})+c_{r + 1},{s + 1}="
                              f"{_fmt(table[k - 1][r])}+{_fmt(C[r][s])}="
                              f"{_fmt(lam_s)})")
                    break
        if found is None:
            if k - 1 > 0 and table[k - 1][s] == lam_s:
                k -= 1
                continue
            return None
        path.append(found)
        s = found
        k -= 1
        if k < 0:
            break

    path.reverse()
    return path


def _fmt(x: float) -> str:
    if x == INF:
        return "∞"
    return str(int(x) if float(x).is_integer() else x)


def _print_lambda_table(table: List[List[float]]) -> None:
    n = len(table)
    header = "  i \\ k │" + "".join(f"{k:>6}" for k in range(n))
    print(header)
    print("  " + "─" * (len(header) - 2))
    for i in range(n):
        row = "".join(f"{_fmt(table[k][i]):>6}" for k in range(n))
        print(f"  x{i + 1:<4}│{row}")


def _demo() -> None:
    C = [
        [ INF,   1, INF, INF,   3],
        [ INF, INF,   8,   7,   1],
        [ INF, INF, INF,   1,  -5],
        [ INF, INF,   2, INF, INF],
        [ INF, INF, INF,   4, INF],
    ]

    print("=" * 70)
    print("АЛГОРИТМ ФОРДА — БЕЛЛМАНА — пример из документа (n=5)")
    print("=" * 70)

    table, dist = ford_bellman(C, source=0, verbose=True)

    print("\nТаблица индексов λ_i(k) (Таблица 3 из документа):")
    _print_lambda_table(table)

    print("\nДлины минимальных путей из x1:")
    for i in range(len(C)):
        print(f"  x1 -> x{i + 1}: {_fmt(dist[i])}")

    print("\nШаг 4. Восстановление минимального пути x1 -> x3:")
    path = restore_path(C, table, source=0, target=2, verbose=True)
    if path:
        human = ", ".join(f"x{v + 1}" for v in path)
        print(f"\nМинимальный путь: {human}")
        print(f"Длина пути: {_fmt(dist[2])}")


if __name__ == "__main__":
    _demo()
