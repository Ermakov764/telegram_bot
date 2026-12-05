"""Временное правило тестовой выплаты исполнителю."""


def compensation_kopecks(price_rub: int | None) -> int | None:
    if price_rub is None or price_rub <= 0:
        return None
    return int(price_rub) * 30


def format_compensation(amount: int) -> str:
    rubles, kopecks = divmod(amount, 100)
    return f'{rubles:,}'.replace(',', ' ') + (f',{kopecks:02d}' if kopecks else '') + ' ₽'
