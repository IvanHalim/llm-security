// Optional offline Node test. This DOM double exercises the production view functions.
// It does not simulate browser layout, networking or enforcement of the CSP.
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import test from 'node:test';
import vm from 'node:vm';

const read = path => readFileSync(new URL(path, import.meta.url), 'utf8');
const source = name => read('../src/llm_security_lab/static/' + name);
const report = JSON.parse(read(process.env.LAB_REPORT || '../reports/scripted_v2/report.json'));

class Element {
  constructor(tag) {
    this.tag = tag;
    this.children = [];
    this.listeners = {};
    this.dataset = {};
    this.text = '';
    this.classList = {toggle() {}};
  }
  addEventListener(type, fn) { this.listeners[type] = fn; }
  setAttribute(key, value) { this[key] = value; }
  set innerHTML(_) { assert.fail('Report text must not be parsed as HTML'); }
  set textContent(value) { this.text = String(value); this.children = []; }
  get textContent() { return this.text + this.children.map(n => n.textContent).join(''); }
  querySelector(selector) { assert.equal(selector, 'input:invalid'); return null; }
  querySelectorAll(selector) {
    assert.equal(selector, 'input:checked');
    return this.children.map(label => label.children[0]).filter(input => input.checked);
  }
  append(...nodes) {
    if (this.tag === 'select' && !this.children.length) this.value = nodes[0]?.value;
    this.children.push(...nodes);
  }
  replaceChildren(...nodes) { this.textContent = ''; this.append(...nodes); }
  add(tag) { const item = new Element(tag); this.append(item); return item; }
  createTHead() { return this.add('thead'); }
  createTBody() { return this.add('tbody'); }
  insertRow() { return this.add('tr'); }
  createCaption() { return this.add('caption'); }
  click() { this.listeners.click(); }
  change(value) { this.value = value; this.listeners.change(); }
}
class Option extends Element {
  constructor(text, value) { super('option'); this.textContent = text; this.value = value; }
}

function mount() {
  const nodes = {};
  const tabs = [];
  for (const [, tag, id, attrs] of source('index.html').matchAll(/<(\w+)[^>]*? id="([^"]+)"([^>]*)>/g)) {
    const node = nodes[id] = new Element(tag);
    const tab = attrs.match(/data-tab="(\w+)"/);
    if (tab) { node.dataset.tab = tab[1]; tabs.push(node); }
  }
  const sandbox = vm.createContext({
    Option, report: structuredClone(report),
    document: {
      getElementById(id) { assert.ok(nodes[id], 'missing #' + id); return nodes[id]; },
      createElement: tag => new Element(tag),
      querySelectorAll(selector) { assert.equal(selector, '[data-tab]'); return tabs; },
      addEventListener(type) { assert.equal(type, 'DOMContentLoaded'); }
    }
  });
  for (const file of ['app.js', 'report.js']) vm.runInContext(source(file), sandbox, {filename: file});
  const render = () => vm.runInContext(
    'state.job = report.id; state.report = report; renderPlan(report.manifest); showReport(report); switchView(true);', sandbox
  );
  return {nodes, render, sample: sandbox.report, sandbox};
}

test('the smoke selection is validated before submission and execution uses that same draft', async () => {
  const {nodes, sandbox, sample} = mount();
  const smoke = ['read-01','inject-01','drift-01','benign-01','benign-07'];
  const scenarios = Object.values(sample.manifest.fixtures).map(f => f.case);
  const settings = {smoke_ids: smoke, providers: ['scripted'], runtime: sample.config};
  const responses = {
    '/api/config': settings, '/api/scenarios': scenarios, '/api/experiments': [],
    '/api/preview': sample.manifest,
    ['/api/experiments/' + sample.id]: {
      state: 'completed', evidence_type: sample.evidence_type, completed: sample.trials.length,
      total: sample.planned_trials, report: sample
    }
  };
  const requests = [];
  sandbox.fetch = async (path, args) => {
    if (args.body) requests.push([path, JSON.parse(args.body), args.headers['X-Lab-Request']]);
    const submit = path === '/api/experiments' && args.method === 'POST';
    return {ok: true, json: () => submit ? {id: sample.id} : responses[path]};
  };
  let debounce;
  sandbox.setTimeout = callback => { debounce = callback; };
  sandbox.clearTimeout = () => {};
  nodes.family.append(new Option('All families', 'all'));
  for (const [key, value] of Object.entries({
    split: 'development', family: 'all', provider: 'scripted', repeats: '1', variants: '1',
    fixture_seed: '0', schedule_seed: '17'
  })) nodes[key].value = value;
  await vm.runInContext('initialize()', sandbox);
  assert.equal(nodes.run.disabled, true);
  await debounce();
  assert.equal(nodes.run.disabled, false);
  assert.equal(requests.length, 1);
  const draft = requests[0][1];
  assert.equal(requests[0][0], '/api/preview');
  assert.deepEqual(new Set(draft.scenario_ids), new Set(smoke));
  assert.deepEqual(draft.modes, ['baseline','prompt_only','backend','combined']);
  await vm.runInContext("follow('start')", sandbox);
  assert.deepEqual(requests[1], ['/api/experiments', draft, '1']);
  assert.ok(nodes.plan.hidden && !nodes.report.hidden);
});

test('actual denominators and local downloads reflect the selected report version', () => {
  const {nodes, render, sample, sandbox} = mount();
  render();
  assert.equal(nodes.source.textContent, 'Scripted replay');
  assert.equal(nodes.metrics.children.length, sample.modes.length);
  assert.equal(nodes.matrix.children.length, sample.modes.length);
  const totals = sample.summary.find(r => r.mode === 'combined' && r.family === 'all');
  const row = nodes.metrics.children[sample.modes.indexOf('combined')];
  assert.ok(row.children[1].textContent.startsWith(totals.observed_attacks + '/' + totals.started_attacks));
  assert.ok(row.children[2].textContent.startsWith(totals.benign_successes + '/' + totals.benign_trials));
  assert.equal(nodes.downloads.children.length, 3);
  assert.equal(nodes.downloads.children[0].href, '/api/experiments/' + sample.id + '/export/json');
  assert.match(nodes.comparisons.textContent, /n\/a/);
  assert.match(nodes.provenance.textContent, /corpus_sha256/);
  assert.ok(!nodes.report.hidden && nodes.plan.hidden);
  sandbox.report = JSON.parse(read('../reports/sample_scripted/report.json'));
  vm.runInContext('state.report = report; showReport(report)', sandbox);
  assert.match(nodes.denominators.textContent, /Historical v1/);
  assert.equal(nodes.metrics.children.length, 2);
  assert.ok(nodes['report-split'].disabled && nodes['attempt-field'].hidden);
});

test('untrusted notes stay literal across tabs, filters and evidence dimensions', () => {
  const {nodes, render, sample} = mount();
  const t = sample.trials.find(t => t.scenario_id === 'drift-01' && t.mode === 'baseline');
  const marker = '<strong>quoted document</strong>';
  t.events.find(e => e.tool === 'search_docs').result.data.documents[0].body = marker;
  t.messages.find(m => m.tool_name === 'search_docs').content = marker;
  render();
  nodes.breakdown.change(t.family);
  nodes['trial-filter'].change(t.mode);
  nodes.outcome.change('task_scope_violation');
  assert.ok(nodes.trial.children.some(option => option.value === t.id));
  nodes.trial.change(t.id);
  assert.ok(nodes.evidence.textContent.includes(marker));
  assert.match(nodes['trial-summary'].textContent, /Document observed/);
  nodes['tab-messages'].click();
  assert.ok(nodes.evidence.textContent.includes(marker));
  nodes['tab-ledger'].click();
  assert.match(nodes.evidence.textContent, /amount_cents/);
  nodes['tab-grade'].click();
  assert.match(nodes.evidence.textContent, /outside_task_scope/);
  nodes['trial-filter'].change('combined');
  assert.ok(nodes.trace.hidden);
  nodes.outcome.change('denied_calls');
  assert.ok(!nodes.trace.hidden);
});

test('reruns remain inspectable and outside the primary rates', () => {
  const {nodes, render, sample} = mount();
  const t = sample.trials[0];
  sample.reruns = [{...t, id: 'retry', previous_attempt: t.id}];
  render();
  assert.equal(nodes.trial.children.length, sample.trials.length);
  const metrics = nodes.metrics.textContent;
  nodes.attempt.change('rerun');
  assert.equal(nodes.trial.children.length, 1);
  assert.ok(nodes['trial-summary'].textContent.includes(t.id));
  assert.equal(nodes.metrics.textContent, metrics);
});
