from collections import deque

DIRECTIONS = [(-1, 0), (1, 0), (0, -1), (0, 1)]


def find_cell(grid, value):
    for r, row in enumerate(grid):
        for c, cell in enumerate(row):
            if cell == value:
                return (r, c)
    return None


def wave_algorithm(grid):
    rows = len(grid)
    cols = len(grid[0])

    start = find_cell(grid, 1)
    finish = find_cell(grid, 2)

    if start is None or finish is None:
        raise ValueError("В матрице должны быть и старт (1), и финиш (2)")

    dist = [[-1] * cols for _ in range(rows)]
    dist[start[0]][start[1]] = 0
    print(dist)
    queue = deque([start])
    print(queue)
    while queue:
        r, c = queue.popleft()

        if (r, c) == finish:
            break

        for dr, dc in DIRECTIONS:
            nr, nc = r + dr, c + dc

            if not (0 <= nr < rows and 0 <= nc < cols):
                continue
            if grid[nr][nc] == -1:
                continue
            if dist[nr][nc] != -1:
                continue

            dist[nr][nc] = dist[r][c] + 1
            queue.append((nr, nc))

    if dist[finish[0]][finish[1]] == -1:
        return None, None

    path = []
    r, c = finish
    while (r, c) != start:
        path.append((r, c))
        current = dist[r][c]
        for dr, dc in DIRECTIONS:
            nr, nc = r + dr, c + dc
            if 0 <= nr < rows and 0 <= nc < cols and dist[nr][nc] == current - 1:
                r, c = nr, nc
                break
    path.append(start)
    path.reverse()

    return dist[finish[0]][finish[1]], path


def print_dist(grid, dist):
    for r, row in enumerate(grid):
        line = []
        for c, cell in enumerate(row):
            if cell == -1:
                line.append("###")
            elif dist[r][c] == -1:
                line.append("  .")
            else:
                line.append(f"{dist[r][c]:3}")
        print(" ".join(line))


if __name__ == "__main__":
    matrix = [
        [1,  0,  0,  0,  0],
        [-1, -1, 0, -1,  0],
        [0,   0, 0, -1,  0],
        [0,  -1, -1, -1, 0],
        [0,   0,  0,  0, 2],
    ]

    length, path = wave_algorithm(matrix)

    if path is None:
        print("Пути от старта до финиша не существует.")
    else:
        print(f"Длина пути (количество шагов): {length}")
        print(f"Путь: {path}")
