# (код, название, запрашивать число частей при подаче)
WORK_TYPES: list[tuple[str, str, bool]] = [
    ("lab", "Лабораторная", False),
    ("practice", "Практика", False),
    ("coursework", "Курсовая", False),
    ("thesis_higher", "Диплом ВО", True),
    ("thesis_spo", "Диплом СПО", True),
    ("article_rinc", "Статья РИНЦ", False),
    ("article_vak3", "Статья ВАК-3", False),
    ("article_vak2", "Статья ВАК-2", False),
    ("article_vak1", "Статья ВАК-1", False),
    ("formatting", "Оформление", False),
]