const fs = require('node:fs');
const vm = require('node:vm');
const assert = require('node:assert/strict');
const source = fs.readFileSync('webapp/manager_v2/integration.js', 'utf8');
const start = source.indexOf('window.addEventListener("change", async event => {');
const end = source.indexOf('\n$("reloadSnapshot")', start);
let listener;
let sent;
let renders = 0;
const material = {id:'file', status:'new'};
const context = {
  window:{addEventListener:(name, fn)=>{listener=fn;}},
  matRow:{id:'app'}, matState:()=>({items:[material]}),
  stopLocal:()=>{}, matRender:()=>{renders++;},
  runServerCommand:async (row, command, payload)=>{sent=payload;},
};
vm.runInNewContext(source.slice(start,end),context);
(async()=>{
  const element={dataset:{matSelect:'file'},checked:true};
  await listener({target:element});
  assert.equal(sent.values.status,'accepted');
  assert.equal(sent.values.selected,true);
  assert.equal(renders,1);
  material.status='accepted'; element.checked=false;
  await listener({target:element});
  assert.equal(sent.values.selected,false);
  assert.equal(sent.values.status,undefined);
  console.log('PASS: new material approval and selection are sent atomically; deselection preserves approval');
})().catch(error=>{console.error(error);process.exitCode=1;});
