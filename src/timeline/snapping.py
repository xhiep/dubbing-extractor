def snap_ms(value: int, points: list[int], threshold_ms: int = 80) -> int:
    nearest = min(points, key=lambda point: abs(point - value), default=value)
    return nearest if abs(nearest - value) <= threshold_ms else value
