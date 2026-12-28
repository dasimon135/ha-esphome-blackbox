// Renders the shipped card under Node with just enough DOM.
// Usage: node card_harness.js '{"hass": {...}, "config": {...}, "answers": [...], "steps": [...]}'
// `answers` are what the WebSocket command returns, call after call (null fails).
// A step is {"click": "<data-key>"} or {"hass": {...}} (merged into hass).
// Prints {text, marks, calls, focused, lines, disabled}.
"use strict";
const fs = require("fs");
const path = require("path");
const vm = require("vm");

let root = null;
class Element {
  constructor(tag) {
    Object.assign(this, { tag, children: [], className: "", dataset: {}, style: {}, attrs: {}, on: {}, text: "" });
    this.classList = { add: (name) => { this.className = `${this.className} ${name}`.trim(); } };
  }
  set textContent(value) { this.text = String(value); }
  get textContent() { return this.text + this.children.map((child) => child.textContent).join(" "); }
  appendChild(child) { this.children.push(child); return child; }
  setAttribute(name, value) { this.attrs[name] = value; }
  addEventListener(name, handler) { this.on[name] = handler; }
  all() { return this.children.flatMap((child) => [child, ...child.all()]); }
  focus() { root.activeElement = this; }
}
class Root extends Element {
  replaceChildren(...children) { this.children = children; this.activeElement = null; }
  querySelectorAll(tag) { return this.all().filter((node) => node.tag === tag); }
}
class HTMLElement {
  attachShadow() { root = this.shadowRoot = new Root("root"); }
}
const registry = {};
const window = {};
vm.runInNewContext(
  fs.readFileSync(path.join(__dirname, "../custom_components/esphome_blackbox/frontend/www/esphome-blackbox-card.js"), "utf8"),
  {
    HTMLElement, window, setInterval, clearInterval,
    document: { createElement: (tag) => new Element(tag), documentElement: { lang: "en" } },
    customElements: { get: (name) => registry[name], define: (name, cls) => { registry[name] = cls; } },
  },
);

(async () => {
  const input = JSON.parse(process.argv[2]);
  const calls = [];
  const callWS = async (message) => {
    const answer = input.answers[Math.min(calls.length, input.answers.length - 1)];
    calls.push(message);
    if (answer === null) throw new Error("not_loaded");
    return answer;
  };
  let hass = { language: "en", states: {}, entities: {}, config: { time_zone: "UTC" }, locale: { time_zone: "server", time_format: "24" }, ...input.hass, callWS };
  const card = new registry["esphome-blackbox-card"]();
  const turn = () => new Promise((resolve) => setImmediate(resolve));
  card.setConfig(input.config || {});
  card.hass = hass;
  await turn();
  for (const step of input.steps || []) {
    if (step.hass) { hass = { ...hass, ...step.hass }; card.hass = hass; }
    if (step.click) root.querySelectorAll("button").find((button) => button.dataset.key === step.click).on.click();
    await turn();
  }
  const buttons = root.querySelectorAll("button");
  console.log(JSON.stringify({
    text: root.children[1].textContent,
    marks: buttons.filter((b) => b.className === "mark").map((b) => ({ key: b.dataset.key, kind: b.children[0].className, on: b.attrs["aria-pressed"], label: b.attrs["aria-label"], ...b.style })),
    bands: root.all().filter((node) => node.className === "band").length,
    lines: root.all().filter((node) => node.className === "line").map((node) => node.textContent),
    disabled: buttons.filter((b) => b.disabled).map((b) => b.dataset.key),
    focused: root.activeElement ? root.activeElement.dataset.key : null,
    calls,
  }));
})();
