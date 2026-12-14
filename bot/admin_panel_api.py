"""Administrator Mini App API (V1.1 production)."""

from __future__ import annotations

from bot.admin_api_schemas import (
    AnnounceIn as AnnounceIn,
    AssignIn as AssignIn,
    BulkPlanItem as BulkPlanItem,
    BulkTransferIn as BulkTransferIn,
    DisputeIn as DisputeIn,
    EscalateIn as EscalateIn,
    ExecutorInviteIn as ExecutorInviteIn,
    ExecutorMetaIn as ExecutorMetaIn,
    ExternalMsgIn as ExternalMsgIn,
    FinanceNoteIn as FinanceNoteIn,
    IssueUpdateIn as IssueUpdateIn,
    MacroIn as MacroIn,
    NoteIn as NoteIn,
    NoticeReadIn as NoticeReadIn,
    OwnerThreadIn as OwnerThreadIn,
    PayoutAdjustmentIn as PayoutAdjustmentIn,
    PayoutStatusIn as PayoutStatusIn,
    ReconcileIn as ReconcileIn,
    SettingsIn as SettingsIn,
    SettingsPatchIn as SettingsPatchIn,
)

from bot.admin_panel_support import (
    _admin_notices as _admin_notices,
    _all_issues as _all_issues,
    _executor_stats as _executor_stats,
    _find_issue as _find_issue,
    _manager_ids as _manager_ids,
    _manager_stats as _manager_stats,
    _manager_unread_for_admin as _manager_unread_for_admin,
)

from bot.api_errors import call_domain, call_domain_async
from bot import admin_people_service, admin_finance_service, admin_settings_service, admin_communication_service, admin_requests_service


from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse

from bot import storage
from bot.admin_api_deps import admin_user
from bot.manager_workspace_api import workspace
from bot.webapp_auth import WebAppUser

router = APIRouter(prefix="/api/admin")


def admin_reassign(*args, **kwargs):
    from bot.admin_panel_support import admin_reassign as reassign
    return call_domain(reassign, *args, **kwargs)


@router.get("/bootstrap")
async def get_bootstrap(user: WebAppUser = Depends(admin_user)):
    return await call_domain_async(admin_requests_service.get_bootstrap, user)


@router.get("/requests")
async def admin_requests(
    kind: str = "all",
    free: bool = False,
    assigned: bool = False,
    manager_id: str = "all",
    status: str = "all",
    search: str = "",
    include_closed: bool = False,
    view: str = "list",
    offset: int = 0,
    limit: int = 50,
    user: WebAppUser = Depends(admin_user),
):
    return await call_domain_async(admin_requests_service.admin_requests, kind, free, assigned, manager_id, status, search, include_closed, view, offset, limit, user)


@router.get("/requests/{app_id}")
async def admin_request_detail(app_id: str, user: WebAppUser = Depends(admin_user)):
    return await call_domain_async(admin_requests_service.admin_request_detail, app_id, user)


@router.post("/requests/{app_id}/assign")
async def admin_assign(app_id: str, body: AssignIn, user: WebAppUser = Depends(admin_user)):
    return await call_domain_async(admin_requests_service.admin_assign, app_id, body, user)


@router.post("/bulk-transfer")
async def admin_bulk_transfer(body: BulkTransferIn, user: WebAppUser = Depends(admin_user)):
    return await call_domain_async(admin_requests_service.admin_bulk_transfer, body, user)


@router.get("/issues")
async def admin_issues(user: WebAppUser = Depends(admin_user)):
    return await call_domain_async(admin_requests_service.admin_issues, user)


@router.post("/issues/{issue_id}")
async def admin_update_issue(
    issue_id: str, body: IssueUpdateIn, user: WebAppUser = Depends(admin_user)
):
    return await call_domain_async(admin_requests_service.admin_update_issue, issue_id, body, user)


@router.post("/announce")
async def admin_announce(body: AnnounceIn, user: WebAppUser = Depends(admin_user)):
    return await call_domain_async(admin_communication_service.admin_announce, body, user)


@router.post("/reconcile")
async def admin_request_reconcile(body: ReconcileIn, user: WebAppUser = Depends(admin_user)):
    return await call_domain_async(admin_requests_service.admin_request_reconcile, body, user)


@router.get("/analytics")
async def admin_analytics(user: WebAppUser = Depends(admin_user)):
    return await call_domain_async(admin_settings_service.admin_analytics, user)


@router.get("/macros")
async def admin_list_macros(user: WebAppUser = Depends(admin_user)):
    return await call_domain_async(admin_communication_service.admin_list_macros, user)


@router.post("/macros")
async def admin_create_macro(body: MacroIn, user: WebAppUser = Depends(admin_user)):
    return await call_domain_async(admin_communication_service.admin_create_macro, body, user)


@router.put("/macros/{macro_id}")
async def admin_update_macro(
    macro_id: str, body: MacroIn, user: WebAppUser = Depends(admin_user)
):
    return await call_domain_async(admin_communication_service.admin_update_macro, macro_id, body, user)


@router.delete("/macros/{macro_id}")
async def admin_delete_macro(macro_id: str, user: WebAppUser = Depends(admin_user)):
    return await call_domain_async(admin_communication_service.admin_delete_macro, macro_id, user)


@router.get("/owner-thread")
async def admin_owner_thread(user: WebAppUser = Depends(admin_user)):
    return await call_domain_async(admin_communication_service.admin_owner_thread, user)


@router.post("/owner-thread")
async def admin_send_owner_thread(
    body: OwnerThreadIn, user: WebAppUser = Depends(admin_user),
):
    return await call_domain_async(admin_communication_service.admin_send_owner_thread, body, user)


@router.get("/health")
async def admin_health(user: WebAppUser = Depends(admin_user)):
    return await call_domain_async(admin_settings_service.admin_health, user)


@router.get("/notices")
async def admin_notices(
    unread_only: bool = False, user: WebAppUser = Depends(admin_user)
):
    return await call_domain_async(admin_communication_service.admin_notices, unread_only, user)


@router.post("/notices/read")
async def admin_notices_read(
    body: NoticeReadIn, user: WebAppUser = Depends(admin_user)
):
    return await call_domain_async(admin_communication_service.admin_notices_read, body, user)


@router.get("/journal")
async def admin_journal(limit: int = 120, user: WebAppUser = Depends(admin_user)):
    return await call_domain_async(admin_communication_service.admin_journal, limit, user)


@router.post("/disputes")
async def admin_create_dispute(body: DisputeIn, user: WebAppUser = Depends(admin_user)):
    return await call_domain_async(admin_requests_service.admin_create_dispute, body, user)


@router.post("/issues/{issue_id}/escalate")
async def admin_escalate_issue(
    issue_id: str, body: EscalateIn, user: WebAppUser = Depends(admin_user)
):
    return await call_domain_async(admin_requests_service.admin_escalate_issue, issue_id, body, user)


@router.get("/managers/{manager_id}/workspace")
async def admin_manager_workspace(
    manager_id: int, user: WebAppUser = Depends(admin_user)
):
    return await call_domain_async(admin_people_service.admin_manager_workspace, manager_id, user)


@router.get("/executors/{executor_id}")
async def admin_get_executor(executor_id: int, user: WebAppUser = Depends(admin_user)):
    return await call_domain_async(admin_people_service.admin_get_executor, executor_id, user)


@router.put("/executors/{executor_id}")
async def admin_put_executor(
    executor_id: int, body: ExecutorMetaIn, user: WebAppUser = Depends(admin_user)
):
    return await call_domain_async(admin_people_service.admin_put_executor, executor_id, body, user)


@router.post("/executors/invites")
async def admin_executor_invite(
    body: ExecutorInviteIn, user: WebAppUser = Depends(admin_user)
):
    return await call_domain_async(admin_people_service.admin_executor_invite, body, user)


@router.post("/requests/{app_id}/notes")
async def admin_request_note(
    app_id: str, body: NoteIn, user: WebAppUser = Depends(admin_user)
):
    return await call_domain_async(admin_requests_service.admin_request_note, app_id, body, user)


@router.post("/requests/{app_id}/external-message")
async def admin_external_message(
    app_id: str, body: ExternalMsgIn, user: WebAppUser = Depends(admin_user)
):
    return await call_domain_async(admin_communication_service.admin_external_message, app_id, body, user)


@router.get("/finance/operations")
async def admin_finance_operations(
    manager_id: str = "all",
    kind: str = "all",
    search: str = "",
    user: WebAppUser = Depends(admin_user),
):
    return await call_domain_async(admin_finance_service.admin_finance_operations, manager_id, kind, search, user)


@router.get("/search")
async def admin_search(q: str = "", user: WebAppUser = Depends(admin_user)):
    return await call_domain_async(admin_requests_service.admin_search, q, user)


@router.get("/settings")
async def admin_get_settings(user: WebAppUser = Depends(admin_user)):
    return await call_domain_async(admin_settings_service.admin_get_settings, user)


@router.put("/settings")
async def admin_put_settings(body: SettingsIn, user: WebAppUser = Depends(admin_user)):
    return await call_domain_async(admin_settings_service.admin_put_settings, body, user)


@router.get("/settings/registry")
async def admin_settings_registry(user: WebAppUser = Depends(admin_user)):
    return await call_domain_async(admin_settings_service.admin_settings_registry, user)


@router.patch("/settings/{key}")
async def admin_patch_setting(
    key: str,
    body: SettingsPatchIn,
    user: WebAppUser = Depends(admin_user),
):
    return await call_domain_async(admin_settings_service.admin_patch_setting, key, body, user)


@router.get("/audit")
async def admin_audit(
    entity_type: str = "",
    entity_id: str = "",
    action: str = "",
    limit: int = 200,
    user: WebAppUser = Depends(admin_user),
):
    return await call_domain_async(admin_settings_service.admin_audit, entity_type, entity_id, action, limit, user)


@router.get("/payouts")
async def admin_payouts(user: WebAppUser = Depends(admin_user)):
    return await call_domain_async(admin_finance_service.admin_payouts, user)


@router.get("/payouts/{order_id}")
async def admin_payout_statement(order_id: str, user: WebAppUser = Depends(admin_user)):
    return await call_domain_async(admin_finance_service.admin_payout_statement, order_id, user)


@router.post("/payouts/{order_id}/adjustments")
async def admin_payout_adjustment(
    order_id: str,
    body: PayoutAdjustmentIn,
    user: WebAppUser = Depends(admin_user),
):
    return await call_domain_async(admin_finance_service.admin_payout_adjustment, order_id, body, user)


@router.post("/payouts/{order_id}/status")
async def admin_payout_status(
    order_id: str,
    body: PayoutStatusIn,
    user: WebAppUser = Depends(admin_user),
):
    return await call_domain_async(admin_finance_service.admin_payout_status, order_id, body, user)


@router.get("/announcements")
async def admin_list_announcements(user: WebAppUser = Depends(admin_user)):
    return await call_domain_async(admin_communication_service.admin_list_announcements, user)


@router.post("/finance/{app_id}/note")
async def admin_finance_note(
    app_id: str, body: FinanceNoteIn, user: WebAppUser = Depends(admin_user)
):
    return await call_domain_async(admin_finance_service.admin_finance_note, app_id, body, user)


@router.get("/requests/{app_id}/finance")
async def admin_request_finance(app_id: str, user: WebAppUser = Depends(admin_user)):
    return await call_domain_async(admin_finance_service.admin_request_finance, app_id, user)


@router.get("/chat/threads")
async def admin_chat_threads(user: WebAppUser = Depends(admin_user)):
    return await call_domain_async(admin_communication_service.admin_chat_threads, user)


@router.get("/chat/threads/{manager_id}")
async def admin_chat_thread(manager_id: int, user: WebAppUser = Depends(admin_user)):
    return await call_domain_async(admin_communication_service.admin_chat_thread, manager_id, user)


@router.post("/chat/threads/{manager_id}")
async def admin_chat_send(
    manager_id: int,
    text: str = Form(""),
    order: str = Form(""),
    key: str = Form(...),
    reply_to: str = Form(""),
    files: list[UploadFile] = File(default=[]),
    user: WebAppUser = Depends(admin_user),
):
    from bot.manager_workspace_api import send_message

    if manager_id not in _manager_ids():
        raise HTTPException(404, "Менеджер не найден")
    return await send_message(manager_id, user, text, order, key, files, reply_to)


@router.get("/chat/files/{file_id}")
async def admin_chat_file(file_id: str, user: WebAppUser = Depends(admin_user)):
    for mid in _manager_ids():
        for message in workspace(mid).get("messages", []):
            for file in message.get("files", []):
                if file["id"] == file_id:
                    path = storage.DATA_DIR / "staff-files" / file_id
                    if not path.is_file():
                        raise HTTPException(404, "Файл отсутствует")
                    return FileResponse(
                        path,
                        filename=file["name"],
                        media_type="application/octet-stream",
                        headers={"Cache-Control": "no-store"},
                    )
    raise HTTPException(404, "Файл недоступен")


@router.get("/requests/{app_id}/conversation")
async def admin_get_conversation(
    app_id: str,
    role: str = "customer",
    after: str = "",
    limit: int = 80,
    user: WebAppUser = Depends(admin_user),
):
    return await call_domain_async(admin_requests_service.admin_get_conversation, app_id, role, after, limit, user)
