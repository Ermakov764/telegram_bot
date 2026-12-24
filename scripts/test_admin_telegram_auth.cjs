const fs = require('fs');
const vm = require('vm');
const assert = require('assert');

async function check(folder, apiName, source) {
  const listeners = {};
  const requests = [];
  const context = {
    window: {},
    location: {hash: source === 'hash' ? '#tgWebAppData=signed%3Dlaunch' : '', origin: 'https://app.test', href: 'https://app.test/admin'},
    document: {querySelector: () => null, addEventListener: (name, fn) => {listeners[name] = fn;}},
    URL, URLSearchParams, FormData, Blob, AbortController, setTimeout, clearTimeout,
    fetch: async (url, options) => {
      requests.push(options);
      return {ok: true, text: async () => '{}'};
    },
  };
  vm.createContext(context);
  for (const file of ['webapp/manager/telegram-auth.js', 'webapp/shared/api-client.js', `webapp/${folder}/api.js`]) {
    vm.runInContext(fs.readFileSync(file, 'utf8'), context);
  }
  if (source === 'delayed') {
    setTimeout(() => {context.window.Telegram = {WebApp: {initData: 'signed=launch'}};}, 50);
  }
  await context.window[apiName].request('/bootstrap');
  assert.equal(requests[0].headers.Authorization, 'tma signed=launch');
  const link = {href: 'https://app.test/owner'};
  listeners.click({target: {closest: () => link}});
  assert.equal(new URLSearchParams(new URL(link.href).hash.slice(1)).get('tgWebAppData'), 'signed=launch');
  const external = {href: 'https://other.test/owner'};
  listeners.click({target: {closest: () => external}});
  assert.equal(external.href, 'https://other.test/owner');
}
(async () => {
  for (const [folder, name] of [['admin', 'AdminAPI'], ['superuser', 'OwnerAPI']]) {
    for (const source of ['hash', 'delayed']) await check(folder, name, source);
  }
  console.log('PASS administrative launch hash, delayed SDK, internal navigation and external-link isolation');
})().catch(error => {console.error(error); process.exit(1);});
