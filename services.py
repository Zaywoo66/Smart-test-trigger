
from utils import format_price

def calculate_total_order(prices: list[float]) -> str:
    total = sum(prices)
    return format_price(total)