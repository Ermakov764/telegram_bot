# (code, название, запрашивать число частей при подаче — в прототипе отключено)
WORK_TYPES: list[tuple[str, str, bool]] = [
    ("lab", "Лабораторная", False),
    ("practice", "Практика", False),
    ("coursework", "Курсовая", False),
    ("thesis_higher", "Диплом ВО", False),
    ("thesis_spo", "Диплом СПО", False),
    ("article_rinc", "Статья РИНЦ", False),
    ("formatting", "Оформление", False),
]