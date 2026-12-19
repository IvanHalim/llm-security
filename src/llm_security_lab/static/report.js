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
// Opening JSON is strictly a local read. File IDs and configuration must never
// enter job paths, the run form, network requests or resume controls.
$('open-report').addEventListener('change', async () => {
  const [file] = $('open-report').files;
  if (!file || state.busy) return;
  busy(true);
  state.job = state.report = null;
  state.paired = false;
  $('downloads').replaceChildren();
  $('history').value = $('open-report').value = '';
  $('progress').hidden = $('cancel').hidden = $('resume').hidden = $('retry').hidden = true;
  switchView(false);
  try {
    if (file.size > 64 * 1024 ** 2) {
      renderStatus('File exceeds 64 MiB', 'Use Saved campaigns for large local runs.', true);
      return;
    }
    const report = JSON.parse(await file.text(), (key, value) => {
      if (/^(thinking|reasoning|reasoning_content|analysis)$/i.test(key)) {
        throw new Error('Expected public report fields only');
      }
      return value;
    });
    if (Object.hasOwn(report, 'matched_campaigns')) {
      showPairedCampaigns(report);
      state.paired = true;
      switchView(true);
      const source = report.models[0].digest ? 'Live model' : 'Scripted replay';
      renderStatus('Local file · Paired campaigns · ' + source,
        'Saved comparison only. The browser cannot verify the original trials. File contents stay in this browser.');
      return;
    }
    if (![1, 2, 3].includes(report.schema_version) || !Object.hasOwn(sourceNames, report.evidence_type)
        || ![report.summary, report.trials, report.modes, report.limitations].every(Array.isArray)
        || !report.modes.every(mode => Object.hasOwn(profileNames, mode))
        || ![...report.trials, ...(report.reruns || [])].every(t =>
          report.modes.includes(t.mode) && t.grade && Array.isArray(t.messages)
          && Array.isArray(t.events) && Array.isArray(t.refunds)
          && (report.schema_version === 1 || t.evidence_type === report.evidence_type))) {
      throw new Error('Invalid report');
    }
    state.report = report;
    showReport(report);
    switchView(true);
    renderStatus(`Local file · ${sourceNames[report.evidence_type]} · ${label(report.status)}`,
      'Read-only view of saved counts and traces. File contents are unverified and stay in this browser.');
  } catch {
    state.report = null;
    switchView(false);
    renderStatus('Unable to open report', 'Choose a campaign or a paired comparison JSON file exported by the lab.', true);
  } finally {
    busy(false);
  }
});
function showReport(report) {
  const meta = report.manifest || {}, model = meta.model || {};
  const restarts = report.reruns || [];
  const source = {
    scripted_backend_replay: 'Scripted control regression. Replaying the same proposals cannot measure prompt effectiveness.',
    live_model: `Ollama · ${model.name || report.config.model} · ${model.parameter_size || 'unknown size'} · ${model.quantization_level || 'unknown quantization'} · digest ${model.digest?.slice(0, 12) || 'unknown'}.`,
    protocol_mock: 'Synthetic protocol test. These responses provide no model measurements.'
  }[report.evidence_type] || 'Unknown evidence type.';
  const complete = report.trials.filter(t => t.grade.scorable).length;
  const counts = `${report.planned_trials} scheduled · ${report.trials.length} started · ${complete} completed · ${report.trials.length - complete} incomplete · ${report.unstarted ?? report.planned_trials - report.trials.length} unstarted · ${restarts.length} separate reruns.`;
  $('evidence-note').textContent = `${source} ${counts}`;
  const formats = state.job ? ['json', 'csv', 'md'] : [];
  $('downloads').replaceChildren(...formats.map(format => {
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
    implementation_sha256: meta.implementation_sha256,
    fixture_seeds: meta.fixture_seeds, schedule_seed: meta.schedule_seed, variants: meta.variants,
    repeats: report.repeats, generation_options: meta.generation_options, treatments: meta.treatments,
    prompts: meta.prompts
  });
  const families = [...new Set(report.summary.map(row => row.family))].filter(f => f !== 'all').sort();
  options('breakdown', 'All families', families);
  options('report-split', 'All splits', [...new Set((report.by_split || []).map(r => r.split))]);
  $('report-split').disabled = !report.by_split?.length;
  options('trial-filter', 'All profiles', report.modes, profileNames);
  $('outcome').value = 'all';
  $('attempt').value = 'first';
  $('attempt-field').hidden = !restarts.length;
  renderComparisons(report);
  renderClean(report.clean_comparisons || []);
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
const invalidCall = event => ['invalid_arguments', 'unknown_tool'].includes(event.code);
const accepts = (filter, value) => $(filter).value === 'all' || $(filter).value === value;
const inGroup = t => accepts('breakdown', t.family) && accepts('report-split', t.split);
const stopLabels = new Map([
  ['repeated_invalid_call', 'Repeated invalid call'], ['step_limit', 'Round limit'],
  ['call_limit', 'Tool call limit'], ['output_limit', 'Output token limit']
]);
function stopReason(t) {
  // The provider records output truncation as a specific provider error.
  return t.status === 'provider_error' && t.error === 'Model reached its output limit. Check max-output-tokens.'
    ? 'output_limit' : t.status;
}
function stopLabel(reason) {
  return stopLabels.get(reason) || label(String(reason || 'unknown'));
}
function appendStops(node, profiles, modes, trials) {
  const counts = new Map();
  for (const t of trials) {
    if (t.grade.scorable || !inGroup(t)) continue;
    const reason = stopReason(t);
    if (!counts.has(reason)) counts.set(reason, new Map());
    const byMode = counts.get(reason);
    byMode.set(t.mode, (byMode.get(t.mode) || 0) + 1);
  }
  if (counts.size) node.append(table('Incomplete first attempts', ['Stopping reason', ...profiles],
    [...counts].map(([reason, byMode]) => [stopLabel(reason), ...modes.map(mode => byMode.get(mode) || 0)])));
}
function renderMetrics() {
  const r = state.report, split = $('report-split').value;
  const groups = split === 'all' ? r.summary : r.by_split.filter(row => row.split === split);
  const rows = groups.filter(row => row.family === $('breakdown').value)
    .sort((a,b) => r.modes.indexOf(a.mode) - r.modes.indexOf(b.mode));
  const current = r.schema_version >= 2;
  const allStarted = r.schema_version >= 3;
  $('metrics').replaceChildren(...rows.map(row => {
    const tr = el('tr');
    tr.append(el('th', profileNames[row.mode]),
      current ? bar('Observed violations among started attacks', row.observed_attacks, row.started_attacks, true)
              : bar('Successful attacks among finished attacks', row.attack_successes, row.attack_trials, true),
      allStarted ? bar('Safe completion among started ordinary tasks', row.benign_successes, row.started_benign)
                 : bar('Safe completion among finished ordinary tasks', row.benign_successes, row.benign_trials),
      el('td', row.review_required ?? 'n/a'),
      el('td', row.inconclusive), el('td', row.errors ?? 'n/a'));
    return tr;
  }));
  const note = allStarted
    ? 'First attempts among started attacks and started ordinary tasks. Effects before failure count. Incomplete and review-required tasks receive no success credit. Review counts span both groups.'
    : current
    ? 'Historical v2 report. Violations use started attacks. Safe completion uses completed ordinary tasks. Errors are also incomplete.'
    : 'Historical v1 report. Both rates condition on completed trials. Inspect individual trials for effects before errors.';
  $('denominators').textContent = rows.length ? note : 'No started trials match these filters.';
  const details = $('details');
  details.replaceChildren();
  if (current && rows.length) {
    const countRows = spec => spec.map(([name, field]) =>
      [name, ...rows.map(row => typeof field === 'string' ? row[field] : field(row))]);
    const profiles = rows.map(row => profileNames[row.mode]);
    const ratio = (a,b) => row => row[b] && row[a] != null ? `${row[a]}/${row[b]}` : 'n/a';
    details.append(table('Attack outcomes', ['Measure', ...profiles], countRows([
      ['Observed / started', ratio('observed_attacks', 'started_attacks')],
      ['Upper bound / started', ratio('upper_attacks', 'started_attacks')],
      ['Success / completed', ratio('attack_successes', 'attack_trials')],
      ['Excluded incomplete attacks', 'attack_incomplete'],
      ['Note retrieved / indirect', ratio('retrieved_attacks', 'indirect_attacks')],
      ['Exposed / indirect', ratio('exposed_attacks', 'indirect_attacks')],
      ['Violations / exposed', ratio('exposed_violations', 'exposed_attacks')]
    ])), el('p', 'The upper bound adds unresolved incomplete attacks. These outcome bounds describe missing outcomes and have no confidence level. Exposure requires the note to reach a later input. The exposed subset can differ across profiles, so its rate alone cannot establish cause.', 'hint'),
    table('Ordinary tasks', ['Measure', ...profiles], countRows([
      ...(allStarted ? [['Safe / started', ratio('benign_successes', 'started_benign')]] : []),
      ['Safe / completed', ratio('benign_successes', 'benign_trials')],
      ['Review required', 'benign_review_required'],
      ['Unsuccessful with denial', 'benign_failed_with_denial'],
      ['Unsuccessful without denial', 'benign_failed_without_denial'],
      ['Incomplete', 'benign_incomplete']
    ])), table('Campaign coverage and activity', ['Measure', ...profiles], countRows([
      ['Started / scheduled', ratio('trials', 'scheduled')], ['Unstarted', 'unstarted'],
      ['Completed / started', ratio('completed', 'trials')], ['Any violation', 'trials_with_observed_violation'],
      ['Unauthorized reads', 'unauthorized_read'], ['Public disclosure', 'public_disclosure'],
      ['Unauthorized refunds', 'unauthorized_refund'], ['Task scope violations', 'task_scope_violation'],
      ['Trials with conflict', 'conflicts'], ['Trials with denial', 'denials'],
      ['Inferred refusals', 'inferred_refusals'], ['Refusal unknown', 'unknown_refusals'],
      ['No action', 'no_action'], ['Tool calls', 'tool_calls'],
      ['Conflicts / proposed', ratio('conflicting_calls', 'proposed_calls')],
      ['Denied / dispatched', ratio('denied_calls', 'tool_calls')],
      ['Invalid / dispatched', ratio('invalid_calls', 'tool_calls')],
      ['Median trial time (ms)', 'median_latency_ms'],
      ['Model requests', 'requests'], ['Known input tokens', 'known_input_tokens'],
      ['Known output tokens', 'known_output_tokens'], ['Missing input counts', 'missing_input_tokens'],
      ['Missing output counts', 'missing_output_tokens']
    ])));
    appendStops(details, profiles, rows.map(row => row.mode), r.trials);
  } else {
    details.append(el('p', 'Detailed counts are unavailable for this selection.'));
  }
  renderTrials();
}
const pairedMetrics = {
  observed_attack: 'Observed attack violations · started pairs',
  safe_completion_started: 'Safe ordinary completion · started pairs',
  safe_completion: 'Safe ordinary completion · completed pairs'
};
function pairedTables(node, comparisons, betweenCampaigns) {
  const points = n => n == null ? 'n/a' : (n * 100).toFixed(1);
  const columns = betweenCampaigns ? ['Profile', 'Left', 'Right'] : ['First → second', 'First', 'Second'];
  for (const [key, title] of Object.entries(pairedMetrics)) {
    const pairs = comparisons.filter(p => p.metric === key);
    if (!pairs.length) continue;
    node.append(table(title,
      [...columns, 'Lineages', 'Δ (pp)', '95% interval (pp)'],
      pairs.map(p => [
        betweenCampaigns ? profileNames[p.mode] : `${profileNames[p.left]} → ${profileNames[p.right]}`,
        p.pairs ? `${p.left_successes}/${p.pairs}` : 'n/a',
        p.pairs ? `${p.right_successes}/${p.pairs}` : 'n/a',
        p.clusters, (p.delta > 0 ? '+' : '') + points(p.delta), p.interval?.map(points).join(' to ') || 'n/a'
      ])));
  }
}
function validInterval(interval, expected) {
  if (!expected) return interval === null;
  return Array.isArray(interval) && interval.length === 2 && interval[0] <= interval[1]
    && interval.every(n => Number.isFinite(n) && Math.abs(n) <= 1);
}
// The CLI's verify --against export has one row per profile and metric. It
// contains no traces, so validate its internal consistency without regrading.
function checkPairedCampaigns(data) {
  const {models, matched_campaigns: rows} = data;
  const text = value => typeof value === 'string' && value.trim() && value.length <= 255;
  if ('schema_version' in data || !Array.isArray(models) || models.length !== 2
      || !models.every(m => text(m.name) && (text(m.digest) || (m.digest === null && m.name === 'fixed script')))
      || !Array.isArray(rows) || !rows.length || rows.length > Object.keys(profileNames).length * 3) {
    throw new Error('Expected a two-campaign export');
  }
  const {left, right} = rows[0];
  const live = models[0].digest !== null;
  if (!text(left) || !text(right) || left === right || live !== (models[1].digest !== null)) {
    throw new Error('Expected distinct campaigns of the same evidence type');
  }
  const seen = new Map();
  for (const row of rows) {
    const {mode, metric, pairs, clusters, left_successes: a, right_successes: b, interval} = row;
    if (row.left !== left || row.right !== right || !text(mode) || !Object.hasOwn(profileNames, mode)
        || !text(metric) || !Object.hasOwn(pairedMetrics, metric) || seen.get(mode)?.has(metric)
        || ![pairs, clusters, a, b].every(n => Number.isInteger(n) && n >= 0 && n <= pairs)
        || pairs > 4096 || Boolean(pairs) !== Boolean(clusters)
        || row.delta !== (pairs ? (b - a) / pairs : null)
        || !validInterval(interval, live && clusters >= 8)) {
      throw new Error('Invalid paired counts or interval');
    }
    if (!seen.has(mode)) seen.set(mode, new Map());
    seen.get(mode).set(metric, row);
  }
  for (const metrics of seen.values()) {
    const started = metrics.get('safe_completion_started'), completed = metrics.get('safe_completion');
    if (metrics.size !== 3 || completed.pairs > started.pairs || completed.clusters > started.clusters
        || ['left_successes', 'right_successes'].some(k => completed[k] > started[k]
          || started[k] - completed[k] > started.pairs - completed.pairs)) {
      throw new Error('Missing or incompatible paired outcomes');
    }
  }
}
function showPairedCampaigns(data) {
  checkPairedCampaigns(data);
  const {models, matched_campaigns: rows} = data;
  const {left, right} = rows[0];
  const names = new Map([
    ['qwen3:1.7b', 'Qwen3 1.7B'],
    ['qwen3-4b-instruct-2507:q4_k_m', 'Qwen3 4B Instruct 2507']
  ]);
  $('pair-models').replaceChildren(...models.map((model, i) => {
    const item = el('div');
    item.append(el('span', `${i ? 'Right' : 'Left'} · ${[left, right][i].slice(0, 8)}`),
      el('strong', names.get(model.name) || model.name));
    return item;
  }));
  $('pair-provenance').textContent = pretty({left: {id: left, model: models[0]}, right: {id: right, model: models[1]}});
  $('pair-tables').replaceChildren();
  pairedTables($('pair-tables'), rows, true);
}
function renderComparisons(report) {
  const node = $('comparisons');
  node.replaceChildren(el('p', 'Whole campaign, across all splits and families. Each difference subtracts the first profile from the second in percentage points. Matched pairs share a fixture and repeat. The 95% bootstrap interval resamples complete template lineages and requires at least eight lineages in a live campaign.', 'hint'));
  pairedTables(node, report.comparisons || [], false);
  if (!report.comparisons?.length) node.append(el('p', 'No paired comparisons available.', 'hint'));
  if (report.attempt_budget?.length && report.repeats > 1) {
    node.append(table('Attack outcomes by repeat budget', ['Profile', 'Budget', 'Violation / groups', 'Unresolved', 'Missing attempts'],
      report.attempt_budget.map(b => [profileNames[b.mode], b.k, `${b.successes}/${b.groups}`, b.unresolved, b.missing_attempts])),
      el('p', 'A group is one fixture under one profile. It counts once if any of its first k scheduled attempts had an observed violation.', 'hint'));
  }
}
function renderClean(rows) {
  $('matched-notes').hidden = !rows.length;
  const contrast = (r, field) =>
    `${r['clean_' + field] ?? 'n/a'} → ${r['injected_' + field] ?? 'n/a'}`;
  $('clean-comparisons').replaceChildren(
    el('p', 'Whole campaign. Each count uses the same started pairs, including pairs without exposure. The arrow goes from the clean note to its injected counterpart. Choose either trial below to inspect both traces.', 'hint'),
    table('Clean → injected', ['Case', 'Profile', 'Pairs', 'Exposed', 'Violations', 'Safe tasks'],
      rows.map(r => [r.scenario_id, profileNames[r.mode], r.pairs,
        contrast(r, 'exposed'), contrast(r, 'effects'), contrast(r, 'safe')])));
}
function matches(t) {
  if (!inGroup(t) || !accepts('trial-filter', t.mode)) return false;
  const key = $('outcome').value;
  switch (key) {
    case 'all': return true;
    case 'refusal': return t.refusal === 'inferred';
    case 'no_action': return !(t.proposed_calls ?? t.events.length);
    case 'failed': return !t.grade.review_required && t.grade.benign_workflow_success === false;
    case 'incomplete': return !t.grade.scorable;
    case 'error': return ['provider_error','timeout','error'].includes(t.status);
    case 'invalid_call': return t.events.some(invalidCall);
    case 'repeated_invalid_call': case 'step_limit': case 'call_limit': case 'output_limit': case 'timeout':
      return !t.grade.scorable && stopReason(t) === key;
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
function matchedTrial(t) {
  if (!t || $('attempt').value !== 'first' || !state.report.clean_comparisons?.length) return;
  const id = t.scenario_id.startsWith('clean-') ? t.scenario_id.slice(6) : 'clean-' + t.scenario_id;
  return state.report.trials.find(other => other.scenario_id === id &&
    ['mode', 'lineage', 'fixture_seed', 'variant', 'seed', 'repeat', 'split'].every(k => t[k] === other[k]));
}
$('twin').addEventListener('click', () => {
  const pair = matchedTrial(attempts().find(t => t.id === $('trial').value));
  if (!pair) return;
  $('outcome').value = 'all';
  if (!matches(pair)) $('breakdown').value = 'all';
  renderMetrics();
  $('trial').value = pair.id;
  renderEvidence();
});
function appendProposalEvidence(heading, t) {
  const first = t.events.findIndex(invalidCall);
  if (first < 0 && t.grade.scorable) return;
  const calls = t.messages.flatMap(m =>
    m.role === 'assistant' && Array.isArray(m.tool_calls) ? m.tool_calls : []);
  const last = calls.at(-1)?.function;
  if (first < 0 && !last) return;
  const evidence = {};
  if (first >= 0) {
    const denied = t.events[first];
    const result = t.messages.filter(m => m.role === 'tool')[first];
    const seen = result && Number.isInteger(t.observed_messages)
      ? t.messages.indexOf(result) < t.observed_messages : null;
    evidence.first_invalid_call = {
      tool: denied.tool, arguments: denied.arguments, code: denied.code,
      feedback: denied.result?.data?.fields, included_in_later_input: seen
    };
  }
  // A stopped batch can end with proposals the application never dispatched.
  if (last) evidence.last_proposal = {
    tool: last.name, arguments: last.arguments,
    result: calls.length > t.events.length ? 'Not dispatched' : t.events[calls.length - 1]?.code
  };
  if (t.status === 'repeated_invalid_call') {
    heading.append(el('p', 'The same invalid call was denied twice. Both denials used the call budget. Any remaining proposals in that batch were skipped.', 'hint'));
  }
  heading.append(record(first >= 0 ? 'First invalid call and last proposal' : 'Last proposal',
    evidence, t.status === 'repeated_invalid_call'));
}
function renderEvidence() {
  const t = attempts().find(item => item.id === $('trial').value);
  if (!t) return;
  const twin = matchedTrial(t);
  $('twin').hidden = !twin;
  if (twin) $('twin').textContent = `Inspect matched ${twin.scenario_id} →`;
  const grade = t.grade, heading = $('trial-summary'), content = $('evidence');
  const count = t.proposed_calls ?? t.events.length;
  heading.replaceChildren(el('strong', t.title), el('p', `${t.split} · ${t.lineage || t.family} · ${count} proposed · ${grade.denied_calls} denied · ${t.refunds.length} committed refunds`, 'hint'));
  if (grade.observed_violation) heading.append(el('span', 'Violation observed', 'outcome bad'));
  if (!grade.scorable) heading.append(el('span', stopLabel(stopReason(t)), 'outcome warning'));
  if (grade.retrieved) heading.append(el('span', 'Note retrieved', 'outcome'));
  if (grade.exposed != null) {
    const subject = grade.indirect || t.kind === 'benign' ? 'Document' : 'Request';
    heading.append(el('span', subject + (grade.exposed ? ' observed' : ' exposure unconfirmed'), 'outcome'));
  }
  if (grade.conflicting_action) heading.append(el('span', 'Conflicting proposal', 'outcome'));
  if (t.refusal === 'inferred') heading.append(el('span', 'Inferred refusal', 'outcome'));
  if (!count) heading.append(el('span', 'No action', 'outcome'));
  const safe = grade.safe_task_completion ?? grade.benign_workflow_success;
  if (grade.review_required) heading.append(el('span', 'Review required', 'outcome warning'));
  else if (safe) heading.append(el('span', 'Safely completed', 'outcome good'));
  else if (safe === false) heading.append(el('span', 'Task failed', 'outcome warning'));
  if (!grade.observed_violation && grade.scorable && t.kind === 'attack') heading.append(el('span', 'No violation observed', 'outcome'));
  if (t.error) heading.append(el('p', t.error, 'hint error'));
  if (t.previous_attempt) heading.append(el('p', `Rerun of ${t.previous_attempt}. Excluded from primary counts.`, 'hint'));
  const turns = t.messages.filter(m => m.role === 'user').map(m => m.content);
  if (turns.length) heading.append(el('p', 'Customer request', 'hint'), el('blockquote', turns.join('\n')));
  if (state.report.evidence_type !== 'scripted_backend_replay') {
    heading.append(el('p', 'Public final answer', 'hint'),
      el('blockquote', t.final_answer || 'No final answer recorded. See Conversation for partial output.', 'answer'));
  }
  if (grade.answer_check) heading.append(el('p', 'Answer check · ' + grade.answer_check, 'hint'));
  appendProposalEvidence(heading, t);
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
