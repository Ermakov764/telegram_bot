# Responsive UX — матрица приёмки (production)

Автоматизировано частично: `scripts/test_manager_responsive_e2e.py` (UX-01 overflow), `scripts/test_manager_list_api.py` (UX-03).

| ID | P | Сценарий | Авто / ручная |
|---|---|---|---|
| UX-01 | P0 | 4 вкладки, нет overflow документа | e2e smoke |
| UX-02 | P0 | Мобильный список, статусы воронки | ручная + list API |
| UX-03 | P0 | 250+ карточек: поиск/сортировка/пагинация на сервере | `test_manager_list_api.py` |
| UX-04 | P0 | Возврат из карточки сохраняет фильтр/якорь | ручная |
| UX-05 | P1 | Планшет split | ручная |
| UX-06 | P0 | Resize формы сохраняет шаг | ручная |
| UX-07 | P0 | Клавиатура в чате (Telegram) | ручная |
| UX-08 | P0 | Клавиатура в форме/макросе | ручная |
| UX-09 | P0 | Safe area / вырез | ручная |
| UX-10 | P0 | BackButton / Escape / крестик | ручная |
| UX-11 | P0 | Длинные строки не ломают вёрстку | ручная |
| UX-12 | P1 | Тема, шрифт, reduced motion | ручная |
| UX-13–UX-22 | P0 | Wizard заказа, валидация, офлайн | ручная + quote-draft API |
| UX-23–UX-26 | P0/P1 | Чаты, unread, поиск | ручная |
| UX-27–UX-28 | P1 | CRUD макросов | ручная + server templates |
| UX-29+ | P0–P2 | Файлы, финансы, выдача | ручная; preview docx/xlsx/pdf на сервере |

Полные формулировки — `docs/TZ_Responsive_UX.md` §18.2.