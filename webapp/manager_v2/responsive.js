/* V2.29 chat, wizard, macros — production integration layer. */
const ux29Compact = window.ManagerNavigation?.ux29Compact || matchMedia('(max-width:1279px)');
const ux29Phone = matchMedia('(max-width:767px),(max-width:1023px) and (max-height:520px)');
const { ux29Sheet, ux29Edit, ux29Show } = window.ManagerDialogs;
let ux29ChatOrigin=null;
const ux29OldOpenChat=openChat;
openChat=function(role){if(tab!=='chat')ux29ChatOrigin={page,filter,id:selected,detail:mobileDetail};return ux29OldOpenChat(role)};
const ux29OldTarget=openTarget;
openTarget=function(r,role){ux29ChatOrigin={page:inApps(r)?'apps':'orders',filter:inApps(r)?'all':'active',id:r.id,detail:false};return ux29OldTarget(r,role)};
function ux29BackChat(){const r=get();if(!r)return;const dest=ux29ChatOrigin;const scroll=window.ManagerNavigation?.ux29Scroll;const key=window.ManagerNavigation?.ux29ListKey?.();const toDetail=!!(dest?.detail&&dest.id===r.id);tab='overview';mobileDetail=toDetail;render();if(!toDetail&&scroll&&key)requestAnimationFrame(()=>window.scrollTo(0,scroll[key]||0));}
/* Keep the underlying list scroll position when details are full-screen. */
document.addEventListener('click',e=>{const b=e.target.closest('button');if(!b)return;
  const scroll=window.ManagerNavigation?.ux29Scroll,key=window.ManagerNavigation?.ux29ListKey?.();
  if(ux29Compact.matches&&scroll&&key&&b.matches('[data-row],[data-next-row],[data-quick-row]')&&!mobileDetail)scroll[key]=window.scrollY;
  if(ux29Compact.matches&&scroll&&key&&b.id==='back'){const y=scroll[key]||0;requestAnimationFrame(()=>window.scrollTo(0,y));}
  if(ux29Compact.matches&&b.id==='chatBack'){e.preventDefault();e.stopImmediatePropagation();ux29BackChat();}
},true);
function ux29Tpl(){return window.ManagerTemplates}
function ux29MacroPreview(r,role,m){const T=ux29Tpl();if(!T)return m.text;return m.builtin?m.text:T.expandTemplateText(r,role,m.text)}
function ux29MacroMenu(r,role,refreshOnly){if(!isMine(r)||!roleName(r,role))return;const T=ux29Tpl();
  const draw=async q=>{if(T&&!refreshOnly)await T.loadMessageTemplates(role).catch(()=>{});const all=(T?.chatTemplatesFor(r,role)||[]).filter(x=>(x.name+' '+x.text).toLocaleLowerCase('ru').includes((q||'').toLocaleLowerCase('ru')));const list=$('ux29MacroList');if(!list)return;list.innerHTML=all.map(m=>`<div class="ux29-macro-row"><button type="button" class="ux29-menu-button" data-ux29-macro="${esc(m.id)}"><span>${esc(m.name)}<small>${esc(ux29MacroPreview(r,role,m))}</small></span><span style="flex:none">＋</span></button>${!m.builtin?`<button type="button" class="secondary ux29-icon" data-ux29-macro-edit="${esc(m.id)}" aria-label="Редактировать ${esc(m.name)}">✎</button>`:''}</div>`).join('')||'<p class="empty">Макросы не найдены.</p>';};
  if(!ux29Sheet.open)ux29Show(ux29Sheet,'Макросы',r.id+' · '+roleTitle(role),'<input type="search" id="ux29MacroSearch" aria-label="Найти макрос" placeholder="Поиск по названию или тексту"><div id="ux29MacroList" class="ux29-panel"></div>','<button type="button" class="primary" id="ux29MacroNew">＋ Создать макрос</button>');
  void draw($('ux29MacroSearch')?.value||'');if($('ux29MacroSearch'))$('ux29MacroSearch').oninput=e=>void draw(e.target.value);
  if($('ux29MacroNew'))$('ux29MacroNew').onclick=()=>ux29MacroEditor(r,role,null,()=>void draw($('ux29MacroSearch')?.value||''));
  ux29Sheet.onclick=e=>{const b=e.target.closest('button');if(!b)return;if(b.dataset.ux29Macro!==undefined){if(!isMine(r)||get()!==r||chatRole!==role){ux29Sheet.close();return}const m=(T?.chatTemplatesFor(r,role)||[]).find(x=>x.id===b.dataset.ux29Macro);if(m){ux29Sheet.close();insertMacro(r,role,T?T.resolveTemplate(r,role,m):m.text);}}else if(b.dataset.ux29MacroEdit!==undefined){const m=(T?.store?.[role]||[]).find(x=>x.id===b.dataset.ux29MacroEdit);ux29MacroEditor(r,role,m?{id:m.id,name:m.title,text:m.body}:null,()=>void draw($('ux29MacroSearch')?.value||''));}};
}
function ux29MacroEditor(r,role,m,refresh){const T=ux29Tpl(),vars=role==='customer'?['order','recipient','amount','deadline','customer']:['order','recipient','amount','deadline'];
  ux29Show(ux29Edit,m?'Редактировать макрос':'Новый макрос',roleTitle(role)+' · Сохраняется на сервере',`<label for="ux29MName">Название *</label><input id="ux29MName" maxlength="80" value="${esc(m?.name||'')}" placeholder="Например, уточнить сроки"><label for="ux29MText">Сообщение *</label><textarea id="ux29MText" rows="6" maxlength="4000" placeholder="Текст шаблона">${esc(m?.text||'')}</textarea><div class="ux29-var-row">${vars.map(v=>`<button type="button" class="secondary" data-ux29-var="${v}">{${v}}</button>`).join('')}</div><small class="ux29-note">Переменные подставляются при вставке. Макрос не отправляется автоматически.</small><div class="ux29-status" id="ux29MPreview">Предпросмотр</div><div class="ux29-form-error" id="ux29MError" role="alert"></div>${m?'<button type="button" class="danger" id="ux29MDelete">Удалить макрос</button>':''}`,'<button type="button" class="primary" id="ux29MSave">Сохранить</button>',true);
  const name=$('ux29MName'),text=$('ux29MText');let dirty=false,saving=false;
  const redraw=()=>{dirty=true;$('ux29MPreview').textContent=T?T.expandTemplateText(r,role,text.value):text.value||'Предпросмотр';const err=T?T.validateTemplateVariables(role,text.value):'';$('ux29MError').textContent=err;$('ux29MSave').disabled=!name.value.trim()||!text.value.trim()||!!err||saving;};
  name.oninput=text.oninput=redraw;redraw();dirty=false;
  ux29Edit.querySelectorAll('[data-ux29-var]').forEach(b=>b.onclick=()=>{const p=text.selectionStart??text.value.length;const end=text.selectionEnd??p;text.setRangeText('{'+b.dataset.ux29Var+'}',p,end,'end');redraw();text.focus()});
  const close=()=>{if(!dirty||window.confirm('Закрыть без сохранения макроса?'))ux29Edit.close()};ux29Edit.querySelector('[data-ux29-close]').onclick=close;ux29Edit.oncancel=e=>{e.preventDefault();close()};
  $('ux29MSave').onclick=async()=>{if($('ux29MSave').disabled||!T)return;saving=true;redraw();try{await T.saveTemplate(role,{id:m?.id,title:name.value.trim(),body:text.value.trim()});dirty=false;ux29Edit.close();refresh?.();toast('Макрос сохранён')}catch(err){toast(err.message||'Не удалось сохранить')}finally{saving=false;redraw()}};
  if($('ux29MDelete'))$('ux29MDelete').onclick=async()=>{if(!m?.id||!T||!window.confirm('Удалить этот макрос?'))return;try{await T.deleteTemplate(role,m.id);dirty=false;ux29Edit.close();refresh?.();toast('Макрос удалён')}catch(err){toast(err.message||'Не удалось удалить')}};
}
window.openManagerChatTemplates=(r,role)=>ux29MacroMenu(r,role);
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
renderChat=function(r){if(ux29ToolNode)ux29RestoreTools();if(ux29ToolsDialog.open)ux29ToolsDialog.close();if(ux29Sheet.open)ux29Sheet.close();if(ux29Edit.open)ux29Edit.close();ux29OldChat(r);if(!isMine(r)||tab!=='chat')return;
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
window.addEventListener("manager:resume",()=>{if(!document.hidden&&typeof connectManagerFrontend==="function")void connectManagerFrontend({background:true});});
ux29Compact.addEventListener("change",()=>window.ManagerViewport?.syncBackButton?.());
