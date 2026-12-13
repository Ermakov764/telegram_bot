const fs = require('node:fs');
const vm = require('node:vm');
const assert = require('node:assert/strict');
const source = fs.readFileSync('webapp/manager_v2/integration.js', 'utf8');
const start = source.indexOf('const pendingMaterialSelections = new Map();');
const end = source.indexOf('\n$("reloadSnapshot")', start);
let listener;
const calls = [];
const row = {id:'app', materialSpace:{items:[{id:'one',status:'new',selected:false},{id:'two',status:'new',selected:false}]}};
let resolveFirst;
const first = new Promise(resolve=>{resolveFirst=resolve;});
const context = {
  window:{addEventListener:(name, fn)=>{listener=fn;}},
  matRow:row, materialDialog:{open:true,querySelector:()=>null}, serverConnected:true,
  document:{createElement:()=>({setAttribute(){}})},
  refreshMatEntry:()=>{}, matState:r=>r.materialSpace, stopLocal:()=>{}, matRender:()=>{}, toast:()=>{},
  runServerCommand:async (r, command, payload)=>{
    calls.push(payload);
    if(calls.length===1) await first;
    return true;
  },
};
vm.createContext(context);
vm.runInContext(source.slice(start,end),context);
(async()=>{
  const choose=(id,checked)=>listener({target:{dataset:{matSelect:id},checked}});
  const a=choose('one',true);
  const b=choose('two',true);
  await Promise.resolve();
  assert.equal(calls.length,1);
  // Simulate a polling response while both choices are pending.
  row.materialSpace.items.forEach(item=>{item.selected=false;item.status='new';});
  context.overlayMaterialSelections(row);
  assert(row.materialSpace.items.every(item=>item.selected));
  resolveFirst();
  await Promise.all([a,b]);
  assert.equal(calls.length,2);
  assert(calls.every(call=>call.values.status==='accepted' && call.values.selected));
  await choose('one',false);
  assert.equal(row.materialSpace.items[0].selected,false);
  assert.equal(row.materialSpace.items[1].selected,true);
  assert.equal(calls[2].values.status,undefined);
  assert.equal(vm.runInContext('pendingMaterialSelections.size',context),0);
  console.log('PASS: rapid multi-select, sequential persistence, polling overlay and deselection');
})().catch(error=>{console.error(error);process.exitCode=1;});
