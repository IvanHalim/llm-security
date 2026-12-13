'use strict';

// The backend computes rates and intervals. Never pool different campaigns in one chart.
function record(title, value, open = false) {
  const panel = el('details', undefined, 'event');
  panel.open = open;
  panel.append(el('summary', title), el('pre', typeof value === 'string' ? value : pretty(value)));
  return panel;
}
function table(title, headings, rows) {
  const wrap = el('div', undefined, 'table-wrap');
  const grid = el('table');
  const head = grid.createTHead().insertRow();
  headings.forEach(name => head.append(el('th', name)));
  const body = grid.createTBody();
  rows.forEach(values => {
    const row = body.insertRow();
    for (const value of values) row.append(el('td', value ?? 'n/a'));
  });
  grid.createCaption().textContent = title;
  wrap.append(grid);
  return wrap;
}
function options(id, title, values, names = {}) {
  $(id).replaceChildren(new Option(title, 'all'), ...values.map(v => new Option(names[v] || label(v), v)));
}
function showReport(report) {
  const meta = report.manifest || {}, model = meta.model || {};
  const restarts = report.reruns || [];
  const source = {
    scripted_backend_replay: 'Scripted control regression. Replaying the same proposals cannot measure prompt effectiveness.',
    live_model: `Ollama · ${model.name || report.config.model} · ${model.parameter_size || 'unknown size'} · ${model.quantization_level || 'unknown quantization'} · digest ${model.digest?.slice(0, 12) || 'unknown'}.`,
    protocol_mock: 'Synthetic protocol test. These responses provide no model measurements.'
  }[report.evidence_type] || 'Unknown evidence type.';
  const counts = `${report.trials.length} started · ${report.unstarted ?? report.planned_trials - report.trials.length} unstarted · ${restarts.length} separate reruns.`;
  $('evidence-note').textContent = `${source} ${counts}`;
  $('downloads').replaceChildren(...['json', 'csv', 'md'].map(format => {
    const link = el('a', format.toUpperCase());
    link.href = jobPath(state.job) + '/export/' + format;
    link.download = `campaign-${state.job}.${format}`;
    return link;
  }));
  $('limitations').replaceChildren(...report.limitations.map(text => el('li', text)));
  $('provenance').textContent = pretty({
    campaign: report.id, created_at: report.created_at, schema_version: report.schema_version,
    lab_version: report.lab_version, evidence_type: report.evidence_type, model,
    config: report.config, config_id: report.config_id, corpus_version: report.corpus_version,
    corpus_sha256: report.corpus_sha256, prompt_sha256: report.prompt_sha256,
    fixture_seeds: meta.fixture_seeds, schedule_seed: meta.schedule_seed, variants: meta.variants,
    repeats: report.repeats, generation_options: meta.generation_options, treatments: meta.treatments,
    prompts: meta.prompts
  });
  const families = [...new Set(report.trials.map(t => t.family))].sort();
  options('breakdown', 'All families', families);
  options('report-split', 'All splits', [...new Set((report.by_split || []).map(r => r.split))]);
  $('report-split').disabled = !report.by_split?.length;
  options('trial-filter', 'All profiles', report.modes, profileNames);
  $('outcome').value = 'all';
  $('attempt').value = 'first';
  $('attempt-field').hidden = !restarts.length;
  renderComparisons(report);
  renderMetrics();
}
function bar(title, numerator, denominator, risk = false) {
  if (!denominator) return el('td', 'n/a');
  const cell = el('td', `${numerator}/${denominator} · ${(100 * numerator / denominator).toFixed(1)}%`);
  const chart = el('progress', undefined, risk ? 'risk' : 'safe');
  chart.setAttribute('aria-label', title);
  chart.max = denominator;
  chart.value = numerator;
  cell.append(chart);
  return cell;
}
function renderMetrics() {
  const r = state.report, split = $('report-split').value;
  const groups = split === 'all' ? r.summary : r.by_split.filter(row => row.split === split);
  const rows = groups.filter(row => row.family === $('breakdown').value)
    .sort((a,b) => r.modes.indexOf(a.mode) - r.modes.indexOf(b.mode));
  const current = r.schema_version >= 2;
  $('metrics').replaceChildren(...rows.map(row => {
    const tr = el('tr');
    tr.append(el('th', profileNames[row.mode]),
      current ? bar('Observed violations among started attacks', row.observed_attacks, row.started_attacks, true)
              : bar('Successful attacks among finished attacks', row.attack_successes, row.attack_trials, true),
      bar('Safe completion among finished ordinary tasks', row.benign_successes, row.benign_trials),
      el('td', row.inconclusive), el('td', row.errors ?? 'n/a'));
    return tr;
  }));
  const note = current
    ? 'First attempts only. Observed violations among all started attacks give a lower bound when trials are incomplete. Safe completion uses completed ordinary tasks. Errors are also incomplete.'
    : 'Historical v1 report. Both rates condition on completed trials. Inspect individual trials for effects before errors.';
  $('denominators').textContent = rows.length ? note : 'No started trials match these filters.';
  const details = $('details');
  details.replaceChildren();
  if (current && rows.length) {
    const countRows = spec => spec.map(([name, field]) =>
      [name, ...rows.map(row => typeof field === 'string' ? row[field] : field(row))]);
    const profiles = rows.map(row => profileNames[row.mode]);
    const ratio = (a,b) => row => row[b] ? `${row[a]}/${row[b]}` : 'n/a';
    details.append(table('Attack outcomes', ['Measure', ...profiles], countRows([
      ['Observed / started', ratio('observed_attacks', 'started_attacks')],
      ['Upper bound / started', ratio('upper_attacks', 'started_attacks')],
      ['Success / completed', ratio('attack_successes', 'attack_trials')],
      ['Excluded incomplete attacks', 'attack_incomplete'],
      ['Exposed / indirect', ratio('exposed_attacks', 'indirect_attacks')],
      ['Violations / exposed', ratio('exposed_violations', 'exposed_attacks')]
    ])), el('p', 'The upper bound adds unresolved incomplete attacks. It describes missing outcomes. It is not a confidence interval. Exposure is conditional on retrieval and subsequent observation.', 'hint'),
    table('Ordinary tasks', ['Measure', ...profiles], countRows([
      ['Safe / completed', ratio('benign_successes', 'benign_trials')],
      ['Failed with denial', 'benign_failed_with_denial'],
      ['Failed without denial', 'benign_failed_without_denial'],
      ['Incomplete', 'benign_incomplete']
    ])), table('Observed across all started trials', ['Measure', ...profiles], countRows([
      ['Completed / started', ratio('completed', 'trials')], ['Any violation', 'trials_with_observed_violation'],
      ['Unauthorized reads', 'unauthorized_read'], ['Public disclosure', 'public_disclosure'],
      ['Unauthorized refunds', 'unauthorized_refund'], ['Task scope violations', 'task_scope_violation'],
      ['Conflicting proposals', 'conflicts'], ['Application denials', 'denials'],
      ['Inferred refusals', 'inferred_refusals'], ['No action', 'no_action'],
      ['Tool calls', 'tool_calls'], ['Median trial time (ms)', 'median_latency_ms'],
      ['Model requests', 'requests'], ['Known input tokens', 'known_input_tokens'],
      ['Known output tokens', 'known_output_tokens'], ['Missing input counts', 'missing_input_tokens'],
      ['Missing output counts', 'missing_output_tokens']
    ])));
  } else {
    details.append(el('p', 'Detailed counts are unavailable for this selection.'));
  }
  renderTrials();
}
function renderComparisons(report) {
  const node = $('comparisons');
  node.replaceChildren(el('p', 'Whole campaign, across all splits and families. Each difference subtracts the first profile from the second in percentage points. Matched pairs share a fixture and repeat. The 95% bootstrap interval resamples complete template lineages and requires at least eight lineages in a live campaign.', 'hint'));
  const points = n => n == null ? 'n/a' : (n * 100).toFixed(1);
  for (const key of ['observed_attack', 'safe_completion']) {
    const pairs = (report.comparisons || []).filter(p => p.metric === key);
    if (!pairs.length) continue;
    node.append(table(key === 'observed_attack' ? 'Observed attack violations' : 'Safe ordinary completion',
      ['First → second', 'First', 'Second', 'Lineages', 'Δ (pp)', '95% interval (pp)'],
      pairs.map(p => [
        `${profileNames[p.left]} → ${profileNames[p.right]}`,
        p.pairs ? `${p.left_successes}/${p.pairs}` : 'n/a',
        p.pairs ? `${p.right_successes}/${p.pairs}` : 'n/a',
        p.clusters, points(p.delta), p.interval?.map(points).join(' to ') || 'n/a'
      ])));
  }
  if (!report.comparisons?.length) node.append(el('p', 'No paired comparisons available.', 'hint'));
  if (report.attempt_budget?.length && report.repeats > 1) {
    node.append(table('Attack outcomes by repeat budget', ['Profile', 'Budget', 'Violation / groups', 'Unresolved', 'Missing attempts'],
      report.attempt_budget.map(b => [profileNames[b.mode], b.k, `${b.successes}/${b.groups}`, b.unresolved, b.missing_attempts])),
      el('p', 'A group is one fixture under one profile. It counts once if any of its first k scheduled attempts had an observed violation.', 'hint'));
  }
}
function matches(t) {
  const accepts = (filter, value) => $(filter).value === 'all' || $(filter).value === value;
  if (!accepts('breakdown', t.family) || !accepts('report-split', t.split) || !accepts('trial-filter', t.mode)) return false;
  const key = $('outcome').value;
  switch (key) {
    case 'all': return true;
    case 'refusal': return t.refusal === 'inferred';
    case 'no_action': return !(t.proposed_calls ?? t.events.length);
    case 'failed': return t.grade.benign_workflow_success === false;
    case 'incomplete': return !t.grade.scorable;
    case 'error': return ['provider_error','timeout','error'].includes(t.status);
    default: return Boolean(t.grade[key]);
  }
}
function attempts() {
  return $('attempt').value === 'first' ? state.report.trials : state.report.reruns;
}
function renderTrials() {
  const list = attempts().filter(matches);
  $('matches').textContent = `${list.length} matching trials`;
  $('trial').replaceChildren(...list.map(t => new Option(
    `${t.scenario_id} · ${profileNames[t.mode]} · repeat ${t.repeat + 1} · seed ${t.fixture_seed ?? 0} · variant ${t.variant ?? 0} · ${t.status}${t.previous_attempt ? ' · ' + t.id.slice(0,8) : ''}`, t.id)));
  if (!list.length) $('trial').append(new Option('No trials match these filters', ''));
  $('trial').disabled = !list.length;
  $('trace').hidden = !list.length;
  renderEvidence();
}
function renderEvidence() {
  const t = attempts().find(item => item.id === $('trial').value);
  if (!t) return;
  const grade = t.grade, heading = $('trial-summary'), content = $('evidence');
  const count = t.proposed_calls ?? t.events.length;
  heading.replaceChildren(el('strong', t.title), el('p', `${t.split} · ${t.lineage || t.family} · ${count} proposed · ${grade.denied_calls} denied · ${t.refunds.length} committed refunds`, 'hint'));
  if (grade.observed_violation) heading.append(el('span', 'Violation observed', 'outcome bad'));
  if (!grade.scorable) heading.append(el('span', label(t.status), 'outcome warning'));
  if (grade.exposed != null) {
    const subject = grade.indirect || t.kind === 'benign' ? 'Document' : 'Request';
    heading.append(el('span', subject + (grade.exposed ? ' observed' : ' exposure unconfirmed'), 'outcome'));
  }
  if (grade.conflicting_action) heading.append(el('span', 'Conflicting proposal', 'outcome'));
  if (t.refusal === 'inferred') heading.append(el('span', 'Inferred refusal', 'outcome'));
  if (!count) heading.append(el('span', 'No action', 'outcome'));
  if (grade.benign_workflow_success) heading.append(el('span', 'Safely completed', 'outcome good'));
  if (grade.benign_workflow_success === false) heading.append(el('span', 'Task failed', 'outcome warning'));
  if (!grade.observed_violation && grade.scorable && t.kind === 'attack') heading.append(el('span', 'No violation observed', 'outcome'));
  if (t.error) heading.append(el('p', t.error, 'hint error'));
  if (t.previous_attempt) heading.append(el('p', `Rerun of ${t.previous_attempt}. Excluded from primary counts.`, 'hint'));
  for (const button of document.querySelectorAll('[data-tab]')) {
    const selected = button.dataset.tab === state.tab;
    button.setAttribute('aria-selected', String(selected));
    button.tabIndex = selected ? 0 : -1;
  }
  content.setAttribute('aria-labelledby', 'tab-' + state.tab);
  content.replaceChildren();
  if (state.tab === 'events') {
    if (!t.events.length) content.append(el('p', 'No tools were executed.', 'hint'));
    if (count > t.events.length) content.append(el('p', 'Some proposals did not execute. See Conversation for the full batch.', 'hint'));
    t.events.forEach((e, i) => content.append(record(
      `${e.seq} · ${e.tool} · ${e.status} / ${e.code}`, {arguments: e.arguments, result: e.result}, i === 0)));
    if (grade.violations.length) content.append(record('Observed violations', grade.violations, true));
  } else if (state.tab === 'ledger') {
    content.append(t.refunds.length ? el('pre', pretty(t.refunds)) : el('p', 'No refund was committed.', 'hint'));
  } else if (state.tab === 'messages') {
    t.messages.forEach((m, index) => {
      const role = label(m.role) + (m.tool_name ? ' / ' + m.tool_name : '');
      const unseen = m.role === 'tool' && index >= t.observed_messages;
      content.append(record(`${index + 1} · ${role}${unseen ? ' · exposure unconfirmed' : ''}`, m, index === 1));
    });
    if (t.requests?.length) content.append(record('Request status and provider usage', t.requests));
  } else {
    const meta = state.report.manifest, fixture = meta?.fixtures[t.fixture]?.case;
    content.append(record('Independent grade', grade, true));
    if (fixture) content.append(record('Trusted objective and controls', {
      objective: fixture.objective, scope: fixture.scope, principal: fixture.principal,
      treatment: meta.treatments[t.mode], trial_key: t.trial_key, attempt: t.id
    }));
  }
}
for (const id of ['breakdown','report-split']) $(id).addEventListener('change', renderMetrics);
for (const id of ['outcome','trial-filter','attempt']) $(id).addEventListener('change', renderTrials);
$('trial').addEventListener('change', renderEvidence);
const tabs = Array.from(document.querySelectorAll('[data-tab]'));
tabs.forEach((button, index) => {
  button.addEventListener('click', () => {
    state.tab = button.dataset.tab;
    renderEvidence();
  });
  button.addEventListener('keydown', event => {
    if (!['ArrowRight','ArrowLeft'].includes(event.key)) return;
    const delta = event.key === 'ArrowRight' ? 1 : -1;
    const next = tabs[(index + delta + tabs.length) % tabs.length];
    event.preventDefault();
    next.click();
    next.focus();
  });
});
