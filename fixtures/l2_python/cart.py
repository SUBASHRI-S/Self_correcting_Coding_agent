def total(prices: list[float], discount_percent: float = 0) -> float:
    """Return the sum of the prices after a percentage discount."""
    return sum(prices) - discount_percent
