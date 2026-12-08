/* Commands from the design use persisted server transitions. */
async function submitPayout(row, payoutId, input, dialog) {
  const payout = row.payouts.find(item => item.id === payoutId);
  if (!payout || payout.status !== "requisites_confirmed") {
    toast("Дождитесь подтверждения реквизитов исполнителем");
    return;
  }
  const files = [...input.files];
  if (files.length !== 1) return toast("Выберите один чек перевода");
  const requisitesVersion = payout.requisites_version;
  const fileIds = await uploadManagerFiles(row, files, "payout");
  if (!fileIds.length) return;
  await runServerCommand(row, "payout.confirm", {payoutId, requisitesVersion, fileIds}, () => dialog.close());
}

async function handleManagerSubmit(event) {
  const row = get();
  if (event.target.id === "managerActionForm") {
    await submitManagerAction();
  } else if (event.target.id === "stagePayoutForm") {
    await submitPayout(payoutTarget.r, payoutTarget.r.paymentStages[payoutTarget.i].payoutId, $("stagePayoutReceipt"), $("stagePayoutDialog"));
  } else if (event.target.id === "stageChangeForm") {
    await runServerCommand(specEdit.r, "stage.update_spec", {stage:specEdit.i, text:$("stageChangeText").value.trim(), reason:$("stageChangeReason").value.trim()}, () => $("stageChangeDialog").close());
  } else if (event.target.id === "form" && action === "payout") {
    await submitPayout(row, row.payouts.find(item => item.status !== "paid")?.id, $("receipt"), $("modal"));
  } else if (event.target.id === "form" && action === "refund") {
    const ids = await uploadManagerFiles(row, [...$("refundReceipt").files], "refund");
    if (ids.length) await runServerCommand(row, "refund.confirm", {fileId:ids[0]}, () => $("modal").close());
  }
}

const designOpenPayout = openPayout;
openPayout = function (row, index) {
  designOpenPayout(row, index);
  if (!$("stagePayoutDialog").open) return;
  const payout = row.payouts.find(item => item.id === row.paymentStages[index].payoutId);
  $("stagePayoutText").textContent = `${row.displayId} · Этап ${index + 1} · ${rub(row.paymentStages[index].fee)}\n${payout?.requisites || "Ожидаются реквизиты исполнителя"}`;
  $("stagePayoutReceipt").multiple = false;
  $("stagePayoutForm").querySelector('[type="submit"]').disabled = payout?.status !== "requisites_confirmed";
};

const serverShowModal = showModal;
showModal = function (edit = false) {
  const row = get();
  if (!row) return;
  if (["review", "ready"].includes(row.status) && !edit) return openResults224(row);
  serverShowModal(edit);
  if (!$("modal").open) return;
  if (action === "payout" && !row.paymentStages) {
    const payout = row.payouts.find(item => item.status !== "paid");
    $("fields").innerHTML = `<p>К выплате <b>${rub(row.payout)}</b></p><pre>${esc(payout?.requisites || "Ожидаются подтверждённые реквизиты исполнителя")}</pre><label for="receipt">Чек перевода</label><input id="receipt" type="file" required accept="image/*,.pdf"><label><input type="checkbox" required> Перевод выполнен</label>`;
    $("confirm").disabled = payout?.status !== "requisites_confirmed";
  }
  if (action === "refund") {
    $("fields").innerHTML = `<p>К возврату <b>${rub(row.refund?.amount_rub || 0)}</b></p><p>${esc(row.refund?.reason || "")}</p><label for="refundReceipt">Чек возврата</label><input id="refundReceipt" type="file" required accept="image/*,.pdf"><label><input type="checkbox" required> Возврат выполнен</label>`;
  }
};

const designMaterialReview = renderReview223;
renderReview223 = function (row, item, mode) {
  designMaterialReview(row, item, mode);
  $("reviewConfirm223").onclick = async () => {
    const values = mode === "reject" ? {status:"excluded", rejectReason:$("reason223").value.trim()} : {status:"deleted"};
    await runServerCommand(row, "material.update", {fileId:item.id, values}, () => reviewDialog.close());
  };
};

const designMaterialRender = matRender;
matRender = function () {
  designMaterialRender();
  const host = materialDialog.querySelector(".mat-link");
  if (host) {
    const link = matRow.materialSpace.shareUrl;
    host.innerHTML = `<div><b>Ссылка для заказчика</b><small>${link ? "Заказчик может загрузить материалы по этой ссылке" : "Создайте ссылку для загрузки материалов"}</small></div><div class="mat-actions">${link ? '<button class="secondary" data-mat-copy>Копировать</button><button class="secondary" data-mat-send>Отправить заказчику</button><button class="secondary" data-mat-rotate>Отозвать</button>' : '<button class="secondary" data-mat-create>Создать ссылку</button>'}</div>`;
  }
  for (const anchor of materialDialog.querySelectorAll('a[download]')) {
    anchor.dataset.downloadFile = anchor.closest(".mat-file").querySelector("[data-preview-file]").dataset.previewFile;
    anchor.href = "#";
  }
};

window.addEventListener("click", async event => {
  const button = event.target.closest("button,a");
  if (!button) return;
  const previewId = button.matches("a[download]") && button.closest(".mat-file")?.querySelector("[data-preview-file]")?.dataset.previewFile;
  if (button.dataset.downloadFile || previewId) {
    stopLocal(event);
    const item = fileRegistry.get(button.dataset.downloadFile || previewId);
    try {downloadBlob(await serverApi.file(item.id), item.name);} catch (error) {toast(error.message);}
  } else if (button.hasAttribute("data-mat-all")) {
    stopLocal(event);
    await runServerCommand(matRow, "material.select_approved");
  } else if (button.dataset.matRestore) {
    stopLocal(event);
    await runServerCommand(matRow, "material.restore", {fileId:button.dataset.matRestore});
  } else if (button.matches("[data-mat-create],[data-mat-rotate],[data-mat-send],[data-mat-copy]")) {
    stopLocal(event);
    if (button.hasAttribute("data-mat-copy")) {
      try {await navigator.clipboard.writeText(matRow.materialSpace.shareUrl);toast("Ссылка скопирована");} catch {toast(matRow.materialSpace.shareUrl);}
    } else await runServerCommand(matRow, button.hasAttribute("data-mat-send") ? "materials.send_link" : button.hasAttribute("data-mat-rotate") ? "materials.revoke_link" : "materials.create_link");
  } else if (button.hasAttribute("data-pkg-publish")) {
    stopLocal(event);
    await runServerCommand(pkgRow, "stage.update_spec", {stage:pkgIndex, text:pkgRow.paymentStages[pkgIndex].result, reason:$("pkgReason223").value.trim(), updatePackage:true});
  } else if (button.matches("[data-res-approve],[data-res-revise],[data-res-deliver]")) {
    stopLocal(event);
    const version = resultLatest(resRow, resIndex);
    if (button.hasAttribute("data-res-deliver")) {
      const fileIds = version.delivery?.ids || deliveryIds225(resRow, resIndex, version);
      await runServerCommand(resRow, "result.deliver", {submissionId:version.id, fileIds, note:version.delivery?.note || $("resDelivery224")?.value || ""});
    } else {
      await runServerCommand(resRow, "result.review", {submissionId:version.id, decision:button.hasAttribute("data-res-approve") ? "accept" : "revise", files:version.files, feedback:$("resFeedback224")?.value || version.feedback || ""});
    }
  } else if (button.id === "chatNext" || button.id === "chatAlt") {
    stopLocal(event);
    showModal();
    if ($("decision")) {$("decision").value = button.dataset.decision;refreshVerify();}
  } else if (button.dataset.chatRole || button.id === "chatProgress" || button.dataset.macro !== undefined) {
    if (!document.querySelector(".manager-chat-frame")) return;
    stopLocal(event);
    if (button.dataset.chatRole) {chatRole=button.dataset.chatRole;renderChat(get());}
    else {
      if (button.id === "chatProgress") {chatRole="executor";renderChat(get());}
      const text = button.id === "chatProgress" ? "Подскажите, пожалуйста, как продвигается работа и когда сможете передать результат?" : macrosFor(get(), chatRole)[Number(button.dataset.macro)][1];
      const frame = document.querySelector(".manager-chat-frame");
      const insert = () => frame.contentWindow.postMessage({type:"manager-chat-draft",text}, location.origin);
      if (frame.contentDocument?.readyState === "complete") insert(); else frame.addEventListener("load", insert, {once:true});
    }
  } else if (button.dataset.chatInfo) {
    stopLocal(event);
    showChatInfo(get(), button.dataset.chatInfo);
  } else if (button.dataset.stageEvent === "invoice") {
    stopLocal(event);
    await runServerCommand(rows.find(row => row.id === button.dataset.stageOrder), "payment.resend");
  }
}, true);

window.addEventListener("change", async event => {
  if (event.target.id === "deliveryUpload225") {
    stopLocal(event);
    const version = resultLatest(resRow, resIndex);
    const ids = await uploadManagerFiles(resRow, [...event.target.files], "delivery");
    const fresh = resultLatest(resRow, resIndex);
    fresh.extras225 = [...(version.extras225 || []), ...ids.map(id => ({id, source:"manager"}))];
    drawResults224();
  }
}, true);

fileStack = function (ids, removable = false) {
  return `<div class="file-stack">${ids.map(id => {
    const item = fileRegistry.get(id);
    if (!item) return "";
    return `<div class="file"><span>${esc(item.name)} <small>${fileSize(item.size)}</small></span><button type="button" class="secondary" data-preview-file="${esc(id)}">Посмотреть</button><button type="button" class="secondary" data-download-file="${esc(id)}">Скачать</button>${removable ? `<button type="button" class="secondary" data-remove-file="${esc(id)}" aria-label="Убрать файл">×</button>` : ""}</div>`;
  }).join("")}</div>`;
};

initReqMacros = function (row) {
  let editingId = null;
  const panel = $("reqMacroPanel");
  const list = $("reqMacroList");
  $("req").addEventListener("input", () => { delete $("req").dataset.template; });
  const draw = () => {
    list.innerHTML = reqMacros.map(item => `<button type="button" class="secondary" data-server-macro="${esc(item.id)}">${esc(item.name)}</button>`).join("");
    const selected = reqMacros.find(item => item.id === editingId);
    panel.innerHTML = `<h3>Мои шаблоны реквизитов</h3>${reqMacros.map(item => `<div class="req-macro-row"><span>${esc(item.name)}</span><button type="button" class="secondary" data-server-edit="${esc(item.id)}">Изменить</button><button type="button" class="secondary" data-server-delete="${esc(item.id)}">Удалить</button></div>`).join("")}<label for="reqMacroName">Название</label><input id="reqMacroName" maxlength="80" value="${esc(selected?.name || "")}"><label for="reqMacroText">Реквизиты</label><textarea id="reqMacroText" maxlength="2000">${esc(selected?.text || "")}</textarea><small>Можно использовать {amount}, {order}, {customer}.</small><button type="button" class="primary" id="serverMacroSave">Сохранить</button><button type="button" class="secondary" id="serverMacroNew">Новый шаблон</button>`;
  };
  $("manageReqMacros").onclick = () => {panel.hidden=!panel.hidden;$("manageReqMacros").setAttribute("aria-expanded", String(!panel.hidden));};
  list.onclick = event => {
    const id = event.target.closest("button")?.dataset.serverMacro;
    const item = reqMacros.find(item => item.id === id);
    if (!item) return;
    $("req").dataset.template = item.text;
    $("req").value = item.text.replace(/\{(amount|order|customer)\}/g, (_, key) => ({amount:quotePaymentAmount(),order:row.displayId,customer:row.person})[key]);
    saveQuoteDraft();
  };
  panel.onclick = async event => {
    const button = event.target.closest("button");
    if (!button) return;
    if (button.dataset.serverEdit) {editingId=button.dataset.serverEdit;draw();return;}
    if (button.id === "serverMacroNew") {editingId=null;draw();return;}
    const deleting = button.dataset.serverDelete;
    if (!deleting && button.id !== "serverMacroSave") return;
    button.disabled = true;
    try {
      const id = deleting || editingId;
      await serverApi.request(`/api/manager/requisites-templates${id ? "/" + encodeURIComponent(id) : ""}`, {method:deleting ? "DELETE" : id ? "PUT" : "POST", body:deleting ? undefined : {title:$("reqMacroName").value.trim(),body:$("reqMacroText").value.trim()}});
      const snapshot = await serverApi.bootstrap();
      reqMacros=snapshot.requisiteMacros;
      editingId=null;
      draw();
      toast("Шаблоны сохранены");
    } catch (error) {toast(error.message);button.disabled=false;}
  };
  draw();
};

const initialDetail = renderDetail;
renderDetail = function () {
  initialDetail();
  const row = get();
  if (!row?.owner || tab === "chat") return;
  const detail = $("detail");
  const openDispute = row.disputes?.find(item => item.status === "open");
  const cancelRequest = row.cancelRequest?.status === "pending" ? row.cancelRequest : null;
  const actions = document.createElement("section");
  actions.className = "manager-work-actions";
  if (openDispute) {
    actions.innerHTML += `<div class="mat-notice"><b>Спор заказчика</b><p>${esc(openDispute.reason)}</p><button class="secondary" data-manager-action="dispute">Указать решение</button></div>`;
  }
  if (cancelRequest) {
    actions.innerHTML += `<div class="mat-notice"><b>Запрос на отмену</b><p>${esc(cancelRequest.reason)}</p><button class="secondary" data-manager-action="decline">Отклонить запрос</button></div>`;
  }
  if (["quote", "wait", "assign", "work", "agree", "review", "revision"].includes(row.status)) {
    actions.innerHTML += '<button class="secondary" data-manager-action="cancel">Отменить заявку или заказ</button>';
  }
  if (row.orderId && row.executor && ["work", "agree"].includes(row.status)) {
    actions.innerHTML += '<button class="secondary" data-manager-action="reassign">Передать другому исполнителю</button>';
  }
  if (row.orderId && row.status !== "closed") {
    actions.innerHTML += '<button class="secondary" data-manager-action="deadline">Изменить срок исполнителя</button>';
  }
  if (row.orderStatus === "reassignment_pending" && row.executor) {
    actions.innerHTML += '<button class="secondary" data-manager-direct="order.resume">Продолжить с исполнителем</button>';
  }
  if (row.orderStatus === "awaiting_executor") {
    actions.innerHTML += '<button class="secondary" data-manager-direct="offers.resend">Повторить поиск исполнителя</button>';
  }
  if (row.forumEnabled) {
    actions.innerHTML += row.forumLink ? `<a class="secondary" href="${esc(row.forumLink)}" target="_blank" rel="noopener">Открыть тему менеджеров</a>` : '<button class="secondary" data-manager-direct="forum.open">Создать тему менеджеров</button>';
  }
  if (row.executorAcceptanceUnread) {
    actions.innerHTML += '<button class="secondary" data-manager-direct="acceptance.seen">Исполнитель принял заказ · прочитано</button>';
  }
  if (actions.children.length) detail.append(actions);
};

const managerActionDialog = document.createElement("dialog");
managerActionDialog.className = "manager-action-dialog";
document.body.append(managerActionDialog);
let pendingManagerAction = null;
async function submitManagerAction() {
  const {row, action, openDispute} = pendingManagerAction;
  const reason = $("managerActionReason")?.value.trim();
  const command = {cancel:"order.cancel",reassign:"assignment.reject",dispute:"dispute.resolve",decline:"cancellation.decline",deadline:"order.deadline"}[action];
  const payload = action === "deadline" ? {deadline:$("managerDeadline").value} : action === "dispute" ? {disputeId:openDispute.id,decision:reason} : {reason,...(action === "cancel" && row.orderId ? {amount:$("refundAmount").value} : {})};
  await runServerCommand(row, command, payload, () => managerActionDialog.close());
}
window.addEventListener("click", event => {
  const direct = event.target.closest("[data-manager-direct]");
  if (direct) {
    stopLocal(event);
    void runServerCommand(get(), direct.dataset.managerDirect);
    return;
  }
  const button = event.target.closest("[data-manager-action]");
  if (!button) return;
  stopLocal(event);
  const row = get();
  const action = button.dataset.managerAction;
  const openDispute = row.disputes?.find(item => item.status === "open");
  pendingManagerAction = {row, action, openDispute};
  const labels = {cancel:"Отменить заявку или заказ",reassign:"Передать другому исполнителю",dispute:"Решение по спору",decline:"Отклонить запрос на отмену",deadline:"Срок исполнителя"};
  const paid = row.paymentStages ? row.paymentStages.reduce((sum, stage) => sum + (stage.paid ? stage.price : 0), 0) : row.amount;
  managerActionDialog.innerHTML = `<form id="managerActionForm"><h2>${labels[action]}</h2>${action === "cancel" && row.orderId ? `<label for="refundAmount">Сумма возврата, ₽</label><input id="refundAmount" type="number" min="0" max="${paid}" value="${paid}" required>` : ""}${action === "deadline" ? `<label for="managerDeadline">Дата и время по Москве</label><input id="managerDeadline" type="datetime-local" value="${esc(row.executorDeadline || "")}" required>` : `<label for="managerActionReason">${action === "dispute" ? "Решение" : "Причина"}</label><textarea id="managerActionReason" rows="4" required maxlength="1000"></textarea>`}<div class="actions"><button type="button" class="secondary" id="closeManagerAction">Отмена</button><button type="submit" class="primary">Сохранить</button></div></form>`;
  managerActionDialog.showModal();
  $("closeManagerAction").onclick = () => managerActionDialog.close();
}, true);
