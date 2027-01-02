from cart import total


def test_total_without_discount() -> None:
    assert total([200, 300]) == 500
