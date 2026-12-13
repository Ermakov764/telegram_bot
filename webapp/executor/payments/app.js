const tg = window.Telegram?.WebApp;
tg?.ready();
tg?.expand();
const $ = (id) => document.getElementById(id);
const money = (value) => value === null || value === undefined ? 'Уточняется' : new Intl.NumberFormat('ru-RU', {style:'currency',currency:'RUB',maximumFractionDigits:2}).format(value / 100);
const date = (value) => value ? new Date(value).toLocaleString('ru-RU', {timeZone:'Europe/Moscow'}) + ' МСК' : '';
let data = {payouts:[],totals:{}};
let filter = 'all';
let receiptUrl = null;
let busy = false;
function element(tag, text, className) {
  const node = document.createElement(tag);
  if (text !== undefined) node.textContent = text;
  if (className) node.className = className;
  return node;
}
async function apiRequest(path, body) {
  const controller = new AbortController();
  const timeout = setTimeout(() => controller.abort(), 30000);
  try {
    const response = await fetch('/api/executor/payments' + path, {
      method: body === undefined ? 'GET' : 'POST',
      headers: {'X-Telegram-Init-Data': tg?.initData || '', 'Content-Type':'application/json'},
      body: body === undefined ? undefined : JSON.stringify(body),
      cache:'no-store',
      signal: controller.signal
    });
    if (!response.ok) {
      const result = await response.json().catch(() => ({}));
      throw new Error(typeof result.detail === 'string' ? result.detail : 'Не удалось выполнить действие. Повторите попытку.');
    }
    return await (path.endsWith('/receipt') ? response.blob() : response.json());
  } finally {
    clearTimeout(timeout);
  }
}
async function api(path, body) {
  const attempts = body === undefined ? 2 : 1;
  for (let attempt = 0; attempt < attempts; attempt++) {
    try {
      return await apiRequest(path, body);
    } catch (error) {
      if (!(error instanceof TypeError) && error.name !== 'AbortError') throw error;
      if (attempt + 1 === attempts) {
        throw new Error('Соединение прервалось. Проверьте интернет и повторите попытку.');
      }
      await new Promise(resolve => setTimeout(resolve, 750));
    }
  }
}

function render() {
  $('totals').replaceChildren();
  for (const [key,label] of [['expected','Ожидается за работу'],['pending','К выплате'],['paid','Переведено']]) {
    const card = element('div', undefined, 'total');
    card.append(element('span',label),element('strong',money(data.totals[key])));
    $('totals').append(card);
  }
  $('list').replaceChildren();
  const rows = data.payouts.filter(row => filter === 'all' || (filter === 'paid' ? row.status === 'paid' : !['paid','expected'].includes(row.status)));
  if (!rows.length) $('list').append(element('p','Выплат в этом разделе пока нет.','empty'));
  for (const row of rows) {
    const button = element('button',undefined,'row');
    const top = element('div',undefined,'row-top');
    top.append(element('strong',row.number),element('strong',money(row.amount)));
    button.append(top,element('p',row.title),element('div',row.stage_name,'muted'),element('span',row.label,'status' + (row.status === 'paid' ? ' paid' : '')));
    button.onclick = () => openDetail(row.id);
    $('list').append(button);
  }
}
async function refresh() {
  $('error').hidden = true;
  $('refresh').disabled = true;
  try { data = await api(''); render(); }
  catch (error) { $('error').textContent = error.message; $('error').hidden = false; }
  finally { $('refresh').disabled = false; }
}
function action(label, callback, primary = false) {
  const button = element('button',label,primary ? 'primary' : '');
  button.onclick = async () => {
    if (busy) return;
    busy = true;
    button.disabled = true;
    if (label === 'Посмотреть чек') button.textContent = 'Загружаем чек…';
    $('detail-body').querySelector('.feedback-error')?.remove();
    try { await callback(); }
    catch (error) { $('detail-body').append(element('p',error.message,'feedback-error')); }
    finally { busy = false; button.disabled = false; button.textContent = label; }
  };
  return button;
}
function openDetail(id) {
  const row = data.payouts.find(item => item.id === id);
  if (!row) return;
  $('detail-title').textContent = row.number;
  const body = $('detail-body');
  body.replaceChildren(element('p',row.title),element('p',row.stage_name,'muted'),element('div',money(row.amount),'amount'),element('p',row.label,'status'));
  for (const line of row.statement?.lines || []) {
    if (line.amount_kopecks) body.append(element('p',line.label + ' · ' + money(line.amount_kopecks),'muted'));
  }
  if (row.paid_at) body.append(element('p','Перевод отмечен ' + date(row.paid_at),'muted'));
  if (row.received_at) body.append(element('p','Получение подтверждено ' + date(row.received_at),'muted'));
  if (row.requisites) {
    body.append(element('h3','Реквизиты'),element('pre',row.requisites),action('Скопировать реквизиты',async () => {
      await navigator.clipboard.writeText(row.requisites);
      body.append(element('p','Реквизиты скопированы.','muted'));
    }));
  }
  const actions = element('div',undefined,'actions');
  if (row.has_receipt) actions.append(action('Посмотреть чек',async () => {
    const blob = await api('/' + id + '/receipt');
    if (receiptUrl) URL.revokeObjectURL(receiptUrl);
    receiptUrl = URL.createObjectURL(blob);
    $('preview-body').replaceChildren();
    $('download').href = receiptUrl;
    $('download').download = 'receipt-' + row.number + (blob.type === 'application/pdf' ? '.pdf' : blob.type.startsWith('image/') ? '.' + blob.type.split('/')[1] : '');
    $('preview').showModal();
    try {
      if (blob.type.startsWith('image/')) {
        const viewer = element('img');
        viewer.alt = 'Чек перевода';
        viewer.src = receiptUrl;
        viewer.onerror = () => $('preview-body').replaceChildren(element('p','Не удалось открыть изображение чека. Попробуйте загрузить его повторно.'));
        $('preview-body').append(viewer);
      } else if (blob.type === 'application/pdf') {
        await window.ManagerPdfViewer.renderPdfCanvas($('preview-body'), blob, {fileName:'Чек перевода'});
      } else {
        $('preview-body').append(element('p','Предпросмотр этого формата недоступен. Можно скачать оригинал.'));
      }
    } catch (error) {
      $('preview-body').replaceChildren(element('p','Не удалось отобразить чек. Закройте окно и попробуйте ещё раз.'));
    }
  }));
  if (!['paid','expected','amount_pending'].includes(row.status)) {
    actions.append(action('Реквизиты в боте',async () => {
      await api('/' + id + '/requisites',{});
      tg?.close();
      body.append(element('p','Сообщение для проверки реквизитов отправлено в бот.'));
    }));
  }
  if (row.status === 'paid' && !row.received_at) {
    actions.append(action('Деньги получил',async () => {
      if (!window.confirm('Подтвердить получение ' + money(row.amount) + ' на ваш счёт?')) return;
      await api('/' + id + '/feedback',{action:'received'});
      await refresh(); openDetail(id);
    },true));
    if (!row.issue_at) {
      const label = element('label','Комментарий, если деньги не пришли');
      const input = element('textarea'); input.maxLength = 2000; input.placeholder = 'Необязательно';
      label.append(input); body.append(label);
      actions.append(action('Деньги не пришли',async () => {
        await api('/' + id + '/feedback',{action:'missing',text:input.value});
        await refresh(); openDetail(id);
      }));
    } else body.append(element('p','Менеджер получил обращение по этой выплате. Когда деньги поступят, подтвердите получение.','muted'));
  }
  if (row.status === 'expected') body.append(element('p','Выплата будет начислена после принятия работы или этапа.','muted'));
  body.append(actions);
  const messageLabel = element('label','Написать менеджеру по заказу');
  const message = element('textarea');
  message.maxLength = 2000;
  message.placeholder = 'Ваш вопрос о выплате';
  messageLabel.append(message);
  body.append(messageLabel,action('Отправить сообщение',async () => {
    await api('/orders/' + row.order_id + '/message',{text:message.value});
    message.value = '';
    body.append(element('p','Сообщение отправлено менеджеру. Ответ придёт в бот.','muted'));
  }));
  if (!$('detail').open) $('detail').showModal();
}
$('close').onclick = () => $('detail').close();
$('close-preview').onclick = () => $('preview').close();
$('preview').addEventListener('close', () => { if (receiptUrl) URL.revokeObjectURL(receiptUrl); receiptUrl = null; $('preview-body').replaceChildren(); });
$('refresh').onclick = refresh;
$('filters').onclick = (event) => {
  const button = event.target.closest('[data-filter]');
  if (!button) return;
  filter = button.dataset.filter;
  for (const item of $('filters').children) item.setAttribute('aria-pressed',String(item === button));
  render();
};
refresh().then(() => { const id = new URLSearchParams(location.search).get('payout'); if (id) openDetail(id); });
