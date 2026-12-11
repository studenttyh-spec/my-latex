"""Route editable diagram connectors through gaps between node boxes."""
import re


PORTS = ("top", "bottom", "left", "right")
DIRECTIONS = {"top": (0, -1), "bottom": (0, 1), "left": (-1, 0), "right": (1, 0)}
CLEARANCE = 14


def node_box(node, padding=0):
    return (node["_x"] - padding, node["_y"] - padding,
            node["_w"] + 2 * padding, node["_h"] + 2 * padding)


def segment_hits(start, end, box):
    """Clip a straight segment to the interior of the given rectangle."""
    if start == end:  # a zero-length segment is not a crossing
        return False
    low, high = 0.0, 1.0
    x, y, w, h = box
    for a, b, minimum, maximum in zip(start, end, (x, y), (x + w, y + h)):
        if a == b:
            if not minimum < a < maximum:
                return False
            continue
        left, right = sorted(((minimum - a) / (b - a), (maximum - a) / (b - a)))
        low, high = max(low, left), min(high, right)
        if low >= high:
            return False
    return low < high


def hits_route(points, box):
    return any(segment_hits(a, b, box) for a, b in zip(points, points[1:]))


def _path_tokens(path):
    """Split a path into uppercase commands and signed integer/decimal scalars."""
    tokens, index, size = [], 0, len(path)
    while index < size:
        char = path[index]
        if char in " \t\r\n,":
            index += 1
            continue
        if char in "MLC":
            tokens.append(char)
            index += 1
            continue
        if char.isalpha():
            return None
        match = re.match(r"[-+]?(?:\d+\.\d*|\.\d+|\d+)", path[index:])
        if not match:
            return None
        tokens.append(match.group())
        index += match.end()
    return tokens


def path_points(path):
    """Read absolute M/L segments or the renderer's single cubic feedback loop."""
    if not isinstance(path, str):
        return None
    tokens = _path_tokens(path)
    if not tokens or tokens[0] != "M":
        return None

    def scalars(start):
        values = []
        while start < len(tokens) and not tokens[start].isalpha():
            values.append(float(tokens[start]))
            start += 1
        return values, start

    values, index = scalars(1)
    if len(values) != 2:
        return None
    points = [(values[0], values[1])]
    cubic, saw_line = None, False
    while index < len(tokens):
        command = tokens[index]
        values, index = scalars(index + 1)
        if not values or len(values) % 2:
            return None
        if command == "L":
            if cubic is not None:
                return None
            saw_line = True
            points.extend(zip(values[::2], values[1::2]))
        elif command == "C":
            if saw_line or cubic is not None or len(values) != 6 or index != len(tokens):
                return None
            cubic = values
            points.extend(zip(values[::2], values[1::2]))
        else:
            return None
    if cubic is None and not saw_line:
        return None
    if cubic is None:
        return points
    samples = []
    for sample in range(49):
        t = sample / 48
        factors = ((1-t)**3, 3*(1-t)**2*t, 3*(1-t)*t*t, t**3)
        samples.append(tuple(sum(f * point[axis] for f, point in zip(factors, points))
                             for axis in (0, 1)))
    return samples


def _compact(points):
    result = []
    for point in points:
        if result and result[-1] == point:
            continue
        if len(result) >= 2:
            a, b = result[-2:]
            if any(a[i] == b[i] == point[i] and
                   min(a[1-i], point[1-i]) <= b[1-i] <= max(a[1-i], point[1-i])
                   for i in (0, 1)):
                result.pop()
        result.append(point)
    return result


def _length(a, b):
    return abs(a[0] - b[0]) + abs(a[1] - b[1])


def route_detour(source, target, nodes, preferred, anchor, left, top):
    obstacle_nodes = [node for node in nodes if node is not source and node is not target]
    obstacles = [node_box(node, CLEARANCE) for node in obstacle_nodes]
    if not any(hits_route(preferred, box) for box in obstacles):
        return None
    obstacles_all = obstacles + [node_box(source), node_box(target)]
    lanes_x = {left}
    lanes_y = {top}
    for x, y, w, h in obstacles_all:
        lanes_x.update((x - 2, x + w + 2))
        lanes_y.update((y - 2, y + h + 2))
    xs = sorted(x for x in lanes_x if x >= left)
    ys = sorted(y for y in lanes_y if y >= top)
    chosen = None
    best_rank = None
    for sp in PORTS:
        sx, sy = start = anchor(source, sp)
        dx, dy = DIRECTIONS[sp]
        a = sx + dx * CLEARANCE, sy + dy * CLEARANCE
        if a[0] < left or a[1] < top or any(segment_hits(start, a, box) for box in obstacles):
            continue
        for tp in PORTS:
            tx, ty = finish = anchor(target, tp)
            dx, dy = DIRECTIONS[tp]
            b = tx + dx * CLEARANCE, ty + dy * CLEARANCE
            if b[0] < left or b[1] < top or any(segment_hits(b, finish, box) for box in obstacles):
                continue
            bends = [[(a[0], b[1])], [(b[0], a[1])]]
            bends.extend([(x, a[1]), (x, b[1])] for x in xs)
            bends.extend([(a[0], y), (b[0], y)] for y in ys)
            for bend in bends:
                middle = [a, *bend, b]
                if any(hits_route(middle, box) for box in obstacles_all):
                    continue
                points = _compact([start, *middle, finish])
                if len(points) < 2:
                    continue
                # Prefer distinct stubs at both ends when a detour is required.
                reused_ports = int(_length(start, preferred[0]) < 0.2) + int(_length(finish, preferred[-1]) < 0.2)
                length = sum(_length(x, y) for x, y in zip(points, points[1:]))
                rank = (reused_ports, length + 10 * (len(points) - 2),
                        len(points))
                if best_rank is None or rank < best_rank:
                    chosen, best_rank = points, rank
    return chosen


def detour_path(points):
    line = " ".join(
        "%s %.1f %.1f" % ("M" if i == 0 else "L", *point)
        for i, point in enumerate(points))
    horizontal = [(a, b) for a, b in zip(points, points[1:]) if a[1] == b[1]]
    a, b = max(horizontal or list(zip(points, points[1:])), key=lambda pair: _length(*pair))
    center = ((a[0] + b[0]) / 2.0, (a[1] + b[1]) / 2.0)
    return line, center

