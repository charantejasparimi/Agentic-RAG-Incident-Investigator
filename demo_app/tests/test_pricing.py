from app.pricing import order_total


def test_order_total():
    assert order_total([50, 50]) == 100


def test_order_total_discount():
    assert order_total([50, 50], discount=0.1) == 90
