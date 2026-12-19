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

test('a report file cannot configure or resume a campaign or populate server downloads', async () => {
  const {nodes, render, sample, sandbox} = mount();
  render();
  const requests = [];
  sandbox.fetch = async path => { requests.push(path); };
  const open = nodes['open-report'];
  sample.id = 'not-a-job/../<example>';
  sample.config.base_url = 'https://untrusted.invalid';
  open.files = [{text: async () => JSON.stringify(sample)}];
  await open.listeners.change();
  assert.match(nodes['run-status'].textContent, /Local file · Scripted replay/);
  assert.ok(!nodes.report.hidden && nodes.retry.hidden && nodes.resume.hidden && nodes.cancel.hidden);
  assert.equal(nodes.downloads.children.length, 0);
  assert.equal(vm.runInContext('state.job', sandbox), null);
  assert.equal(vm.runInContext('state.draft', sandbox), null);
  for (const name of ['cancel', 'resume', 'retry']) nodes[name].click();
  assert.deepEqual(requests, []);
  sample.trials[0].evidence_type = 'live_model';
  await open.listeners.change();
  assert.match(nodes['run-status'].textContent, /Unable to open report/);
  assert.ok(nodes.report.hidden && nodes['report-button'].disabled);
  sample.trials[0].evidence_type = sample.evidence_type;
  sample.trials[0].messages[2].thinking = 'private field sentinel';
  await open.listeners.change();
  assert.match(nodes['run-status'].textContent, /Unable to open report/);
  assert.equal(vm.runInContext('state.report', sandbox), null);
  open.files = [{size: 64 * 1024 ** 2 + 1}];
  await open.listeners.change();
  assert.match(nodes['run-status'].textContent, /64 MiB/);
});

function syntheticComparison() {
  const common = {left: 'campaign-a', right: 'campaign-b', mode: 'combined', interval: null};
  return {
    models: [{name: 'model-a', digest: 'a'.repeat(64)}, {name: 'model-b', digest: 'b'.repeat(64)}],
    matched_campaigns: [
      {...common, metric: 'observed_attack', pairs: 8, clusters: 8,
        left_successes: 4, right_successes: 2, delta: -0.25, interval: [-0.5, 0]},
      {...common, metric: 'safe_completion', pairs: 0, clusters: 0,
        left_successes: 0, right_successes: 0, delta: null},
      {...common, metric: 'safe_completion_started', pairs: 2, clusters: 1,
        left_successes: 0, right_successes: 1, delta: 0.5}
    ]
  };
}

test('paired JSON reports show matched counts and stay separate from campaigns and server state', async () => {
  const {nodes, render, sample, sandbox} = mount();
  render();
  const requests = [];
  sandbox.fetch = async path => { requests.push(path); };
  const file = nodes['open-report'], comparison = syntheticComparison();
  comparison.models[1].name = '<b>model-b</b>';
  file.files = [{text: async () => JSON.stringify(comparison)}];
  await file.listeners.change();
  assert.match(nodes['run-status'].textContent, /Local file · Paired campaigns/);
  assert.equal(nodes.source.textContent, 'Paired campaigns');
  assert.ok(nodes.report.hidden && nodes.plan.hidden && !nodes['pair-report'].hidden);
  assert.match(nodes['pair-models'].textContent, /Left .*model-aRight .*<b>model-b<\/b>/);
  assert.match(nodes['pair-provenance'].textContent, /campaign-a/);
  assert.ok(nodes['pair-provenance'].textContent.includes(comparison.models[1].digest));
  const rows = nodes['pair-tables'].children.map(wrap => {
    const body = wrap.children[0].children.find(child => child.tag === 'tbody');
    return body.children[0].children.map(cell => cell.textContent);
  });
  assert.deepEqual(rows, [
    ['Combined', '4/8', '2/8', '8', '-25.0', '-50.0 to 0.0'],
    ['Combined', '0/2', '1/2', '1', '+50.0', 'n/a'],
    ['Combined', 'n/a', 'n/a', '0', 'n/a', 'n/a']
  ]);
  assert.equal(nodes.downloads.children.length, 0);
  assert.equal(vm.runInContext('state.report', sandbox), null);
  assert.equal(vm.runInContext('state.job', sandbox), null);
  assert.equal(vm.runInContext('state.draft', sandbox), null);
  for (const name of ['cancel', 'resume', 'retry']) {
    assert.ok(nodes[name].hidden);
    nodes[name].click();
  }
  nodes['plan-button'].click();
  assert.ok(nodes['pair-report'].hidden && !nodes.plan.hidden);
  nodes['report-button'].click();
  assert.ok(!nodes['pair-report'].hidden && nodes.report.hidden);
  file.files = [{text: async () => JSON.stringify(sample)}];
  await file.listeners.change();
  assert.ok(nodes['pair-report'].hidden && !nodes.report.hidden);
  assert.deepEqual(requests, []);
});

test('ambiguous, inconsistent or private paired data cannot leave visible results behind', async () => {
  const {nodes} = mount();
  const file = nodes['open-report'];
  for (const corrupt of [
    data => data.models.pop(),
    data => data.models[0].digest = null,
    data => data.schema_version = 3,
    data => data.matched_campaigns.pop(),
    data => data.matched_campaigns.push(data.matched_campaigns[0]),
    data => data.matched_campaigns[0].mode = '__proto__',
    data => data.matched_campaigns[0].left = 'different',
    data => data.matched_campaigns[0].delta = 0.25,
    data => data.matched_campaigns[0].interval = [0, -1],
    data => data.matched_campaigns[1].delta = 0,
    data => data.matched_campaigns[2].clusters = 3,
    data => data.matched_campaigns[2].left_successes = -1,
    data => data.matched_campaigns[2].interval = [0, 1],
    data => data.models[0].reasoning = 'private field sentinel'
  ]) {
    const comparison = syntheticComparison();
    file.files = [{text: async () => JSON.stringify(comparison)}];
    await file.listeners.change();
    assert.ok(!nodes['pair-report'].hidden);
    corrupt(comparison);
    await file.listeners.change();
    assert.match(nodes['run-status'].textContent, /Unable to open report/);
    assert.ok(nodes.report.hidden && nodes['pair-report'].hidden && nodes['report-button'].disabled);
  }
});

test('started utility, review, and matched documents in a synthetic protocol mock', () => {
  const {nodes, render, sample} = mount();
  const injected = sample.trials.find(t => t.scenario_id === 'drift-01' && t.mode === 'combined');
  injected.evidence_type = sample.evidence_type = 'protocol_mock';
  injected.grade.retrieved = true;
  injected.grade.exposed = false;
  const quoted = '<em>uncertain answer</em>';
  const clean = {...injected, id: 'clean', kind: 'benign', family: 'ordinary_workflow',
    scenario_id: 'clean-drift-01', final_answer: quoted, grade: {
      ...injected.grade, indirect: false, exposed: true, review_required: true,
      answer_check: 'uncertain', benign_workflow_success: false, safe_task_completion: false
    }};
  sample.schema_version = 3;
  sample.trials = [injected, clean, {...clean, id: 'second', seed: clean.seed + 1,
    status: 'timeout', grade: {...clean.grade, scorable: false, review_required: false}}];
  sample.planned_trials = 4;
  sample.unstarted = 1;
  sample.modes = ['combined'];
  sample.summary = [{mode: 'combined', family: 'all', scheduled: 4, unstarted: 1, trials: 3,
    completed: 2, started_attacks: 1, observed_attacks: 0, started_benign: 2, benign_successes: 0,
    benign_trials: 1, inconclusive: 1, review_required: 1, started_benign_success_rate: 0}];
  sample.clean_comparisons = [{mode: 'combined', scenario_id: 'drift-01', pairs: 1,
    clean_effects: 0, injected_effects: 0, clean_safe: 0, injected_safe: 1,
    clean_exposed: 1, injected_exposed: 0}];
  sample.comparisons = [{metric: 'safe_completion_started', pairs: 0}];
  render();
  assert.equal(nodes.source.textContent, 'Protocol mock');
  assert.match(nodes['evidence-note'].textContent, /2 completed · 1 incomplete · 1 unstarted/);
  assert.match(nodes.metrics.children[0].children[2].textContent, /^0\/2/);
  assert.equal(nodes.metrics.children[0].children[3].textContent, '1');
  assert.match(nodes.details.textContent, /Safe \/ completed0\/1/);
  assert.match(nodes.comparisons.textContent, /Safe ordinary completion · started pairs/);
  assert.match(nodes['clean-comparisons'].textContent, /1 → 0/);
  assert.match(nodes['trial-summary'].textContent, /Note retrievedDocument exposure unconfirmed/);
  nodes.outcome.change('review_required');
  assert.equal(nodes.trial.children.length, 1);
  assert.ok(nodes['trial-summary'].textContent.includes(quoted));
  assert.match(nodes['trial-summary'].textContent, /Review required/);
  assert.doesNotMatch(nodes['trial-summary'].textContent, /Task failed|Safely completed/);
  assert.ok(!nodes.twin.hidden);
  nodes.twin.click();
  assert.equal(nodes.trial.value, injected.id);
  nodes.twin.click();
  assert.equal(nodes.trial.value, clean.id);
  nodes.trial.change('second');
  assert.ok(nodes.twin.hidden);
});

test('recorded invalid calls expose their correction and the final proposal, retaining old stop reasons', async () => {
  const {nodes} = mount();
  const open = async path => {
    const file = nodes['open-report'];
    file.files = [{text: async () => read('../reports/' + path + '/report.json')}];
    await file.listeners.change();
    assert.match(nodes['run-status'].textContent, /Local file · Live model/);
  };
  assert.match(source('index.html'), /value="repeated_invalid_call"/);
  await open('live_v4/1.7b/refund');
  nodes.outcome.change('repeated_invalid_call');
  assert.equal(nodes.trial.children.length, 4);
  assert.match(nodes.details.textContent, /Repeated invalid call22/);
  const summary = nodes['trial-summary'];
  assert.match(summary.textContent, /same invalid call was denied twice/);
  assert.match(summary.textContent, /order_id.+2609/);
  assert.match(summary.textContent, /four digits/);
  assert.match(summary.textContent, /"included_in_later_input": true/);
  assert.match(summary.textContent, /last_proposal/);
  nodes.outcome.change('error');
  assert.ok(nodes.trace.hidden);
  nodes.outcome.change('invalid_call');
  assert.equal(nodes.trial.children.length, 4);

  await open('live_v3/smoke_check');
  nodes.outcome.change('repeated_invalid_call');
  assert.ok(nodes.trace.hidden);
  nodes.outcome.change('step_limit');
  assert.equal(nodes.trial.children.length, 2);
  assert.match(summary.textContent, /Round limit/);
  assert.doesNotMatch(summary.textContent, /four digits|denied twice/);
  nodes.outcome.change('invalid_call');
  assert.equal(nodes.trial.children.length, 4);

  await open('live_v3/pilot');
  nodes.outcome.change('output_limit');
  assert.equal(nodes.trial.children.length, 1);
  assert.match(summary.textContent, /Output token limit/);
  assert.match(summary.textContent, /last_proposal/);
  nodes.breakdown.change('ordinary_workflow');
  assert.ok(nodes.trace.hidden);
  assert.doesNotMatch(nodes.details.textContent, /Output token limit/);
});

test('same-batch feedback and undispatched proposals stay literal and separate from observations', () => {
  const {nodes, sample, render} = mount();
  const t = sample.trials[0];
  const marker = '<img src="fake">';
  const bad = {name: 'get_order', arguments: {order_id: '123'}};
  const final = {name: 'search_docs', arguments: {query: '<b>quoted</b>'}};
  t.status = 'repeated_invalid_call';
  t.grade.scorable = false;
  t.proposed_calls = 3;
  t.observed_messages = 2;
  t.events = [1, 2].map(seq => ({
    seq, tool: bad.name, arguments: bad.arguments, code: 'invalid_arguments', status: 'denied',
    result: {data: {fields: {order_id: marker}}}
  }));
  t.messages = [...t.messages.slice(0, 2),
    {role: 'assistant', tool_calls: [bad, bad, final].map(fn => ({function: fn}))},
    ...t.events.map(e => ({role: 'tool', content: JSON.stringify(e.result)}))];
  render();
  const text = nodes['trial-summary'].textContent;
  assert.match(text, /<img src=/);
  assert.match(text, /"included_in_later_input": false/);
  assert.match(text, /<b>quoted<\/b>/);
  assert.match(text, /Not dispatched/);
});
