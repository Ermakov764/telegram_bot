# Технический аудит (фокус: финансы, доступ, конкурентность)

Дата: 2026-12-17. Область: сценарии потери денег, зависания заказа, утечки
чужих данных и отказа CRM. Это точечный аудит, а не полный разбор всех шести
направлений.

## Резюме

Прямых дефектов «двойное списание / двойной возврат / двойная выплата» не
найдено — эти инварианты закрыты проверками статусов и журналом финансовых
операций. Выявлены два реальных риска: (1) менеджер может завысить сумму
выплаты исполнителю без независимого утверждения (осознанно принято на текущем
этапе — менеджеры доверенные), (2) dev-обход аутентификации зависел от двух
независимых флагов и был закрыт fail-closed.

## Находки

### A1. HIGH — dev-обход аутентификации через два независимых флага (ИСПРАВЛЕНО)

- Файлы: `bot/webapp_auth.py` (`dev_*_from_headers`), `bot/config.py`,
  `bot/webapp_api.py` (`_idempotency_identity`, `_user_for_file_download`).
- Суть: `WEBAPP_DEV_BYPASS` и `WEBAPP_PRODUCTION` были независимы. При
  `WEBAPP_DEV_BYPASS=1` и невыставленном `WEBAPP_PRODUCTION` любой мог через
  `X-Dev-Manager-Id` / `X-Dev-Customer-Id` выдать себя за менеджера/заказчика.
- Исправление: введён единый `settings.dev_bypass_enabled`; strict-режим
  (`WEBAPP_PRODUCTION=1`) всегда гасит dev-bypass; `FORBID_INSECURE_DEFAULTS=1`
  теперь требует `WEBAPP_PRODUCTION=1` (fail-closed на старте).
- Регрессионные тесты: `tests/test_webapp_auth_hardening.py`.

### A2. HIGH (принято) — выплату исполнителю можно завысить без утверждения

- Файлы: `bot/contract_api.py:1033` (`POST /payouts/{order_id}/adjustments`
  разрешён `manager`), `services/crm/modules/finance/payouts.py:40`
  (`add_payout_adjustment`), `services/crm/modules/finance/payouts.py:118`
  (`complete_executor_payout` не проверяет `statement.status`),
  `bot/contract_api.py:1210` (`confirm_payout` — тот же пропуск).
- Суть: роли «администратор утверждает, суперпользователь проводит» из Doc 6
  не зашиты в код — статусы `approved_by_admin` / `ready_for_payment` существуют,
  но ничто не требует их перед проведением выплаты.
- Решение: на текущем этапе менеджеры доверенные, gate `approved_by_admin` не
  вводим. Вернуться к этому пункту перед работой с реальными деньгами.

### A3. MEDIUM — статусы ведомости выплат без машины состояний

- Файлы: `services/crm/modules/finance/ledger.py:102` (`set_status`),
  `services/crm/modules/finance/payouts.py:85` (`set_payout_statement_status`).
- Суть: разрешены произвольные переходы (`ready_for_payment → calculated` и т.п.),
  workflow согласования носит информационный характер.

### A4. MEDIUM — глобальный advisory lock + внешний I/O внутри транзакции

- Файлы: `bot/crm_dialog_worker.py:96`, фоновые циклы напоминаний/outbox.
- Суть: полная сериализация записей и Telegram-вызовы под lock. Скоуп-транзакция
  для payment-маршрута — первый шаг; фоновые циклы ещё не переведены.

### A5. LOW — префиксный резолв сущностей на мутирующих маршрутах

- Файлы: `bot/webapp_api.py:417` (`_resolve_app`/`_resolve_order` → `find_by_id_prefix(id[:8])`).
- Суть: при совпадении 8-символьного префикса возможен резолв не в ту сущность.

## Что уже защищено (проверено)

- Двойное подтверждение оплаты: `bot/storage.py:1414`, `_confirm_scheduled_payment`
  (`bot/storage.py:1220`), `services/crm/modules/finance/schedule.py:342`
  (`confirmed_history`, `applied = min(due, actual)`).
- Двойной возврат: `bot/storage.py:3376` (`complete_refund`).
- Двойная выплата: `bot/contract_api.py:1220`, `payouts.py:139`.
- Возврат ≤ полученного: `bot/manager_panel_work.py:116`, `cancel_paid_order`.
- Доступ к файлам: `bot/webapp_api.py:1312` + `file_belongs_to_application` +
  HMAC `dl` + `accessible`.
- Неизменяемость журнала: `bot/crm_financial_registry.py:68` (`synchronize`).
