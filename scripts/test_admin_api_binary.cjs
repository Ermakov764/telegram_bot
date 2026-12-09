const fs = require('fs');
const vm = require('vm');
const assert = require('assert');
const code = fs.readFileSync('webapp/admin_v1/api.js', 'utf8');
const response = new Response(new Uint8Array([37,80,68,70]), {headers:{'Content-Type':'application/pdf'}});
const context = {window:{},document:{querySelector:()=>null},fetch:async()=>response,Response,FormData,Blob};
vm.createContext(context);
vm.runInContext(code,context);
(async()=>{const blob=await context.window.AdminAPI.request('/files/example/download',{blob:true});assert.deepStrictEqual([...new Uint8Array(await blob.arrayBuffer())],[37,80,68,70]);console.log('PASS admin API binary file response')})().catch(err=>{console.error(err);process.exit(1)});
