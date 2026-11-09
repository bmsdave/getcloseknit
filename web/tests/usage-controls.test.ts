import assert from "node:assert/strict";
import { readdirSync, readFileSync, statSync } from "node:fs";
import { dirname, join } from "node:path";
import test from "node:test";
import { fileURLToPath } from "node:url";

import { controlOf, type ControlTarget } from "../src/lib/usage-controls";
import { panelLog } from "../src/lib/usage-panels";

// A DOM of one chain: enough to test what the delegated listener reads, without a browser (e2e/ui-analytics.spec.ts has the browser).
function node(tag: string, attrs: Record<string, string> = {}, parent: ControlTarget | null = null, disabled = false): ControlTarget {
  const self: ControlTarget = {
    getAttribute: (name) => attrs[name] ?? null,
    matches: (selector) => selector.includes(":disabled") ? disabled || attrs["aria-disabled"] === "true" : false,
    closest: (selector) => {
      const wanted = selector === "[data-control]" ? "data-control" in attrs : ["button", "a", "input", "select", "textarea", "summary"].includes(tag);
      return wanted ? self : parent?.closest(selector) ?? null;
    },
  };
  return self;
}

test("a click names the nearest control by its id, never anything on the page", () => {
  const button = node("button", { "data-control": "map.layers", "aria-label": "Layers" });
  const icon = node("svg", {}, button);
  assert.deepEqual(controlOf(icon), { control: "map.layers" });
});

test("a group's id covers its options, and an option adds its value", () => {
  const group = node("div", { "data-control": "layers.option" });
  const option = node("button", { "data-control-value": "ranked" }, group);
  assert.deepEqual(controlOf(option), { control: "layers.option", value: "ranked" });
});

test("padding inside a group is not a click on a control", () => {
  const group = node("div", { "data-control": "layers.option" });
  assert.equal(controlOf(node("span", {}, group)), null);
});

test("a control without an id, a disabled one and an empty target send nothing", () => {
  assert.equal(controlOf(node("button")), null);
  assert.equal(controlOf(node("button", { "data-control": "map.show" }, null, true)), null);
  assert.equal(controlOf(node("button", { "data-control": "map.show", "aria-disabled": "true" })), null);
  assert.equal(controlOf(null), null);
});

type Sent = [string, Record<string, unknown>];

function log() {
  const sent: Sent[] = [];
  let clock = 1_000_000;
  const panels = panelLog((name, props) => sent.push([name, props]), () => clock);
  return { sent, panels, tick: (ms: number) => { clock += ms; } };
}

test("a panel opened and closed with nothing chosen says so, with how it opened and how long it stayed", () => {
  const { sent, panels, tick } = log();
  panels.clicked("map.layers");
  panels.opened("layers");
  tick(7400);
  panels.clicked("layers.group");
  panels.clicked("layers.search");
  panels.closed("layers");
  assert.deepEqual(sent, [
    ["panel_open", { panel: "layers", from: "map.layers" }],
    ["panel_close", { panel: "layers", from: "map.layers", used: false, choices: 0, seconds: 7, end: "closed" }],
  ]);
});

test("a choice inside counts; another panel's control or a close does not", () => {
  const { sent, panels } = log();
  panels.opened("show");
  panels.clicked("show.overlay");
  panels.clicked("show.option");
  panels.clicked("show.about");
  panels.clicked("layers.layer");
  panels.clicked("map.sheet-close");
  panels.closed("show");
  assert.deepEqual(sent.at(-1)?.[1], { panel: "show", from: "auto", used: true, choices: 2, seconds: 0, end: "closed" });
});

test("a panel the page opened itself is auto, not a click from a while ago", () => {
  const { sent, panels, tick } = log();
  panels.clicked("map.layers");
  tick(5000);
  panels.opened("match");
  assert.deepEqual(sent[0], ["panel_open", { panel: "match", from: "auto" }]);
});

test("My match counts its edits as choices, whichever control made them", () => {
  const { sent, panels } = log();
  panels.opened("match");
  panels.event("match_edit");
  panels.event("match_run");
  panels.event("layer_view");
  panels.closed("match");
  assert.equal(sent.at(-1)?.[1].choices, 1);
  panels.event("match_edit");
  assert.equal(sent.filter(([name]) => name === "panel_close").length, 1);
});

test("leaving with a panel open ends it once; coming back starts a new stretch", () => {
  const { sent, panels, tick } = log();
  panels.opened("layers");
  tick(3000);
  panels.hidden();
  panels.hidden();
  assert.deepEqual(sent.at(-1), ["panel_close", { panel: "layers", from: "auto", used: false, choices: 0, seconds: 3, end: "hidden" }]);
  tick(60_000);
  panels.shown();
  assert.deepEqual(sent.at(-1), ["panel_open", { panel: "layers", from: "return" }]);
  panels.clicked("layers.layer");
  tick(2000);
  panels.closed("layers");
  assert.deepEqual(sent.at(-1), ["panel_close", { panel: "layers", from: "return", used: true, choices: 1, seconds: 2, end: "closed" }]);
});

test("a panel closed while the page is hidden sends nothing more, and is not reopened", () => {
  const { sent, panels } = log();
  panels.opened("show");
  panels.hidden();
  panels.closed("show");
  panels.shown();
  assert.equal(sent.length, 2);
});

test("opening a panel already open, or closing one that is not, sends nothing", () => {
  const { sent, panels } = log();
  panels.closed("layers");
  panels.opened("layers");
  panels.opened("layers");
  assert.equal(sent.length, 1);
});

// The ids in the code and the catalogue the API keeps and Grafana lists stay one list.
const web = join(dirname(fileURLToPath(import.meta.url)), "..");

function sources(dir: string): string[] {
  return readdirSync(dir).flatMap((name) => {
    const path = join(dir, name);
    if (statSync(path).isDirectory()) return sources(path);
    return /\.tsx?$/.test(name) ? [path] : [];
  });
}

function catalogue(): Record<string, string> {
  return JSON.parse(readFileSync(join(web, "..", "api", "area_api", "ui_controls.json"), "utf8")) as Record<string, string>;
}

test("every control id in the code is in the catalogue and every catalogue id is in the code", () => {
  const known = Object.keys(catalogue());
  const used = new Set<string>();
  for (const path of sources(join(web, "src"))) {
    for (const line of readFileSync(path, "utf8").split("\n")) {
      if (!/data-control=|\bcontrol=|\bcontrol: /.test(line)) continue;
      assert.doesNotMatch(line, /data-control=\{`/, `${path}: a control id is a plain string, not built at run time`);
      for (const match of line.matchAll(/"([a-z]+\.[a-z0-9-]+)"/g)) used.add(match[1]);
    }
  }
  assert.deepEqual([...used].filter((id) => !known.includes(id)).sort(), []);
  assert.deepEqual(known.filter((id) => !used.has(id)).sort(), []);
});

test("the controls the brief names are in the catalogue", () => {
  const known = catalogue();
  for (const id of ["map.my-match", "map.layers", "map.show", "map.location", "site.menu", "map.sheet-close", "area.tab", "layers.layer",
    "school.link", "rankings.on-map", "agents.action", "guide.use"]) assert.ok(known[id], id);
});
