"""服务端渲染 SVG：迷你趋势线与详情曲线（无外部 JS 依赖）。"""


def _points(values: list[float], width: int, height: int) -> str:
    n = len(values)
    lo, hi = min(values), max(values)
    pad = 4
    span = hi - lo
    coords: list[tuple[float, float]] = []
    for i, v in enumerate(values):
        x = (i / (n - 1)) * (width - 2 * pad) + pad if n > 1 else width / 2
        norm = (v - lo) / span if span else 0.5
        y = pad + (1 - norm) * (height - 2 * pad)
        coords.append((x, y))
    return " ".join(f"{x:.1f},{y:.1f}" for x, y in coords)


def _svg(width: int, height: int, points: str) -> str:
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" '
        f'viewBox="0 0 {width} {height}">'
        f'<polyline fill="none" stroke="#e05600" stroke-width="1.5" points="{points}"/>'
        "</svg>"
    )


def sparkline_svg(values: list[float], width: int = 120, height: int = 30) -> str:
    if not values:
        return "<svg></svg>"
    return _svg(width, height, _points(values, width, height))


def curve_svg(values: list[float], width: int = 600, height: int = 160) -> str:
    if not values:
        return "<svg></svg>"
    return _svg(width, height, _points(values, width, height))
