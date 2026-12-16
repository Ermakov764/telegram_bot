const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');

async function main() {
  let production = true;
  let calls = 0;
  let handler = async () => new Response('{}');
  const context = {
    window: {},
    document: {querySelector: () => ({content: production ? '1' : '0'})},
    FormData, Blob, TypeError, AbortController, setTimeout, clearTimeout,
    fetch: async (...args) => { calls++; return handler(...args); },
  };
  vm.runInNewContext(fs.readFileSync('webapp/shared/api-client.js', 'utf8'), context);
  const api = context.window.SharedAPI;
  assert.equal(api.authHeaders({role: 'Customer', devId: '123'})['X-Dev-Customer-Id'], undefined);
  production = false;
  assert.equal(api.authHeaders({role: 'Customer', devId: '123'})['X-Dev-Customer-Id'], '123');
  const headers = api.authHeaders({data: 'signed', role: 'Manager', devId: '123'});
  assert.equal(headers.Authorization, 'tma signed');
  assert.equal(headers['X-Dev-Manager-Id'], undefined);
  calls = 0;
  handler = async () => { if (calls === 1) throw new TypeError('offline'); return new Response('{"ok":true}'); };
  const result = await api.fetchResponse('/api/test', {}, {retries: 1, retryDelayMs: 1, consume: api.readResponse});
  assert.equal(result.ok, true);
  assert.equal(calls, 2);
  calls = 0;
  handler = async () => { throw new TypeError('offline'); };
  await assert.rejects(api.fetchResponse('/api/test', {method: 'POST'}, {retries: 3}), /offline/);
  assert.equal(calls, 1);
  calls = 0;
  handler = async () => new Response('{"detail":"Conflict"}', {status: 409});
  await assert.rejects(api.fetchResponse('/api/test', {}, {retries: 3, consume: api.readResponse}), error => error.status === 409);
  assert.equal(calls, 1);
  handler = async (_url, options) => new Promise((_resolve, reject) => {
    options.signal.addEventListener('abort', () => reject(Object.assign(new Error('abort'), {name: 'AbortError'})));
  });
  await assert.rejects(api.fetchResponse('/api/test', {}, {timeoutMs: 5, timeoutMessage: 'timeout'}), /timeout/);
  calls = 0;
  handler = async () => ({
    ok: true,
    json: async () => {
      if (calls === 1) throw new TypeError('body interrupted');
      return {ok: true};
    },
  });
  assert.equal((await api.fetchResponse('/api/test', {}, {
    retries: 1, retryDelayMs: 1, consume: api.readResponse,
  })).ok, true);
  assert.equal(calls, 2);
  await assert.rejects(api.readResponse({json: async () => {
    throw Object.assign(new Error('body aborted'), {name: 'AbortError'});
  }}), /body aborted/);
  const blob = await api.readResponse(new Response('%PDF-test'), {blob: true});
  assert.equal(await blob.text(), '%PDF-test');
  for (const folder of ['manager_chat', 'manager_v2', 'customer/payment', 'executor/payments']) {
    const html = fs.readFileSync(`webapp/${folder}/index.html`, 'utf8');
    assert.ok(html.includes('/shared-static/api-client.js'), folder);
  }
  console.log('PASS role auth, safe GET retries, mutation non-retry, timeout and receipt bytes');
}
main().catch(error => { console.error(error); process.exitCode = 1; });
