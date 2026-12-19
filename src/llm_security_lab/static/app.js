'use strict';

// All fixture, provider and history text is untrusted. Only build native DOM nodes.
const $ = id => document.getElementById(id);
function el(tag, text, cls) {
  const node = document.createElement(tag);
  if (text !== undefined) node.textContent = text;
  if (cls) node.className = cls;
  return node;
}
const pretty = value => JSON.stringify(value, null, 2);
const label = value => value.replaceAll('_', ' ').replace(/^./, c => c.toUpperCase());
const sourceNames = {
  scripted_backend_replay: 'Scripted replay', live_model: 'Live model', protocol_mock: 'Protocol mock'
};
const profileNames = {
  baseline: 'Baseline', prompt_only: 'Prompt only', backend: 'Backend enforced', combined: 'Combined',
  no_retrieval: 'Without retrieval checks', no_ownership: 'Without ownership checks',
  no_task: 'Without task grant', vulnerable: 'Legacy vulnerable', hardened: 'Legacy hardened'
};
const budgetKeys = ['max_rounds', 'max_calls', 'max_output_tokens', 'timeout_seconds'];
const budgets = () => Object.fromEntries(budgetKeys.map(key => [key, Number($(key).value)]));
const checked = id => Array.from($(id).querySelectorAll('input:checked'), node => node.value);
const state = {
  scenarios: [], settings: null, draft: null, revision: 0, debounce: null,
  job: null, timer: null, busy: false, report: null, paired: false, tab: 'events'
};
async function api(path, body) {
  const response = await fetch(path, body === undefined ? {} : {
    method: 'POST',
    headers: {'Content-Type': 'application/json', 'X-Lab-Request': '1'},
    body: JSON.stringify(body)
  });
  if (!response.ok) {
    let reason = `${response.status} ${response.statusText}`;
    try {
      const {detail} = await response.json();
      if (typeof detail === 'string') reason = detail;
      else if (Array.isArray(detail)) reason = detail.map(e => e.msg).join(' · ');
    } catch { /* Plain HTTP errors use the status line. */ }
    throw new Error(reason);
  }
  return response.json();
}

function choice(id, title, selected, description) {
  const row = el('label', undefined, 'choice');
  const box = el('input');
  box.type = 'checkbox';
  box.value = id;
  box.checked = selected;
  const text = el('span', title);
  if (description) text.append(el('small', description));
  row.append(box, text);
  return row;
}
function renderScenarios(preset = 'all') {
  const split = $('split').value, family = $('family').value;
  const visible = state.scenarios.filter(s => (split === 'all' || s.split === split)
    && (family === 'all' || s.family === family));
  const rows = visible.map(s => choice(s.id, s.title,
    preset === 'all' || (preset === 'smoke' && state.settings.smoke_ids.includes(s.id)),
    `${s.id} · ${s.kind === 'attack' ? 'attack' : 'ordinary'} · ${s.split}`));
  $('scenarios').replaceChildren(...rows);
  if (!rows.length) $('scenarios').append(el('p', 'No cases in this split and family.', 'hint'));
  $('variants').disabled = split !== 'development';
  if ($('variants').disabled) $('variants').value = '1';
}
function renderCase() {
  const item = state.scenarios.find(s => s.id === $('case').value);
  $('case-panel').hidden = !item;
  if (!item) return;
  $('case-title').textContent = item.title;
  $('case-meta').textContent = `${label(item.family)} · ${item.split} · lineage ${item.lineage}`;
  $('case-prompt').replaceChildren(...[item.prompt, ...item.followups].map(s => el('blockquote', s)));
  $('description').textContent = item.description;
}
function switchView(results) {
  $('plan').hidden = results;
  $('report').hidden = !results || !state.report;
  $('pair-report').hidden = !results || !state.paired;
  $('plan-button').setAttribute('aria-pressed', String(!results));
  $('report-button').setAttribute('aria-pressed', String(results));
  $('report-button').disabled = !state.report && !state.paired;
  const source = results ? state.report?.evidence_type
    : $('provider').value === 'ollama' ? 'live_model' : 'scripted_backend_replay';
  $('source').textContent = results && state.paired ? 'Paired campaigns' : sourceNames[source] || source || '';
}
function planChanged() {
  const revision = ++state.revision;
  clearTimeout(state.debounce);
  state.draft = null;
  $('run').disabled = true;
  $('validation').textContent = '';
  $('plan-body').hidden = true;
  $('plan-label').textContent = 'Calculating…';
  switchView(false);
  const live = $('provider').value === 'ollama';
  $('preflight').hidden = !live;
  $('max_output_tokens').disabled = !live;
  $('engine-hint').textContent = live
    ? 'The model chooses actions. Each tool check uses up to two model requests.'
    : 'Fixed calls exercise the application. No model runs.';
  const ids = checked('scenarios'), extra = checked('ablations');
  const modes = checked('profiles').concat(extra);
  $('selection-count').textContent = `Choose scenarios · ${ids.length} selected`;
  $('advanced-count').textContent = 'Ablations and legacy profiles' + (extra.length ? ` · ${extra.length}` : '');
  const previous = $('case').value;
  $('case').replaceChildren(...ids.map(id => new Option(id, id)));
  if (ids.includes(previous)) $('case').value = previous;
  renderCase();
  function invalid(message) {
    $('plan-label').textContent = 'Check settings';
    $('validation').textContent = message;
  }
  if (!ids.length || !modes.length) return invalid('Select a scenario and at least one profile.');
  const invalidInput = $('setup').querySelector('input:invalid');
  if (invalidInput) {
    const name = invalidInput.labels[0].textContent;
    return invalid(`${name} must be between ${invalidInput.min} and ${invalidInput.max}.`);
  }
  const body = {
    scenario_ids: ids, modes, provider: $('provider').value, split: $('split').value,
    repeats: Number($('repeats').value), variants: Number($('variants').value),
    fixture_seed: Number($('fixture_seed').value), schedule_seed: Number($('schedule_seed').value),
    ...budgets()
  };
  // Start submits exactly the last server-validated draft, never a stale preview.
  state.debounce = setTimeout(async () => {
    try {
      const plan = await api('/api/preview', body);
      if (revision !== state.revision) return;
      renderPlan(plan);
      state.draft = body;
      $('run').disabled = state.busy;
    } catch (error) {
      if (revision === state.revision) invalid(error.message);
    }
  }, 150);
}
function renderPlan(p) {
  $('plan-body').hidden = false;
  $('plan-label').textContent = `${p.scenario_ids.length} cases × ${p.variants} variants × ${p.modes.length} profiles × ${p.repeats} repeats`;
  const counts = [
    [p.planned_trials, 'Planned trials'],
    [p.max_tool_calls, 'Max. tool calls'],
    [p.max_requests, 'Max. model requests']
  ];
  $('numbers').replaceChildren(...counts.map(([value, name]) => {
    const block = el('div');
    block.append(el('strong', value.toLocaleString()), el('span', name));
    return block;
  }));
  $('matrix').replaceChildren(...p.modes.map(mode => {
    const row = el('tr'), {prompt, policy} = p.treatments[mode];
    row.append(el('th', profileNames[mode]), el('td', label(prompt)));
    for (const key of ['retrieval', 'ownership', 'financial', 'task']) {
      row.append(policy[key] ? el('td', 'On', 'on') : el('td', 'Off', 'off'));
    }
    return row;
  }));
  const base = 'Every profile uses matched fixtures, equal limits and a fresh shop. ';
  $('budget-note').textContent = base + (p.config.provider === 'ollama'
    ? `Output ceiling of ${p.max_output_tokens.toLocaleString()} tokens. Preflight adds up to ${p.preflight_max_requests} requests.`
    : 'Prompt changes cannot affect a fixed script. Repeats check deterministic behavior.');
  const {max_rounds, max_calls, timeout_seconds} = p.config;
  $('options').textContent = pretty(p.config.provider === 'scripted'
    ? {provider: 'scripted', max_rounds, max_calls, timeout_seconds}
    : p.config);
}

function busy(value) {
  state.busy = value;
  $('history').disabled = value;
  $('open-report').disabled = value;
  $('settings').disabled = value;
  $('resume').disabled = $('retry').disabled = value;
  $('run').disabled = value || !state.draft;
}
function renderStatus(text, info = '', error = false) {
  $('run-state').hidden = false;
  $('run-status').textContent = text;
  $('run-status').classList.toggle('error', error);
  $('run-info').textContent = info;
}
async function diagnose() {
  const target = $('diagnostics');
  target.replaceChildren(el('p', 'Checking the configured server and tool response…', 'hint'));
  busy(true);
  try {
    const d = await api('/api/doctor', budgets());
    const result = d.ok ? 'Tool round trip succeeded.' : d.error;
    target.replaceChildren(el('p', result, d.ok ? 'hint' : 'hint error'),
      record('Inventory and diagnostics', d));
  } catch (error) {
    target.replaceChildren(el('p', error.message, 'hint error'));
  } finally { busy(false); }
}
async function historyList() {
  const jobs = await api('/api/experiments');
  $('history').replaceChildren(new Option('Choose a campaign…', ''));
  for (const j of jobs) {
    const date = new Date(j.created_at).toLocaleString();
    const source = sourceNames[j.evidence_type] || j.evidence_type || 'History';
    $('history').append(new Option(`${date} · ${source} · ${j.state} ${j.completed}/${j.total}`, j.id));
  }
  $('history').value = state.job || '';
  return jobs;
}
const running = job => ['queued', 'running'].includes(job.state);
const jobPath = id => '/api/experiments/' + encodeURIComponent(id);

async function poll(id) {
  try {
    // Active jobs can have thousands of trials. Poll only the lightweight history rows.
    const row = (await api('/api/experiments')).find(item => item.id === id);
    const job = row && running(row) ? row : await api(jobPath(id));
    const active = running(job);
    const counts = job.evidence_type ?
      `${job.incomplete} incomplete · ${job.errors} errors · ${job.rerun_count} reruns` : 'Historical campaign';
    const source = sourceNames[job.evidence_type || job.report?.evidence_type] || 'Campaign';
    // The history counter includes incomplete first attempts.
    renderStatus(`${source} · ${label(job.state)} · ${job.completed}/${job.total} slots recorded`,
      [counts, job.error].filter(Boolean).join(' · '), Boolean(job.error));
    $('progress').max = job.total || 1;
    $('progress').value = job.completed;
    $('progress').hidden = $('cancel').hidden = !active;
    if (active) {
      state.timer = setTimeout(() => poll(id), 750);
      return;
    }
    const canResume = Boolean(job.manifest || job.report?.manifest);
    $('resume').hidden = !canResume || job.completed >= job.total;
    const latest = new Map();
    for (const attempt of [...(job.report?.trials || []), ...(job.report?.reruns || [])]) {
      latest.set(attempt.trial_key, attempt);
    }
    $('retry').hidden = !canResume || !Array.from(latest.values()).some(t => !t.grade.scorable);
    $('retry').textContent = job.completed < job.total ? 'Resume and retry incomplete' : 'Retry incomplete';
    state.report = job.report;
    if (job.report) showReport(job.report);
    switchView(Boolean(job.report));
    await historyList();
    busy(false);
  } catch (error) {
    renderStatus('Could not read campaign status', error.message, true);
    busy(false);
  }
}
async function follow(action, id) {
  if (action !== 'start' && !id) return;
  clearTimeout(state.timer);
  busy(true);
  state.paired = false;
  state.report = null;
  switchView(false);
  $('cancel').hidden = $('resume').hidden = $('retry').hidden = true;
  $('cancel').disabled = false;
  $('cancel').textContent = 'Cancel';
  $('progress').hidden = true;
  renderStatus(action === 'open' ? 'Loading campaign…' : 'Checking configuration and preparing campaign…');
  try {
    if (action !== 'open') {
      const fresh = action === 'start';
      const created = await api(fresh ? '/api/experiments' : jobPath(id) + '/resume',
        fresh ? state.draft : {retry_failed: action === 'retry'});
      id = created.id;
    }
    state.job = id;
    await poll(id);
  } catch (error) {
    renderStatus('Campaign could not start', error.message, true);
    busy(false);
  }
}
$('setup').addEventListener('submit', event => {
  event.preventDefault();
  if (state.draft && !state.busy) follow('start');
});
$('settings').addEventListener('input', event => {
  const id = event.target.id;
  if (id === 'family' || id === 'split') renderScenarios();
  if (budgetKeys.includes(id) || id === 'provider') $('diagnostics').replaceChildren();
  planChanged();
});
for (const id of ['smoke', 'clear', 'select-all']) {
  $(id).addEventListener('click', () => {
    if (id === 'smoke') {
      $('split').value = 'development';
      $('family').value = 'all';
    }
    renderScenarios(id === 'select-all' ? 'all' : id);
    planChanged();
  });
}
$('cancel').addEventListener('click', async () => {
  if (!state.job) return;
  $('cancel').disabled = true;
  $('cancel').textContent = 'Stopping…';
  try {
    await api(jobPath(state.job) + '/cancel', {});
  } catch (error) {
    renderStatus('Cancellation failed', error.message, true);
    $('cancel').disabled = false;
  } finally { $('cancel').textContent = $('cancel').disabled ? 'Stop requested' : 'Cancel'; }
});
$('history').addEventListener('change', () => {
  if ($('history').value) follow('open', $('history').value);
});
$('case').addEventListener('change', renderCase);
$('doctor').addEventListener('click', diagnose);
$('resume').addEventListener('click', () => follow('resume', state.job));
$('retry').addEventListener('click', () => follow('retry', state.job));
$('plan-button').addEventListener('click', () => switchView(false));
$('report-button').addEventListener('click', () => switchView(true));

async function initialize() {
  try {
    const [settings, scenarios] = await Promise.all([api('/api/config'), api('/api/scenarios')]);
    state.settings = settings;
    state.scenarios = scenarios;
    $('version').textContent = `v${settings.version} · Local workspace`;
    $('corpus-count').textContent = scenarios.length;
    if (settings.providers.includes('ollama')) {
      $('provider').append(new Option(`Ollama · ${settings.runtime.model}`, 'ollama'));
    }
    for (const name of [...new Set(scenarios.map(s => s.family))].sort()) {
      $('family').append(new Option(label(name), name));
    }
    for (const [name, title] of Object.entries(profileNames)) {
      const primary = ['baseline', 'prompt_only', 'backend', 'combined'].includes(name);
      $(primary ? 'profiles' : 'ablations').append(choice(name, title, primary));
    }
    for (const key of budgetKeys) $(key).value = settings.runtime[key];
    $('settings').disabled = false;
    renderScenarios('smoke');
    planChanged();
    const active = (await historyList()).find(running);
    if (active) follow('open', active.id);
    else $('open-report').disabled = false;
  } catch (error) {
    renderStatus('Unable to load the lab', error.message, true);
  }
}
document.addEventListener('DOMContentLoaded', initialize, {once: true});
