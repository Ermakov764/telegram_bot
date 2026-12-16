/* V2.29 — offline UX reference for V2.28. It deliberately calls the original
   actions / validation; it is NOT a production integration patch. */
const ux29Compact = matchMedia('(max-width:1279px)');
const ux29Phone = matchMedia('(max-width:767px),(max-width:1023px) and (max-height:520px)');
const ux29Root = document.documentElement;
const ux29Icon = (name) => ({search:'⌕',menu:'⋯',folder:'▤',back:'←',close:'×',bolt:'ϟ',check:'✓',warning:'!',plus:'＋',download:'↓'}[name]||'');
let ux29StableHeight=0, ux29LastWidth=0;
function ux29Viewport(){
  const vv=window.visualViewport, w=window.innerWidth, h=vv?.height||window.innerHeight;
  if(Math.abs(w-ux29LastWidth)>40){ux29StableHeight=0;ux29LastWidth=w;}
  const editable=document.activeElement?.matches?.('input:not([type=checkbox]):not([type=radio]):not([type=file]),textarea,[contenteditable=true]');
  if(!editable)ux29StableHeight=Math.max(window.innerHeight,h);
  else ux29StableHeight=Math.max(ux29StableHeight,window.innerHeight);
  const keyboard=!!editable&&ux29StableHeight-h>110;
  ux29Root.style.setProperty('--ux29-h',Math.round(h)+'px');
  ux29Root.style.setProperty('--ux29-offset',Math.max(0,Math.round(vv?.offsetTop||0))+'px');
  document.body.classList.toggle('ux29-keyboard',keyboard);
}
window.addEventListener('resize',ux29Viewport,{passive:true});
window.visualViewport?.addEventListener('resize',ux29Viewport,{passive:true});
window.visualViewport?.addEventListener('scroll',ux29Viewport,{passive:true});
document.addEventListener('focusin',ux29Viewport);
document.addEventListener('focusout',()=>requestAnimationFrame(ux29Viewport));
ux29Viewport();
const ux29Stages={},ux29Offsets={},ux29Scroll={};
const ux29ListKey=()=>[page,filter,ux29Stages[page]||'all',search].join('|');
const ux29OldBoard=renderBoard;
function ux29Cards(){return visible().filter(scopeRow);}
function ux29MobileBoard(){
  const a=ux29Cards(), codes=[...new Set(boardStages().flatMap(s=>s.statuses))];
  let chosen=ux29Stages[page]||'all';if(chosen!=='all'&&!codes.includes(chosen))chosen='all';ux29Stages[page]=chosen;
  const key=ux29ListKey(),list=a.filter(r=>chosen==='all'||r.status===chosen),limit=12;
  const offset=Math.min(ux29Offsets[key]||0,Math.max(0,Math.floor((list.length-1)/limit)*limit));ux29Offsets[key]=offset;
  const extras=chosen==='all'||chosen==='assign'?futureSearchCards(a):'';
  const options=[['all','Все статусы'],...codes.map(c=>[c,info[c][0]])];
  $('list').innerHTML=`<div class="ux29-list-head"><label><span class="ux29-field-label">Этап воронки</span><select id="ux29Status" aria-label="Этап воронки">${options.map(([c,n])=>`<option value="${esc(c)}" ${chosen===c?'selected':''}>${esc(n)} · ${c==='all'?a.length:a.filter(r=>r.status===c).length}</option>`).join('')}</select></label><label><span class="ux29-field-label">Сортировка</span><select id="boardSort" aria-label="Сортировка карточек"><option value="priority" ${boardSort==='priority'?'selected':''}>По приоритету</option><option value="deadline" ${boardSort==='deadline'?'selected':''}>По сроку</option><option value="unread" ${boardSort==='unread'?'selected':''}>Непрочитанные</option><option value="amount" ${boardSort==='amount'?'selected':''}>По сумме</option></select></label></div><div class="ux29-list-sub"><span>${chosen==='all'?'Все статусы':esc(info[chosen][0])} · ${list.length}</span><button type="button" class="secondary" data-next-unread>Непрочитанные</button></div><div class="ux29-list">${list.slice(offset,offset+limit).map(r=>boardCard(r).replace(/ draggable="true"/g,'')).join('')}${extras?`<section class="ux29-panel"><h3>Отдельный поиск будущих этапов</h3>${extras}</section>`:''}${!list.length&&!extras?'<div class="lane-empty">Нет записей. Выберите другой статус или измените поиск.</div>':''}</div>${list.length>limit?`<div class="list-pager"><button class="secondary" type="button" data-ux29-page="${Math.max(0,offset-limit)}" ${offset===0?'disabled':''} aria-label="Предыдущая страница">‹</button><small>${offset+1}–${Math.min(offset+limit,list.length)} из ${list.length}</small><button class="secondary" type="button" data-ux29-page="${offset+limit}" ${offset+limit>=list.length?'disabled':''} aria-label="Следующая страница">›</button></div>`:''}`;
  $('ux29Status').onchange=e=>{ux29Stages[page]=e.target.value;ux29Offsets[ux29ListKey()]=0;ux29MobileBoard();refreshNextUnread()};
  refreshNextUnread();
}
renderBoard=function(){if(ux29Compact.matches)ux29MobileBoard();else ux29OldBoard()};
function ux29Filters(){
  if(!ux29Compact.matches)return;const host=$('filters');if(!host)return;
  const btns=[...host.querySelectorAll('button[data-filter]')];if(!btns.length)return;
  host.querySelector('.ux29-filter-select')?.remove();const sel=document.createElement('select');sel.className='ux29-filter-select';sel.setAttribute('aria-label','Фильтр записей');
  btns.forEach(b=>{const o=new Option(b.textContent.trim(),b.dataset.filter,b.dataset.filter===filter,b.dataset.filter===filter);sel.add(o)});
  sel.onchange=()=>btns.find(b=>b.dataset.filter===sel.value)?.click();host.append(sel);
}
const ux29OldRender=render;
render=function(){if(ux29Compact.matches&&['apps','orders'].includes(page))views[page]='board';ux29OldRender();ux29Filters();};
const ux29OldNav=navigate;
navigate=function(p,f='all'){if(ux29Compact.matches&&!mobileDetail)ux29Scroll[ux29ListKey()]=window.scrollY;ux29OldNav(p,f);if(ux29Compact.matches)requestAnimationFrame(()=>window.scrollTo(0,ux29Scroll[ux29ListKey()]||0));};
let ux29ChatOrigin=null;
const ux29OldOpenChat=openChat;
openChat=function(role){if(tab!=='chat')ux29ChatOrigin={page,filter,id:selected,detail:mobileDetail};return ux29OldOpenChat(role)};
const ux29OldTarget=openTarget;
openTarget=function(r,role){ux29ChatOrigin={page:inApps(r)?'apps':'orders',filter:inApps(r)?'all':'active',id:r.id,detail:false};return ux29OldTarget(r,role)};
function ux29BackChat(){const r=get();if(!r)return;const dest=ux29ChatOrigin;const toDetail=!!(dest?.detail&&dest.id===r.id);tab='overview';mobileDetail=toDetail;render();if(!toDetail)requestAnimationFrame(()=>window.scrollTo(0,ux29Scroll[ux29ListKey()]||0));}
/* Keep the underlying list scroll position when details are full-screen. */
document.addEventListener('click',e=>{const b=e.target.closest('button');if(!b)return;
  if(ux29Compact.matches&&b.matches('[data-row],[data-next-row],[data-quick-row]')&&!mobileDetail)ux29Scroll[ux29ListKey()]=window.scrollY;
  if(ux29Compact.matches&&b.id==='back'){const y=ux29Scroll[ux29ListKey()]||0;requestAnimationFrame(()=>window.scrollTo(0,y));}
  if(ux29Compact.matches&&b.id==='chatBack'){e.preventDefault();e.stopImmediatePropagation();ux29BackChat();}
  if(b.dataset.ux29Page!==undefined){e.preventDefault();ux29Offsets[ux29ListKey()]=+b.dataset.ux29Page;ux29MobileBoard();$('ux29Status')?.scrollIntoView({block:'start'});}
},true);
ux29Compact.addEventListener('change',()=>{if(!document.querySelector('dialog[open]')&&tab!=='chat'&&!mobileDetail)render()});
/* Reusable, real modal sheets. One level of nested selection/editor is permitted. */
function ux29Dialog(id){const d=document.createElement('dialog');d.id=id;d.className='ux29-sheet';d.setAttribute('aria-modal','true');document.body.append(d);return d}
const ux29Sheet=ux29Dialog('ux29Sheet');const ux29Edit=ux29Dialog('ux29Edit');
function ux29Header(title,sub=''){return `<div class="ux29-sheet-head"><div><h2>${esc(title)}</h2>${sub?`<small class="ux29-note">${esc(sub)}</small>`:''}</div><button type="button" class="secondary ux29-icon" data-ux29-close aria-label="Закрыть">×</button></div>`}
function ux29Show(d,title,sub,content,foot='',screen=false){d.classList.toggle('ux29-screen',screen);d.innerHTML=ux29Header(title,sub)+`<div class="ux29-sheet-body">${content}</div>`+(foot?`<div class="ux29-sheet-foot">${foot}</div>`:'');d.setAttribute('aria-label',title);d.querySelector('[data-ux29-close]').onclick=()=>d.close();if(!d.open)d.showModal();return d;}
const ux29Macros={customer:[],executor:[]};let ux29MacroSequence=0;
function ux29MacroText(r,role,text){const st=currentStage(r);const values={order:r.id,recipient:roleName(r,role),amount:rub(role==='executor'?(st?.fee??r.payout):(st?.price??r.amount)),deadline:role==='executor'?fmtDue(st?.execDue||r.executorDeadline||r.customerDeadline||demoDue(r)):fmtDue(st?.clientDue||r.customerDeadline||demoDue(r))};if(role==='customer')values.customer=r.person;return text.replace(/\{(order|recipient|amount|deadline|customer)\}/g,(_,k)=>values[k]??'');}
function ux29MacroMenu(r,role){if(!isMine(r)||!roleName(r,role))return;const builtin=macrosFor(r,role).map(([name,text],i)=>({id:'b'+i,name,text,builtin:true}));
  const draw=q=>{const list=$('ux29MacroList');if(!list)return;const all=[...builtin,...ux29Macros[role]].filter(x=>(x.name+' '+x.text).toLocaleLowerCase('ru').includes(q.toLocaleLowerCase('ru')));list.innerHTML=all.map(m=>`<div class="ux29-macro-row"><button type="button" class="ux29-menu-button" data-ux29-macro="${esc(m.id)}"><span>${esc(m.name)}<small>${esc(m.builtin?m.text:ux29MacroText(r,role,m.text))}</small></span><span style="flex:none">＋</span></button>${!m.builtin?`<button type="button" class="secondary ux29-icon" data-ux29-macro-edit="${esc(m.id)}" aria-label="Редактировать ${esc(m.name)}">✎</button>`:''}</div>`).join('')||'<p class="empty">Макросы не найдены.</p>';};
  ux29Show(ux29Sheet,'Макросы',r.id+' · '+roleTitle(role),'<input type="search" id="ux29MacroSearch" aria-label="Найти макрос" placeholder="Поиск по названию или тексту"><div id="ux29MacroList" class="ux29-panel"></div>','<button type="button" class="primary" id="ux29MacroNew">＋ Создать макрос</button>');
  draw('');$('ux29MacroSearch').oninput=e=>draw(e.target.value);$('ux29MacroNew').onclick=()=>ux29MacroEditor(r,role,null,()=>draw($('ux29MacroSearch')?.value||''));
  ux29Sheet.onclick=e=>{const b=e.target.closest('button');if(!b)return;if(b.dataset.ux29Macro!==undefined){if(!isMine(r)||get()!==r||chatRole!==role){ux29Sheet.close();return}const m=[...builtin,...ux29Macros[role]].find(x=>x.id===b.dataset.ux29Macro);if(m){ux29Sheet.close();insertMacro(r,role,m.builtin?m.text:ux29MacroText(r,role,m.text));}}else if(b.dataset.ux29MacroEdit!==undefined){ux29MacroEditor(r,role,ux29Macros[role].find(x=>x.id===b.dataset.ux29MacroEdit),()=>draw($('ux29MacroSearch')?.value||''));}};
}
function ux29MacroEditor(r,role,m,refresh){const vars=['order','recipient','amount','deadline',...(role==='customer'?['customer']:[])];
  ux29Show(ux29Edit,m?'Редактировать макрос':'Новый макрос',roleTitle(role)+' · Личный шаблон',`<label for="ux29MName">Название *</label><input id="ux29MName" maxlength="80" value="${esc(m?.name||'')}" placeholder="Например, уточнить сроки"><label for="ux29MText">Сообщение *</label><textarea id="ux29MText" rows="6" maxlength="4000" placeholder="Текст шаблона">${esc(m?.text||'')}</textarea><div class="ux29-var-row">${vars.map(v=>`<button type="button" class="secondary" data-ux29-var="${v}">{${v}}</button>`).join('')}</div><small class="ux29-note">Переменные подставляются при вставке. Макрос не отправляется автоматически. Локальный сеанс.</small><div class="ux29-status" id="ux29MPreview">Предпросмотр</div><div class="ux29-form-error" id="ux29MError" role="alert"></div>${m?'<button type="button" class="danger" id="ux29MDelete">Удалить макрос</button>':''}`,'<button type="button" class="primary" id="ux29MSave">Сохранить</button>',true);
  const name=$('ux29MName'),text=$('ux29MText');let dirty=false;
  const redraw=()=>{dirty=true;$('ux29MPreview').textContent=ux29MacroText(r,role,text.value)||'Предпросмотр';const unknown=[...text.value.matchAll(/\{([^{}]+)\}/g)].some(x=>!vars.includes(x[1]));$('ux29MError').textContent=unknown?'Неизвестная или недоступная переменная.':'';$('ux29MSave').disabled=!name.value.trim()||!text.value.trim()||unknown;};
  name.oninput=text.oninput=redraw;redraw();dirty=false;
  ux29Edit.querySelectorAll('[data-ux29-var]').forEach(b=>b.onclick=()=>{const p=text.selectionStart??text.value.length;const end=text.selectionEnd??p;text.setRangeText('{'+b.dataset.ux29Var+'}',p,end,'end');redraw();text.focus()});
  const close=()=>{if(!dirty||window.confirm('Закрыть без сохранения макроса?'))ux29Edit.close()};ux29Edit.querySelector('[data-ux29-close]').onclick=close;ux29Edit.oncancel=e=>{e.preventDefault();close()};
  $('ux29MSave').onclick=()=>{if($('ux29MSave').disabled)return;const obj={id:m?.id||'u'+(++ux29MacroSequence),name:name.value.trim(),text:text.value.trim()};ux29Macros[role]=[...ux29Macros[role].filter(x=>x.id!==obj.id),obj];dirty=false;ux29Edit.close();refresh();toast('Макрос сохранён в сеансе')};
  if($('ux29MDelete'))$('ux29MDelete').onclick=()=>{if(!window.confirm('Удалить этот макрос?'))return;ux29Macros[role]=ux29Macros[role].filter(x=>x!==m);dirty=false;ux29Edit.close();refresh();toast('Макрос удалён')};
}
function ux29ChatMenu(r,role){if(!isMine(r))return;ux29Show(ux29Sheet,'Действия в переписке',r.id+' · '+roleTitle(role),`<button class="ux29-menu-button" data-ux29-chat-action="search"><span>Поиск в переписке</span>⌕</button><button class="ux29-menu-button" data-ux29-chat-action="unread"><span>Отметить непрочитанным</span>↶</button><button class="ux29-menu-button" data-ux29-chat-action="gallery"><span>Все вложения заявки</span>▤</button><button class="ux29-menu-button" data-ux29-chat-action="materials"><span>Материалы заявки</span>▤</button><button class="ux29-menu-button" data-ux29-chat-action="card"><span>Карточка заказа</span>›</button>`);ux29Sheet.onclick=e=>{const a=e.target.closest('[data-ux29-chat-action]')?.dataset.ux29ChatAction;if(!a)return;ux29Sheet.close();if(!isMine(r)||get()!==r)return;if(a==='search')showChatSearch(r);else if(a==='unread')markUnreadAndBack();else if(a==='gallery')showGallery(r);else if(a==='materials')openMaterials(r);else if(a==='card'){$('chatCard')?.click()}};}
/* Move the original controls, not clones, so existing business handlers stay intact. */
const ux29ToolsDialog=ux29Dialog('ux29ToolsDialog');let ux29ToolNode=null,ux29ToolAnchor=null;
function ux29RestoreTools(){if(ux29ToolNode&&ux29ToolAnchor?.isConnected){ux29ToolAnchor.before(ux29ToolNode);ux29ToolAnchor.remove()}ux29ToolNode=null;ux29ToolAnchor=null;}
ux29ToolsDialog.addEventListener('close',ux29RestoreTools);
function ux29Tools(r){if(!isMine(r))return;const node=$('chatTools');if(!node)return;ux29Show(ux29ToolsDialog,'Управление заказом',r.id,'', '',true);ux29ToolAnchor=document.createComment('ux29 tools anchor');node.before(ux29ToolAnchor);ux29ToolNode=node;ux29ToolsDialog.querySelector('.ux29-sheet-body').append(node);}
function ux29AllowedAttachments(r,role){
  if(!isMine(r)||!roleName(r,role))return[];
  const st=currentStage(r),ids=new Set();
  if(role==='executor')for(const f of stagePackage223(r,r.stageIndex||0).files)ids.add(f.id);
  else {for(const f of syncMat(r).items)if(f.status==='accepted'&&(!st||f.stage==='all'||f.stage===String(r.stageIndex||0)))ids.add(f.id);for(const t of r.paymentStages||[r])for(const v of t.resultVersions224||[])if(v.issued&&v.delivery)for(const id of v.delivery.ids||[])ids.add(id);}
  return [...ids].filter(id=>fileRegistry.has(id));
}
function ux29AttachMenu(r,role){if(!isMine(r))return;ux29Show(ux29Sheet,'Добавить вложения',r.id+' · '+roleTitle(role),`<button class="ux29-menu-button" id="ux29Device"><span>С устройства<small>Выбрать несколько файлов</small></span>↑</button><button class="ux29-menu-button" id="ux29Existing"><span>Из хранилища заявки<small>Только разрешённые документы для этого собеседника</small></span>▤</button>`);ux29Sheet.onclick=null;$('ux29Device').onclick=()=>{ux29Sheet.close();$('chatFile')?.click()};$('ux29Existing').onclick=()=>ux29AttachExisting(r,role)}
function ux29AttachExisting(r,role){let chosen=new Set();const ids=ux29AllowedAttachments(r,role);const draw=()=>{const q=$('ux29AttachSearch').value.toLocaleLowerCase('ru');$('ux29AttachList').innerHTML=ids.filter(id=>fileRegistry.get(id).name.toLocaleLowerCase('ru').includes(q)).map(id=>{const f=fileRegistry.get(id);return `<div class="ux29-attachment-choice"><label><input type="checkbox" aria-label="Выбрать ${esc(f.name)}" data-ux29-attach-id="${esc(id)}" ${chosen.has(id)?'checked':''}></label><div><b>${esc(f.name)}</b><small>${fileSize(f.size)}</small></div><button class="secondary ux29-icon" type="button" data-preview-file="${esc(id)}" aria-label="Посмотреть ${esc(f.name)}">◉</button></div>`}).join('')||'<p class="empty">Нет доступных файлов. Сформируйте разрешённый комплект или выберите файлы с устройства.</p>';$('ux29AttachApply').textContent='Добавить · '+chosen.size;$('ux29AttachApply').disabled=!chosen.size};
  ux29Show(ux29Sheet,'Файлы из хранилища',r.id+' · '+roleTitle(role),'<input id="ux29AttachSearch" type="search" aria-label="Поиск файлов" placeholder="По названию"><div id="ux29AttachList"></div><small class="ux29-note">Файлы добавятся в черновик. Отправка — отдельным действием.</small>','<button id="ux29AttachApply" class="primary" type="button" disabled>Добавить · 0</button>',true);draw();$('ux29AttachSearch').oninput=draw;ux29Sheet.onchange=e=>{if(e.target.dataset.ux29AttachId){const id=e.target.dataset.ux29AttachId;if(e.target.checked)chosen.add(id);else chosen.delete(id);$('ux29AttachApply').textContent='Добавить · '+chosen.size;$('ux29AttachApply').disabled=!chosen.size}};ux29Sheet.onclick=null;
  $('ux29AttachApply').onclick=()=>{if(!isMine(r)||get()!==r||chatRole!==role)return;const allowed=new Set(ux29AllowedAttachments(r,role)),key=chatKey(r,role);attachments[key]=[...new Set([...(attachments[key]||[]),...[...chosen].filter(id=>allowed.has(id))])];ux29Sheet.close();renderChat(r);toast('Файлы добавлены в черновик')};
}
const ux29OldChat=renderChat;
renderChat=function(r){if(ux29ToolNode)ux29RestoreTools();if(ux29ToolsDialog.open)ux29ToolsDialog.close();if(ux29Sheet.open)ux29Sheet.close();ux29OldChat(r);if(!isMine(r)||tab!=='chat')return;
  const people=document.querySelector('.chat-switch'),compose=document.querySelector('.chat-compose'),thread=$('thread');if(!people)return;
  const actionRow=document.createElement('div');actionRow.className='ux29-chat-action-row ux29-only';actionRow.innerHTML='<button class="secondary ux29-next-unread" data-next-unread type="button">Непрочитанные</button><button class="secondary" type="button" id="ux29Manage">Управление</button><button class="secondary" type="button" id="ux29ChatMore" aria-label="Другие действия">⋯</button>';people.append(actionRow);
  $('ux29Manage').onclick=()=>ux29Tools(r);$('ux29ChatMore').onclick=()=>ux29ChatMenu(r,chatRole);
  if(compose&&$('chatForm')){const a=document.createElement('div');a.className='ux29-compose-actions ux29-only';a.innerHTML='<button class="secondary" type="button" id="ux29Macros">ϟ Макросы</button><button class="secondary" type="button" id="ux29Files">▤ Файлы</button>';compose.prepend(a);$('ux29Macros').onclick=()=>ux29MacroMenu(r,chatRole);$('ux29Files').onclick=()=>ux29AttachMenu(r,chatRole);const oldAttach=$('attach').onclick;$('attach').onclick=()=>ux29Phone.matches?ux29AttachMenu(r,chatRole):oldAttach();const message=$('message');const resize=()=>{if(!ux29Phone.matches)return;message.style.height='auto';message.style.height=Math.min(message.scrollHeight,120)+'px'};message.addEventListener('input',resize);resize();}
  // Avoid a hidden tools sidebar on a compact phone taking thread space.
  if(thread&&ux29Phone.matches){requestAnimationFrame(()=>{if($('thread')===thread&&thread.scrollHeight-thread.scrollTop-thread.clientHeight<110)thread.scrollTop=thread.scrollHeight})}
  refreshNextUnread();
};
/* Sequential order form: reuse and move the actual original DOM nodes, never duplicate inputs. */
let ux29WizardStep='data',ux29Wizard=null;
const ux29StepNames={data:'Основное',requirements:'Техническое задание',materials:'Материалы',dates:'Сроки',money:'Финансы и оплата',stages:'Этапы',review:'Проверка заказа'};
function ux29StepKeys(){return ['data','requirements','materials','dates','money',...($('paymentMode')?.value==='stages'?['stages']:[]),'review'];}
function ux29Valid(key){const v=id=>{const e=$(id);return !!e&&!!e.value.trim()&&e.validity.valid&&!e.disabled};switch(key){case'data':return v('orderTitle');case'requirements':return v('orderDesc');case'materials':return true;case'dates':return v('customerDeadline')&&$('executorDeadline').validity.valid;case'money':return v('price')&&v('fee')&&v('req');case'stages':return validateStagePlan();default:return true;}}
function ux29QuoteSummary(k){switch(k){case'data':return $('orderTitle').value;case'requirements':return $('orderDesc').value.slice(0,180);case'materials':return matSelected(quoteRow).length+' одобренных файлов выбрано';case'dates':return 'Заказчик: '+($('customerDeadline').value?fmtDue($('customerDeadline').value):'—')+'; исполнитель: '+($('executorDeadline').value?fmtDue($('executorDeadline').value):'как у заказчика');case'money':return 'Заказчик '+rub(Number($('price').value))+' · исполнитель '+rub(Number($('fee').value));case'stages':return readStagePlan().length+' этапов · '+($('stageError').textContent||'Суммы и сроки согласованы');default:return'';}}
function ux29WizardDraw(scroll=true){if(!ux29Wizard||!$('modal').open||action!=='quote')return;const keys=ux29StepKeys();if(!keys.includes(ux29WizardStep))ux29WizardStep='money';const n=keys.indexOf(ux29WizardStep),final=ux29WizardStep==='review';
  for(const [k,els] of Object.entries(ux29Wizard.groups))for(const e of els)e.classList.toggle('ux29-hidden',k!==ux29WizardStep);
  ux29Wizard.nav.querySelector('select').innerHTML=keys.map((k,i)=>`<option value="${k}" ${k===ux29WizardStep?'selected':''}>${i+1}. ${ux29StepNames[k]}</option>`).join('');
  ux29Wizard.nav.querySelector('.ux29-steps').innerHTML=keys.map((k,i)=>`<i class="${i===n?'current':ux29Valid(k)?'done':''}"></i>`).join('');
  ux29Wizard.nav.querySelector('[data-wiz-count]').textContent='Шаг '+(n+1)+' из '+keys.length;
  ux29Wizard.prev.disabled=n===0;ux29Wizard.next.hidden=final;$('confirm').classList.toggle('ux29-hidden',!final);$('confirm').disabled=!validateQuote();
  ux29Wizard.next.disabled=false;ux29Wizard.next.textContent='Продолжить →';
  ux29Wizard.prev.classList.toggle('ux29-hidden',final);if(final)ux29Wizard.summary.innerHTML='<h3>Перед отправкой заказчику</h3><p class="ux29-step-intro">Проверьте условия и состав файлов. Нажмите на раздел, чтобы изменить его.</p>'+keys.filter(k=>k!=='review').map(k=>`<button type="button" class="ux29-review-row" data-ux29-goto="${k}"><span class="ux29-review-check ${ux29Valid(k)?'':'missing'}">${ux29Valid(k)?'✓':'!'}</span><span>${esc(ux29StepNames[k])}<small>${esc(ux29QuoteSummary(k))}</small></span><span style="flex:none">›</span></button>`).join('')+'<p class="ux29-step-intro">К оплате сейчас: '+esc(rub(Number(quotePaymentAmount())))+' · макросы реквизитов и комментарий видит заказчик, маржу — только менеджер.</p>';
  if(scroll)$('fields').scrollTop=0;}
function ux29WizardGoto(k){if(!ux29StepKeys().includes(k))return;ux29WizardStep=k;ux29WizardDraw();}
function ux29SetupWizard(){if(!$('modal').classList.contains('quote-modal')||!$('orderTitle'))return;
  $('modal').classList.add('ux29-wizard');const grid=$('fields').querySelector('.quote-grid');if(!grid)return;
  const blocks=Object.fromEntries([...grid.querySelectorAll('[data-quote-block]')].map(d=>[d.dataset.quoteBlock,d]));
  if(!blocks.data)return;Object.values(blocks).forEach(d=>d.open=true);
  const data=blocks.data.querySelector('.quote-body'),children=[...data.children];
  const idx=children.indexOf(data.querySelector('label[for="orderDesc"]'));const end=children.indexOf($('orderDesc'));
  const parts={data:document.createElement('div'),requirements:document.createElement('div'),materials:document.createElement('div')};
  children.forEach((c,i)=>(i<idx?parts.data:i<=end?parts.requirements:parts.materials).append(c));
  for(const [k,p] of Object.entries(parts)){p.dataset.ux29Part=k;data.append(p)}
  parts.requirements.querySelector('#orderDesc').rows=9;
  parts.requirements.insertAdjacentHTML('beforeend','<small class="ux29-note">Опишите результат, объём, формат и критерии приёмки. Не вставляйте внутренние заметки.</small>');
  // Separate requirements and file selection from the same existing form block.
  const groups={data:[parts.data],requirements:[parts.requirements],materials:[parts.materials],dates:[blocks.dates.closest('.quote-group')],money:[blocks.money.closest('.quote-group'),blocks.pay.closest('.quote-group')],stages:[blocks.stages],review:[blocks.comment.closest('.quote-group')]};
  const summary=document.createElement('div');summary.className='ux29-review-summary';groups.review[0].before(summary);groups.review.unshift(summary);
  const nav=document.createElement('div');nav.className='ux29-wizard-nav';nav.innerHTML='<div class="ux29-row"><small data-wiz-count>Шаг 1</small><span class="ux29-spacer"></span><small>Черновик · текущий сеанс</small></div><div class="ux29-steps" aria-hidden="true"></div><select aria-label="Раздел формы"></select>';$('modalTitle').after(nav);
  const prev=document.createElement('button');prev.className='secondary';prev.type='button';prev.id='ux29Prev';prev.textContent='← Назад';const next=document.createElement('button');next.className='primary';next.type='button';next.id='ux29Next';next.textContent='Продолжить →';$('confirm').before(prev,next);
  ux29Wizard={groups,nav,prev,next,summary};ux29WizardStep='data';nav.querySelector('select').onchange=e=>ux29WizardGoto(e.target.value);prev.onclick=()=>{const k=ux29StepKeys();ux29WizardGoto(k[Math.max(0,k.indexOf(ux29WizardStep)-1)])};
  next.onclick=()=>{if(!ux29Valid(ux29WizardStep)){const invalid=groups[ux29WizardStep]?.flatMap(e=>[...e.querySelectorAll('input,textarea,select')]).find(e=>!e.disabled&&e.willValidate&&!e.validity.valid);if(invalid){invalid.reportValidity();invalid.focus()}else toast('Заполните обязательные поля текущего шага');return}const k=ux29StepKeys();ux29WizardGoto(k[Math.min(k.length-1,k.indexOf(ux29WizardStep)+1)])};
  summary.onclick=e=>{const k=e.target.closest('[data-ux29-goto]')?.dataset.ux29Goto;if(k)ux29WizardGoto(k)};
  $('modal').addEventListener('close',()=>{nav.remove();prev.remove();next.remove();$('confirm').classList.remove('ux29-hidden');$('modal').classList.remove('ux29-wizard');ux29Wizard=null},{once:true});
  $('fields').querySelectorAll('input[type=number]').forEach(i=>i.inputMode='decimal');ux29WizardDraw();
}
const ux29OldShow=showModal;
showModal=function(edit=false){const ret=ux29OldShow(edit);if($('modal').open&&action==='quote'&&ux29Compact.matches)ux29SetupWizard();return ret;};
$('form').addEventListener('submit',e=>{if(ux29Wizard&&action==='quote'&&ux29WizardStep!=='review'){e.preventDefault();e.stopImmediatePropagation();ux29Wizard.next.click()}},true);
$('form').addEventListener('invalid',e=>{if(!ux29Wizard)return;const k=Object.keys(ux29Wizard.groups).find(k=>ux29Wizard.groups[k].some(x=>x.contains(e.target)));if(k&&k!==ux29WizardStep)ux29WizardGoto(k)},true);
$('form').addEventListener('change',e=>{if(ux29Wizard&&e.target.id==='paymentMode')ux29WizardDraw(false)});
/* Sheet and file polish. */
const ux29OldMat=matRender;
matRender=function(){const host=materialDialog.querySelector('.mat-scroll'),pos=host?.scrollTop||0;ux29OldMat();for(const el of materialDialog.querySelectorAll('.mat-file > .mat-actions')){const extra=[...el.querySelectorAll('button[data-mat-status],button[data-mat-reject],button[data-mat-trash],button[data-mat-restore]')];if(!extra.length)continue;const d=document.createElement('details');d.className='ux29-file-more';d.innerHTML='<summary>Решение и действия</summary><div class="mat-actions"></div>';el.append(d);extra.forEach(b=>d.lastElementChild.append(b));}if(materialDialog.querySelector('.mat-scroll'))materialDialog.querySelector('.mat-scroll').scrollTop=pos;};
const ux29OldResults=drawResults224;
drawResults224=function(){const pos=resultDialog.querySelector('.mat-scroll')?.scrollTop||0;ux29OldResults();if(resultDialog.querySelector('.mat-scroll'))resultDialog.querySelector('.mat-scroll').scrollTop=pos;};
/* Turn synthetic SVG receipts into safe raster sample receipts for the offline viewer. */
for(const f of fileRegistry.values()){if(f.type==='image/svg+xml'&&/_демо\.svg$/i.test(f.name)){const c=document.createElement('canvas');c.width=640;c.height=380;const ctx=c.getContext('2d');ctx.fillStyle='#f2f5fa';ctx.fillRect(0,0,640,380);ctx.fillStyle='#fff';ctx.fillRect(24,24,592,332);ctx.fillStyle='#17243a';ctx.font='bold 23px sans-serif';ctx.fillText('ОБРАЗЕЦ · НЕ БАНКОВСКИЙ ЧЕК',44,70);ctx.font='18px sans-serif';ctx.fillText('Только для UX-проверки документа',44,111);ctx.font='bold 29px sans-serif';ctx.fillText('Перевод '+(f.name.includes('_1_')?'1':'2'),44,174);ctx.font='16px sans-serif';ctx.fillText('Условный документ. Реальные деньги не переводились.',44,226);ctx.fillStyle='#9aa8be';ctx.fillRect(44,262,552,2);ctx.font='14px sans-serif';ctx.fillText('Биржа · локальный прототип',44,304);const b64=c.toDataURL('image/png').split(',')[1],bytes=Uint8Array.from(atob(b64),ch=>ch.charCodeAt(0)),blob=new Blob([bytes],{type:'image/png'});URL.revokeObjectURL(f.url);f.name=f.name.replace(/\.svg$/i,'.png');f.type='image/png';f.blob=blob;f.size=blob.size;f.url=URL.createObjectURL(blob);}}
let ux29PreviewScope=null,ux29PreviewIds=[],ux29PreviewId=null,ux29Zoom=100,ux29Rotate=0,ux29PreviewObserver=null;
document.addEventListener('click',e=>{const b=e.target.closest('[data-preview-file]');if(!b)return;const host=b.closest('dialog')||b.closest('#detail')||document;const group=b.closest('.file-stack,.mat-list')||host;ux29PreviewScope=host;ux29PreviewIds=[...new Set([...group.querySelectorAll('[data-preview-file]')].map(x=>x.dataset.previewFile).filter(id=>fileRegistry.has(id)))];if(!ux29PreviewIds.includes(b.dataset.previewFile))ux29PreviewIds=[b.dataset.previewFile]},true);
const ux29OriginalPreview=previewFile;
function ux29ViewScale(){const body=$('filePreviewBody'),img=body.querySelector('img'),pre=body.querySelector('pre');if(img){img.style.maxWidth='none';img.style.width=ux29Zoom+'%';img.style.transform='rotate('+ux29Rotate+'deg)';img.style.margin=ux29Rotate%180?'24px auto':'auto'}if(pre)pre.style.fontSize=Math.round(14*ux29Zoom/100)+'px';const z=$('ux29ZoomLabel');if(z)z.textContent=ux29Zoom+'%';if($('ux29Rotate'))$('ux29Rotate').hidden=!img;if($('ux29ZoomOut'))$('ux29ZoomOut').disabled=!(img||pre)||ux29Zoom<=100;if($('ux29ZoomIn'))$('ux29ZoomIn').disabled=!(img||pre)||ux29Zoom>=250;}
function ux29Decision(){const host=$('ux29ViewDecision');host.replaceChildren();if(!ux29PreviewScope?.isConnected||!isMine(get()))return;const b=[...ux29PreviewScope.querySelectorAll('[data-preview-file]')].find(x=>x.dataset.previewFile===ux29PreviewId);const row=b?.closest('.mat-file');if(!row)return;
  const approve=row.querySelector('button[data-mat-status="accepted"]'),reject=row.querySelector('button[data-mat-reject]'),select=row.querySelector('[data-res-state]');
  if(approve&&!approve.disabled){const a=document.createElement('button');a.type='button';a.className='primary';a.textContent='✓ Одобрить';a.onclick=()=>{const id=ux29PreviewId;approve.click();toast('Материал одобрен');ux29Decision();};host.append(a);}
  if(reject&&!reject.disabled){const a=document.createElement('button');a.type='button';a.className='secondary danger';a.textContent='Не одобрить';a.onclick=()=>{$('filePreview').close();reject.click()};host.append(a);}
  if(select){const a=document.createElement('button');a.type='button';a.className='primary';a.textContent='✓ Одобрить файл';a.onclick=()=>{select.value='approved';select.dispatchEvent(new Event('change',{bubbles:true}));toast('Решение по файлу сохранено');};const fix=document.createElement('button');fix.type='button';fix.className='secondary';fix.textContent='На доработку';fix.onclick=()=>{const input=row.querySelector('[data-res-note]');$('filePreview').close();select.value='fix';select.dispatchEvent(new Event('change',{bubbles:true}));input?.focus();};host.append(fix,a);}
}
previewFile=function(id){if(!fileRegistry.has(id))return;const d=$('filePreview'),same=d.open;if(!same&&(!ux29PreviewIds.includes(id)||!ux29PreviewScope?.isConnected)){ux29PreviewIds=[id];ux29PreviewScope=null}ux29PreviewId=id;ux29Zoom=100;ux29Rotate=0;ux29PreviewObserver?.disconnect();
  for(const el of d.querySelectorAll('.ux29-view-meta,.ux29-view-controls,.ux29-view-decision'))el.remove();
  ux29OriginalPreview(id);const head=d.querySelector('.file-preview-head'),body=$('filePreviewBody');const index=ux29PreviewIds.indexOf(id);
  head.insertAdjacentHTML('afterend',`<div class="ux29-view-meta"><span>Документ ${Math.max(0,index)+1} из ${Math.max(1,ux29PreviewIds.length)}</span><span>Оригинал не изменяется</span></div>`);
  body.insertAdjacentHTML('afterend','<div class="ux29-view-controls"><button class="secondary" type="button" id="ux29PrevFile" aria-label="Предыдущий файл">‹</button><button class="secondary" type="button" id="ux29ZoomOut" aria-label="Уменьшить">−</button><span id="ux29ZoomLabel">100%</span><button class="secondary" type="button" id="ux29ZoomIn" aria-label="Увеличить">＋</button><button class="secondary" type="button" id="ux29Rotate" aria-label="Повернуть" hidden>↻</button><button class="secondary" type="button" id="ux29Fit" aria-label="По ширине">По ширине</button><button class="secondary" type="button" id="ux29NextFile" aria-label="Следующий файл">›</button></div><div class="ux29-view-decision" id="ux29ViewDecision"></div>');
  $('ux29PrevFile').disabled=index<=0;$('ux29NextFile').disabled=index<0||index>=ux29PreviewIds.length-1;
  $('ux29PrevFile').onclick=()=>previewFile(ux29PreviewIds[index-1]);$('ux29NextFile').onclick=()=>previewFile(ux29PreviewIds[index+1]);$('ux29ZoomIn').onclick=()=>{ux29Zoom=Math.min(250,ux29Zoom+25);ux29ViewScale()};$('ux29ZoomOut').onclick=()=>{ux29Zoom=Math.max(100,ux29Zoom-25);ux29ViewScale()};$('ux29Fit').onclick=()=>{ux29Zoom=100;ux29Rotate=0;ux29ViewScale();body.scrollTo(0,0)};$('ux29Rotate').onclick=()=>{ux29Rotate=(ux29Rotate+90)%360;ux29ViewScale()};
  ux29Decision();ux29ViewScale();ux29PreviewObserver=new MutationObserver(ux29ViewScale);ux29PreviewObserver.observe(body,{childList:true,subtree:true});};
$('filePreview').addEventListener('close',()=>{ux29PreviewObserver?.disconnect();ux29PreviewObserver=null;ux29PreviewScope=null;ux29PreviewIds=[];ux29PreviewId=null;});
/* Usable browser back/escape in local prototype; Telegram BackButton is wired in production. */
document.addEventListener('keydown',e=>{if(e.key==='Escape'&&document.querySelector('dialog[open]'))return;},true);
