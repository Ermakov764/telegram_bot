/* V2.29 chat, wizard, macros — production integration layer. */
const ux29Compact = window.ManagerNavigation?.ux29Compact || matchMedia('(max-width:1279px)');
const ux29Phone = matchMedia('(max-width:767px),(max-width:1023px) and (max-height:520px)');
const { ux29Sheet, ux29Edit, ux29Show, ux29Dialog } = window.ManagerDialogs;
let ux29ChatOrigin=null;
const ux29OldOpenChat=openChat;
openChat=function(role){const r=get();const run=()=>{if(tab!=='chat')ux29ChatOrigin={page,filter,id:selected,detail:mobileDetail};return ux29OldOpenChat(role)};if(r?._lite&&serverConnected&&window.ensureManagerRowHydrated)return void ensureManagerRowHydrated(r.id).then(run);return run()};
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
  const redraw=()=>{dirty=true;ux29Edit.dataset.ux29Dirty='1';$('ux29MPreview').textContent=T?T.expandTemplateText(r,role,text.value):text.value||'Предпросмотр';const err=T?T.validateTemplateVariables(role,text.value):'';$('ux29MError').textContent=err;$('ux29MSave').disabled=!name.value.trim()||!text.value.trim()||!!err||saving;};
  name.oninput=text.oninput=redraw;redraw();dirty=false;
  ux29Edit.querySelectorAll('[data-ux29-var]').forEach(b=>b.onclick=()=>{const p=text.selectionStart??text.value.length;const end=text.selectionEnd??p;text.setRangeText('{'+b.dataset.ux29Var+'}',p,end,'end');redraw();text.focus()});
  const close=()=>{if(!dirty||window.confirm('Закрыть без сохранения макроса?'))ux29Edit.close()};ux29Edit.querySelector('[data-ux29-close]').onclick=close;ux29Edit.oncancel=e=>{e.preventDefault();close()};
  $('ux29MSave').onclick=async()=>{if($('ux29MSave').disabled||!T)return;saving=true;redraw();try{await T.saveTemplate(role,{id:m?.id,title:name.value.trim(),body:text.value.trim()});dirty=false;delete ux29Edit.dataset.ux29Dirty;ux29Edit.close();refresh?.();toast('Макрос сохранён')}catch(err){toast(err.message||'Не удалось сохранить')}finally{saving=false;redraw()}};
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
let ux29ChatRenderRowId="";
renderChat=function(r){
  const rowId=r?.id||"";
  const lostAccess=!isMine(r);
  const switched=ux29ChatRenderRowId&&rowId&&rowId!==ux29ChatRenderRowId;
  if(lostAccess||switched){
    if(ux29ToolNode)ux29RestoreTools();
    if(ux29ToolsDialog.open)ux29ToolsDialog.close();
    if(ux29Sheet?.open)ux29Sheet.close();
  }
  if(rowId)ux29ChatRenderRowId=rowId;
  ux29OldChat(r);if(!isMine(r)||tab!=='chat')return;
  const people=document.querySelector('.chat-switch'),compose=document.querySelector('.chat-compose'),thread=$('thread');if(!people)return;
  const actionRow=document.createElement('div');actionRow.className='ux29-chat-action-row ux29-only';actionRow.innerHTML='<button class="secondary ux29-next-unread" data-next-unread type="button">Непрочитанные</button><button class="secondary" type="button" id="ux29Manage">Управление</button><button class="secondary" type="button" id="ux29ChatMore" aria-label="Другие действия">⋯</button>';people.append(actionRow);
  $('ux29Manage').onclick=()=>ux29Tools(r);$('ux29ChatMore').onclick=()=>ux29ChatMenu(r,chatRole);
  if(compose&&$('chatForm')){const a=document.createElement('div');a.className='ux29-compose-actions ux29-only';a.innerHTML='<button class="secondary" type="button" id="ux29Macros">ϟ Макросы</button><button class="secondary" type="button" id="ux29Files">▤ Файлы</button>';compose.prepend(a);$('ux29Macros').onclick=()=>ux29MacroMenu(r,chatRole);$('ux29Files').onclick=()=>ux29AttachMenu(r,chatRole);const oldAttach=$('attach').onclick;$('attach').onclick=()=>ux29Phone.matches?ux29AttachMenu(r,chatRole):oldAttach();const message=$('message');const resize=()=>{if(!ux29Phone.matches)return;message.style.height='auto';message.style.height=Math.min(message.scrollHeight,120)+'px'};message.addEventListener('input',resize);resize();}
  // Avoid a hidden tools sidebar on a compact phone taking thread space.
  if(thread&&ux29Phone.matches){requestAnimationFrame(()=>{if($('thread')===thread&&thread.scrollHeight-thread.scrollTop-thread.clientHeight<110)thread.scrollTop=thread.scrollHeight})}
  refreshNextUnread();
};
/* Sheet and file polish. */
const ux29OldMat=matRender;
matRender=function(){const host=materialDialog.querySelector('.mat-scroll'),pos=host?.scrollTop||0;ux29OldMat();for(const el of materialDialog.querySelectorAll('.mat-file > .mat-actions')){const extra=[...el.querySelectorAll('button[data-mat-status],button[data-mat-reject],button[data-mat-trash],button[data-mat-restore]')];if(!extra.length)continue;const d=document.createElement('details');d.className='ux29-file-more';d.innerHTML='<summary>Решение и действия</summary><div class="mat-actions"></div>';el.append(d);extra.forEach(b=>d.lastElementChild.append(b));}if(materialDialog.querySelector('.mat-scroll'))materialDialog.querySelector('.mat-scroll').scrollTop=pos;};
const ux29OldResults=drawResults224;
drawResults224=function(){const pos=resultDialog.querySelector('.mat-scroll')?.scrollTop||0;ux29OldResults();if(resultDialog.querySelector('.mat-scroll'))resultDialog.querySelector('.mat-scroll').scrollTop=pos;};
window.addEventListener("manager:resume",()=>{if(!document.hidden&&typeof connectManagerFrontend==="function")void connectManagerFrontend({background:true});});
ux29Compact.addEventListener("change",()=>window.ManagerViewport?.syncBackButton?.());
