#!/usr/bin/env node
// Exercise the real chat functions with controlled server and DOM dependencies.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const source = fs.readFileSync('webapp/manager_v2/integration.js', 'utf8');
const start = source.indexOf('async function sendIntegratedChat(row) {');
const end = source.indexOf('\nconst originalPreviewFile', start);
assert(start >= 0 && end > start);
const code = source.slice(start, end);
let calls = [];
let message = {value:'Привет'};
const files = new Map();
const drafts = {'a|customer':'Привет'};
const attachments = {};
const chatReplies = {'a|customer':'original'};
const chatBatchIds = {};
const row = {id:'a', applicationId:'a'};
const context = {
  requestBusy:false, serverConnected:true, chatRole:'customer', drafts, attachments,
  chatReplies, chatBatchIds, fileRegistry:files, crypto:{randomUUID:()=> 'batch'},
  chatKey:(r, role)=>`${r.id}|${role}`,
  $:id => id === 'message' ? message : null,
  document:{body:{classList:{add(){},remove(){}}}},
  toast:value=>calls.push(['error',value]),
  renderChat:()=>{}, applyServerSnapshot:()=>{}, saveChatDrafts:()=>{},
  runServerCommand:async (r, action, payload)=>{
    assert.equal(context.requestBusy, false, 'text must not lock itself out');
    calls.push(['command',action,payload]); return true;
  },
  serverApi:{
    sendCustomerChat:async (id, payload)=>calls.push(['customer',id,payload]),
    sendExecutorChat:async (id,payload)=>calls.push(['executor',id,payload]),
    bootstrap:async()=>({}),
  },
};
vm.createContext(context);
vm.runInContext(code, context);
(async()=>{
  assert.equal(await context.sendIntegratedChat(row), true);
  assert.equal(calls[0][1], 'message.send');
  assert.equal(calls[0][2].replyToMsgId, 'original');
  assert.equal(drafts['a|customer'], undefined);
  message.value = 'Подпись';
  attachments['a|customer'] = ['file-1'];
  files.set('file-1',{file:{name:'example.pdf'}});
  chatReplies['a|customer'] = 'another';
  assert.equal(await context.sendIntegratedChat(row), true);
  assert.equal(calls[1][0], 'customer');
  assert.equal(calls[1][2].files[0].name, 'example.pdf');
  assert.equal(calls[1][2].replyToMsgId, 'another');
  assert.equal(attachments['a|customer'], undefined);
  context.chatRole = 'executor';
  row.orderId = 'order';
  attachments['a|executor'] = ['file-1', 'file-1'];
  message.value = 'Документы';
  assert.equal(await context.sendIntegratedChat(row), true);
  assert.equal(calls[2][0], 'executor');
  assert.equal(calls[2][2].batchId, 'batch');
  message.value='Сохранить';
  context.runServerCommand=async()=>false;
  assert.equal(await context.sendIntegratedChat(row), false);
  assert.equal(message.value, 'Сохранить');
  console.log('OK: chat text, replies, files, executor batch and failed draft');
})().catch(error=>{console.error(error);process.exit(1);});
