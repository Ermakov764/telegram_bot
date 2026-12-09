/* V2.29 quote wizard — step controller for mobile order form. */
(() => {
  "use strict";
  const compact =
    window.ManagerNavigation?.ux29Compact ||
    matchMedia("(max-width:1279px)");
  let step = "data";
  let wizard = null;
  const stepNames = {
    data: "Основное",
    requirements: "Техническое задание",
    materials: "Материалы",
    dates: "Сроки",
    money: "Финансы и оплата",
    stages: "Этапы",
    review: "Проверка заказа",
  };

  function stepKeys() {
    return [
      "data",
      "requirements",
      "materials",
      "dates",
      "money",
      ...($("paymentMode")?.value === "stages" ? ["stages"] : []),
      "review",
    ];
  }

  function valid(key) {
    const v = (id) => {
      const el = $(id);
      return !!el && !!el.value.trim() && el.validity.valid && !el.disabled;
    };
    switch (key) {
      case "data":
        return v("orderTitle");
      case "requirements":
        return v("orderDesc");
      case "materials":
        return true;
      case "dates":
        return v("customerDeadline") && $("executorDeadline").validity.valid;
      case "money":
        return v("price") && v("fee") && v("req");
      case "stages":
        return validateStagePlan();
      default:
        return true;
    }
  }

  function quoteSummary(k) {
    switch (k) {
      case "data":
        return $("orderTitle").value;
      case "requirements":
        return $("orderDesc").value.slice(0, 180);
      case "materials":
        return matSelected(quoteRow).length + " одобренных файлов выбрано";
      case "dates":
        return (
          "Заказчик: " +
          ($("customerDeadline").value
            ? fmtDue($("customerDeadline").value)
            : "—") +
          "; исполнитель: " +
          ($("executorDeadline").value
            ? fmtDue($("executorDeadline").value)
            : "как у заказчика")
        );
      case "money":
        return (
          "Заказчик " +
          rub(Number($("price").value)) +
          " · исполнитель " +
          rub(Number($("fee").value))
        );
      case "stages":
        return (
          readStagePlan().length +
          " этапов · " +
          ($("stageError").textContent || "Суммы и сроки согласованы")
        );
      default:
        return "";
    }
  }

  function draw(scroll = true) {
    if (!wizard || !$("modal").open || action !== "quote") return;
    const keys = stepKeys();
    if (!keys.includes(step)) step = "money";
    const n = keys.indexOf(step);
    const final = step === "review";
    for (const [k, els] of Object.entries(wizard.groups))
      for (const e of els) e.classList.toggle("ux29-hidden", k !== step);
    wizard.nav.querySelector("select").innerHTML = keys
      .map(
        (k, i) =>
          `<option value="${k}" ${k === step ? "selected" : ""}>${i + 1}. ${stepNames[k]}</option>`,
      )
      .join("");
    wizard.nav.querySelector(".ux29-steps").innerHTML = keys
      .map(
        (k, i) =>
          `<i class="${i === n ? "current" : valid(k) ? "done" : ""}"></i>`,
      )
      .join("");
    wizard.nav.querySelector("[data-wiz-count]").textContent =
      "Шаг " + (n + 1) + " из " + keys.length;
    wizard.prev.disabled = n === 0;
    wizard.next.hidden = final;
    $("confirm").classList.toggle("ux29-hidden", !final);
    $("confirm").disabled = !validateQuote();
    wizard.next.disabled = false;
    wizard.next.textContent = "Продолжить →";
    wizard.prev.classList.toggle("ux29-hidden", final);
    if (final)
      wizard.summary.innerHTML =
        "<h3>Перед отправкой заказчику</h3><p class=\"ux29-step-intro\">Проверьте условия и состав файлов. Нажмите на раздел, чтобы изменить его.</p>" +
        keys
          .filter((k) => k !== "review")
          .map(
            (k) =>
              `<button type="button" class="ux29-review-row" data-ux29-goto="${k}"><span class="ux29-review-check ${valid(k) ? "" : "missing"}">${valid(k) ? "✓" : "!"}</span><span>${esc(stepNames[k])}<small>${esc(quoteSummary(k))}</small></span><span style="flex:none">›</span></button>`,
          )
          .join("") +
        '<p class="ux29-step-intro">К оплате сейчас: ' +
        esc(rub(Number(quotePaymentAmount()))) +
        " · макросы реквизитов и комментарий видит заказчик, маржу — только менеджер.</p>";
    if (scroll) $("fields").scrollTop = 0;
  }

  function goto(k) {
    if (!stepKeys().includes(k)) return;
    step = k;
    draw();
  }

  function setup() {
    if (!$("modal").classList.contains("quote-modal") || !$("orderTitle"))
      return;
    $("modal").classList.add("ux29-wizard");
    const grid = $("fields").querySelector(".quote-grid");
    if (!grid) return;
    const blocks = Object.fromEntries(
      [...grid.querySelectorAll("[data-quote-block]")].map((d) => [
        d.dataset.quoteBlock,
        d,
      ]),
    );
    if (!blocks.data) return;
    Object.values(blocks).forEach((d) => (d.open = true));
    const data = blocks.data.querySelector(".quote-body");
    const children = [...data.children];
    const idx = children.indexOf(
      data.querySelector('label[for="orderDesc"]'),
    );
    const end = children.indexOf($("orderDesc"));
    const parts = {
      data: document.createElement("div"),
      requirements: document.createElement("div"),
      materials: document.createElement("div"),
    };
    children.forEach((c, i) =>
      (i < idx ? parts.data : i <= end ? parts.requirements : parts.materials).append(c),
    );
    for (const [k, p] of Object.entries(parts)) {
      p.dataset.ux29Part = k;
      data.append(p);
    }
    parts.requirements.querySelector("#orderDesc").rows = 9;
    parts.requirements.insertAdjacentHTML(
      "beforeend",
      '<small class="ux29-note">Опишите результат, объём, формат и критерии приёмки. Не вставляйте внутренние заметки.</small>',
    );
    const groups = {
      data: [parts.data],
      requirements: [parts.requirements],
      materials: [parts.materials],
      dates: [blocks.dates.closest(".quote-group")],
      money: [
        blocks.money.closest(".quote-group"),
        blocks.pay.closest(".quote-group"),
      ],
      stages: [blocks.stages],
      review: [blocks.comment.closest(".quote-group")],
    };
    const summary = document.createElement("div");
    summary.className = "ux29-review-summary";
    groups.review[0].before(summary);
    groups.review.unshift(summary);
    const nav = document.createElement("div");
    nav.className = "ux29-wizard-nav";
    nav.innerHTML =
      '<div class="ux29-row"><small data-wiz-count>Шаг 1</small><span class="ux29-spacer"></span><small>Черновик · сервер</small></div><div class="ux29-steps" aria-hidden="true"></div><select aria-label="Раздел формы"></select>';
    $("modalTitle").after(nav);
    const prev = document.createElement("button");
    prev.className = "secondary";
    prev.type = "button";
    prev.id = "ux29Prev";
    prev.textContent = "← Назад";
    const next = document.createElement("button");
    next.className = "primary";
    next.type = "button";
    next.id = "ux29Next";
    next.textContent = "Продолжить →";
    $("confirm").before(prev, next);
    wizard = { groups, nav, prev, next, summary };
    step = "data";
    nav.querySelector("select").onchange = (e) => goto(e.target.value);
    prev.onclick = () => {
      const k = stepKeys();
      goto(k[Math.max(0, k.indexOf(step) - 1)]);
    };
    next.onclick = () => {
      if (!valid(step)) {
        const invalid = groups[step]
          ?.flatMap((e) => [...e.querySelectorAll("input,textarea,select")])
          .find((e) => !e.disabled && e.willValidate && !e.validity.valid);
        if (invalid) {
          invalid.reportValidity();
          invalid.focus();
        } else toast("Заполните обязательные поля текущего шага");
        return;
      }
      const k = stepKeys();
      goto(k[Math.min(k.length - 1, k.indexOf(step) + 1)]);
    };
    summary.onclick = (e) => {
      const k = e.target.closest("[data-ux29-goto]")?.dataset.ux29Goto;
      if (k) goto(k);
    };
    $("modal").addEventListener(
      "close",
      () => {
        nav.remove();
        prev.remove();
        next.remove();
        $("confirm").classList.remove("ux29-hidden");
        $("modal").classList.remove("ux29-wizard");
        wizard = null;
      },
      { once: true },
    );
    $("fields")
      .querySelectorAll("input[type=number]")
      .forEach((i) => (i.inputMode = "decimal"));
    draw();
  }

  const oldShow = showModal;
  showModal = function (edit = false) {
    const ret = oldShow(edit);
    if ($("modal").open && action === "quote" && compact.matches) setup();
    return ret;
  };
  $("form").addEventListener(
    "submit",
    (e) => {
      if (wizard && action === "quote" && step !== "review") {
        e.preventDefault();
        e.stopImmediatePropagation();
        wizard.next.click();
      }
    },
    true,
  );
  $("form").addEventListener(
    "invalid",
    (e) => {
      if (!wizard) return;
      const k = Object.keys(wizard.groups).find((k) =>
        wizard.groups[k].some((x) => x.contains(e.target)),
      );
      if (k && k !== step) goto(k);
    },
    true,
  );
  $("form").addEventListener("change", (e) => {
    if (wizard && e.target.id === "paymentMode") draw(false);
  });

  window.ManagerFormController = Object.freeze({ setup, draw, goto });
})();