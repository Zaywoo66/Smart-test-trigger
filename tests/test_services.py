
from services import calculate_total_order

def test_calculate_total_order():
    assert calculate_total_order([10.5, 20.5]) == "31.00 USD"