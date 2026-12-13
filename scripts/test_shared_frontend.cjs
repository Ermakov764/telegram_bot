const fs = require('fs');
const vm = require('vm');
const assert = require('assert');

async function checkClient(folder, apiName) {
  const requests = [];
  let response = new Response('{}');
  const context = {
    window: {},
    document: {querySelector: selector => ({content: selector.includes('webapp-production') ? '1' : '123'})},
    FormData, Blob, setTimeout,
    fetch: async (url, init) => { requests.push({url, init}); return response; },
  };
  vm.createContext(context);
  for (const file of ['webapp/shared/api-client.js', `webapp/${folder}/api.js`]) {
    vm.runInContext(fs.readFileSync(file, 'utf8'), context);
  }
  const api = context.window[apiName];
  await api.request('/test', {method: 'POST', body: {value: 1}});
  assert.equal(requests[0].init.headers['X-Dev-Admin-Id'], undefined);
  assert.equal(requests[0].init.body, '{"value":1}');
  assert.equal(requests[0].init.headers['Content-Type'], 'application/json');
  const form = new FormData();
  form.append('file', new Blob(['content']), 'file.txt');
  response = new Response('');
  assert.equal(await api.request('/api/upload', {method: 'POST', body: form}), null);
  assert.equal(requests[1].url, '/api/upload');
  assert.equal(requests[1].init.body, form);
  assert.equal(requests[1].init.headers['Content-Type'], undefined);
  for (const [body, message, code] of [
    ['{"detail":"Denied"}', 'Denied', undefined],
    ['{"detail":{"message":"Conflict","code":"CONFLICT"}}', 'Conflict', 'CONFLICT'],
    ['{"detail":[{"msg":"Invalid field"}]}', 'Invalid field', undefined],
    ['Unavailable', 'Unavailable', undefined],
  ]) {
    response = new Response(body, {status: 422});
    await assert.rejects(api.request('/test'), error => error.message === message && error.status === 422 && error.code === code);
  }
  response = new Response(new Uint8Array([37, 80, 68, 70]));
  const blob = await api.request('/test', {blob: true});
  assert.equal(await blob.text(), '%PDF');
}

function checkDownload() {
  const events = [];
  let fail = false;
  const link = {
    click: () => { events.push('click'); if (fail) throw new Error('blocked'); },
    remove: () => events.push('remove'),
  };
  const context = {
    window: {},
    document: {createElement: () => link, body: {append: () => events.push('append')}},
    URL: {createObjectURL: () => 'blob:test', revokeObjectURL: url => events.push(url)},
    setTimeout: fn => fn(),
  };
  vm.createContext(context);
  vm.runInContext(fs.readFileSync('webapp/shared/download.js', 'utf8'), context);
  context.window.FileDownload.saveBlob({}, 'чек.pdf');
  assert.equal(link.download, 'чек.pdf');
  assert.deepEqual(events, ['append', 'click', 'remove', 'blob:test']);
  events.length = 0;
  fail = true;
  assert.throws(() => context.window.FileDownload.saveBlob({}, 'file'), /blocked/);
  assert.deepEqual(events, ['append', 'click', 'remove', 'blob:test']);
}

(async () => {
  await checkClient('admin_v1', 'AdminAPI');
  await checkClient('superuser_v1', 'OwnerAPI');
  checkDownload();
  console.log('PASS shared API errors, auth isolation, JSON, multipart, binary and download cleanup');
})().catch(error => { console.error(error); process.exit(1); });
