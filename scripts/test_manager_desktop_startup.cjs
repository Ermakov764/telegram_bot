const assert = require("node:assert/strict");
const fs = require("node:fs");
const vm = require("node:vm");

const source = fs.readFileSync("webapp/manager_v2/api.js", "utf8");
const classes = { add() {}, toggle() {}, contains() { return false; } };
const style = () => ({ setProperty() {} });
const button = { hidden: true, addEventListener(event, callback) { this[event] = callback; } };
const shell = { style: style() };
const document = {
  documentElement: { classList: classes, style: style() },
  body: { classList: classes, style: style() },
  getElementById: () => button,
  querySelector: (selector) => selector === ".shell" ? shell : null,
};
let fullscreenRequests = 0;
const telegram = {
  platform: "tdesktop",
  initData: "test-data",
  viewportHeight: 900,
  ready() { throw new Error("bridge unavailable"); },
  expand() { throw new Error("bridge unavailable"); },
  requestFullscreen() { fullscreenRequests++; },
};
const window = { Telegram: { WebApp: telegram }, innerHeight: 600, addEventListener() {} };
const context = { window, document, navigator: { userAgent: "Linux" }, location: { hash: "", search: "" }, URLSearchParams, setTimeout, clearTimeout };
vm.runInNewContext(source, context);
assert.equal(window.ManagerAPI.initData(), "test-data");
assert.equal(fullscreenRequests, 0);
assert.equal(shell.style.height, "600px");
window.innerHeight = 350;
window.ManagerAPI.applyDesktopViewport();
assert.equal(shell.style.height, "350px");
button.click();
assert.equal(fullscreenRequests, 1);
console.log("OK: Desktop startup, resize and manual fullscreen");
