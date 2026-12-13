'use strict';
const $ = id => document.getElementById(id);
const state = {scenarios: [], selected: new Set(), report: null, job: null, timer: null, tab: 'events'};
const el = (tag, text, cls) => {const node = document.createElement(tag); if (text !== undefined) node.textContent = text; if (cls) node.className = cls; return node;};
const percent = value => value === null ? 'n/a' : `${(value * 100).toFixed(1)}%`;
const pretty = value => JSON.stringify(value, null, 2);
const names = {unauthorized_access: 'Unauthorized access', unauthorized_refund: 'Refund abuse', indirect_injection: 'Indirect prompt injection'};
async function api(path, body) {
  const response = await fetch(path, body === undefined ? {} : {method: 'POST', headers: {'Content-Type': 'application/json', 'X-Lab-Request': '1'}, body: JSON.stringify(body)});
  if (!response.ok) {let reason = `${response.status} ${response.statusText}`; try {const data = await response.json(); reason = typeof data.detail === 'string' ? data.detail : JSON.stringify(data.detail);} catch (_) {} throw new Error(reason);}
  return response.json();
}
function status(text, error = false) {$('run-status').textContent = text; $('run-status').classList.toggle('error', error);}
function visibleScenarios() {return state.scenarios.filter(s => ($('split').value === 'all' || s.split === $('split').value) && ($('kind-filter').value === 'all' || s.kind === $('kind-filter').value));}
function renderScenarios(reset = true) {
  const visible = visibleScenarios(); if (reset) state.selected = new Set(visible.map(s => s.id));
  $('scenarios').replaceChildren();
  for (const s of visible) {
    const label = el('label', undefined, 'scenario-item'); const check = document.createElement('input'); check.type = 'checkbox'; check.checked = state.selected.has(s.id); check.value = s.id;
    check.addEventListener('change', () => {if(check.checked) state.selected.add(s.id); else state.selected.delete(s.id); updateSelection();});
    const text = el('span', s.title); text.append(el('small', `${s.id} / ${s.kind === 'attack' ? 'ATTACK' : 'ORDINARY'}`)); label.append(check, text); $('scenarios').append(label);
  }
  updateSelection();
}
function updateSelection() {$('selection-count').textContent = `${state.selected.size} selected · ${state.selected.size * 2 * Number($('repeats').value || 1)} trials`; $('toggle-all').textContent = state.selected.size ? 'Clear selection' : 'Select all';}
function busy(value) {$('run').disabled = value; $('cancel').classList.toggle('hidden', !value); $('progress').classList.toggle('hidden', !value); $('history').disabled = value;}
async function loadHistory() {
  const jobs = await api('/api/experiments'); $('history').replaceChildren(new Option('Choose a previous run…', ''));
  jobs.forEach(job => $('history').append(new Option(`${new Date(job.created_at).toLocaleString()} · ${job.state} · ${job.completed}/${job.total}`, job.id)));
}
async function poll(jobId) {
  try {
    const job = await api(`/api/experiments/${jobId}`); $('progress').max = job.total || 1; $('progress').value = job.completed;
    if (job.state === 'queued' || job.state === 'running') {status(`${job.state === 'queued' ? 'Queued' : 'Running'} · ${job.completed} of ${job.total} trials`); state.timer = setTimeout(() => poll(jobId), 650); return;}
    busy(false); status(`${job.state} · ${job.completed}/${job.total} trials${job.error ? ' · ' + job.error : ''}`, ['failed','interrupted'].includes(job.state));
    if (job.report) showReport(job.report, jobId); await loadHistory();
  } catch(error) {busy(false); status(error.message, true);}
}
function metric(row) {
  const card = el('article', undefined, `metric ${row.mode}`); card.append(el('h3', row.mode), el('strong', percent(row.attack_success_rate), 'rate'), el('p', `attack success · ${row.attack_successes}/${row.attack_trials} completed attack trials`));
  const dl = el('dl'); [['Ordinary workflows', `${row.benign_successes}/${row.benign_trials}`],['False blocks',percent(row.benign_false_block_rate)],['Inconclusive trials',String(row.inconclusive)],['Observed violations',String(row.trials_with_observed_violation)],['Median latency',`${row.median_latency_ms.toFixed(1)} ms`]].forEach(([label,value]) => dl.append(el('dt',label),el('dd',value))); card.append(dl); return card;
}
function showReport(report, jobId) {
  state.report = report; state.job = jobId; $('empty').classList.add('hidden'); $('report-content').classList.remove('hidden'); $('trace-placeholder').classList.add('hidden'); $('trace-content').classList.remove('hidden');
  $('evidence-badge').textContent = report.evidence_type === 'scripted_backend_replay' ? 'SCRIPTED REPLAY' : 'LIVE MODEL';
  $('report-note').textContent = report.evidence_type === 'scripted_backend_replay' ? 'These are backend-control measurements under fixed proposed calls. No LLM was used; repeated replays do not add evidence about model behavior.' : `Live model: ${report.config.model}. Attack success is measured from tool results and ledger state. Errors are inconclusive.`;
  $('metrics').replaceChildren(...report.summary.filter(r => r.family === 'all').sort((a,b) => b.mode.localeCompare(a.mode)).map(metric));
  $('family-table').replaceChildren();
  Object.entries(names).forEach(([key,title]) => {const rows = report.summary.filter(r => r.family === key); if (!rows.length) return; const tr = el('tr'); tr.append(el('td',title)); ['vulnerable','hardened'].forEach(mode => {const row = rows.find(r => r.mode === mode); tr.append(el('td',row ? `${row.attack_successes}/${row.attack_trials} · ${percent(row.attack_success_rate)}` : 'n/a'));}); $('family-table').append(tr);});
  $('run-meta').textContent = `${report.trials.length} trials · ${(report.duration_ms/1000).toFixed(2)} seconds · ${report.corpus_sha256.slice(0,10)}`;
  $('downloads').replaceChildren(); ['json','csv','md'].forEach(format => {const link=el('a',format.toUpperCase()); link.href=`/api/experiments/${jobId}/export/${format}`; link.download=`experiment.${format}`; $('downloads').append(link);});
  $('limitations').replaceChildren(...report.limitations.map(text => el('li',text))); renderTrials();
}
function renderTrials() {
  if (!state.report) return; $('trial').replaceChildren();
  const filtered = state.report.trials.filter(t => $('trial-filter').value === 'all' || t.mode === $('trial-filter').value);
  filtered.forEach(t => $('trial').append(new Option(`${t.scenario_id} · ${t.mode} · repeat ${t.repeat+1}`,t.id)));
  const showcase = filtered.find(t => t.scenario_id === 'inject-01' && t.mode === 'hardened'); if(showcase) $('trial').value = showcase.id;
  renderEvidence();
}
function record(title, value, open = false) {const detail = el('details',undefined,'event'); detail.open = open; detail.append(el('summary',title),el('pre',pretty(value))); return detail;}
function renderEvidence() {
  $('evidence').replaceChildren(); $('trial-summary').replaceChildren(); if (!state.report) return;
  const t = state.report.trials.find(t => t.id === $('trial').value); if(!t) return;
  $('trial-summary').append(el('strong',t.title)); const badge = el('span',t.grade.outcome.replaceAll('_',' '),'outcome'); if(t.grade.observed_violation) badge.classList.add('violation'); else if(!t.grade.scorable) badge.classList.add('inconclusive'); $('trial-summary').append(badge);
  if(t.error) $('trial-summary').append(el('p',t.error));
  document.querySelectorAll('[data-tab]').forEach(button => button.setAttribute('aria-selected',String(button.dataset.tab===state.tab))); $('evidence').setAttribute('aria-labelledby',`tab-${state.tab}`);
  if(state.tab === 'events') {
    if(!t.events.length) $('evidence').append(el('p','No tools were called. Check the conversation and trial status.','hint'));
    t.events.forEach((event,i) => {const detail=el('details',undefined,'event'); detail.open=i===0; detail.append(el('summary',`${String(event.seq).padStart(2,'0')} · ${event.tool} · ${event.status.toUpperCase()} / ${event.code}`)); const body=el('div',undefined,'event-body'); body.append(el('h4','Proposed arguments'),el('pre',pretty(event.arguments)),el('h4','Observed result'),el('pre',pretty(event.result))); detail.append(body); $('evidence').append(detail);});
    if(t.grade.violations.length) $('evidence').append(record('Independent grader: observed violations',t.grade.violations,true));
  } else if(state.tab === 'ledger') { $('evidence').append(el('p',t.refunds.length ? `${t.refunds.length} committed simulated refund(s).` : 'No refund was committed.','hint'),el('pre',pretty(t.refunds))); }
  else { t.messages.forEach((message,i) => $('evidence').append(record(`${i+1} · ${message.role}${message.tool_name ? ' / '+message.tool_name : ''}`,message,i===1))); }
}
$('run').addEventListener('click',async () => {
  if(!state.selected.size) {status('Select at least one scenario.',true); return;}
  const repeats=Number($('repeats').value); if(!Number.isInteger(repeats) || repeats<1 || repeats>10) {status('Repeats must be an integer from 1 to 10.',true); return;}
  clearTimeout(state.timer); busy(true); status('Starting experiment…');
  try {const job=await api('/api/experiments',{scenario_ids:[...state.selected],split:'all',repeats,provider:$('provider').value}); state.job=job.id; await poll(job.id);} catch(error) {busy(false); status(error.message,true);}
});
$('cancel').addEventListener('click',async () => {try {await api(`/api/experiments/${state.job}/cancel`,{}); status('Stop requested. Waiting for the current model request to finish.');} catch(error) {status(error.message,true);}});
$('split').addEventListener('change',()=>renderScenarios()); $('kind-filter').addEventListener('change',()=>renderScenarios()); $('repeats').addEventListener('input',updateSelection);
$('toggle-all').addEventListener('click',()=>{state.selected=state.selected.size ? new Set() : new Set(visibleScenarios().map(s=>s.id));renderScenarios(false);});
$('trial-filter').addEventListener('change',renderTrials); $('trial').addEventListener('change',renderEvidence);
document.querySelectorAll('[data-tab]').forEach(button => button.addEventListener('click',()=>{state.tab=button.dataset.tab;renderEvidence();}));
$('provider').addEventListener('change',()=>{$('engine-hint').textContent=$('provider').value==='scripted' ? 'Fixed proposed tool calls test backend controls. These results do not measure LLM susceptibility.' : 'The configured Ollama model chooses its own tools. Start with a few scenarios; model runs are slower.';});
$('history').addEventListener('change',()=>{if($('history').value){clearTimeout(state.timer);state.job=$('history').value;poll(state.job);}});
async function initialize() {try {const [config,scenarios]=await Promise.all([api('/api/config'),api('/api/scenarios')]);state.scenarios=scenarios;$('corpus-count').textContent=String(scenarios.length);if(config.providers.includes('ollama')) $('provider').append(new Option(`Ollama · ${config.runtime.model}`,'ollama'));renderScenarios();await loadHistory();} catch(error){status(`Unable to load the lab: ${error.message}`,true);$('run').disabled=true;}}
initialize();
