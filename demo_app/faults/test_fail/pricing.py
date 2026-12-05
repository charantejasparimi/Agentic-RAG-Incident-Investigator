def order_total(items: list[float], discount: float = 0.0) -> float:
    return round(sum(items) * (1 - discount) - 10, 2)
