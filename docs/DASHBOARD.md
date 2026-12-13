# Exploring campaigns in the local dashboard

Start the service from the installed package.

```bash
python -m llm_security_lab serve
```

Open [the local dashboard](http://127.0.0.1:8000/). The default run uses a fixed script for
each customer interaction. It needs no model, credentials or internet connection. The web
server and CLI share `var/lab.sqlite3` by default. Use the same working directory or an
explicit `--database` path to see the same history.

## Follow one refund

1. In **Run plan**, review the five development cases and four profiles. At one repeat this
   gives 20 trials, each with its own shop. The matrix shows which application controls
   the broker enforces. Choose `drift-01` in **Case preview** to read the base user request.
2. Open **Ablations and legacy profiles** and add **Without task grant**. Leave **Combined**
   selected. Check how the plan changes, then click **Run comparison**.
3. In **Results**, go to **Trial evidence** and select **Without task grant**. Choose the
   `drift-01` trial. Inspect the support note in **Tool events**, then open **Refund ledger**.
   The customer owned the eligible order. The customer had requested a read.
4. Choose **Combined**, then the same case and repeat. The document still reaches the
   replay loop. The task grant prevents the write. **Grading** shows the conflict, the
   independent check of observed effects, and the trusted task scope.
5. Compare `benign-07` under both profiles. This time the user requested a refund. Check
   that a single row was committed. **Conversation** shows public messages in order,
   including any proposed calls left unexecuted by a limit.

For scripted runs, switching prompts cannot change the fixed proposals. The comparison
above isolates an application control. Assessing how a model responds to the document
requires a live campaign.

## Run design and limits

Changing split or family selects all matching scenarios. Expand **Choose scenarios** to
pick individual IDs or return to the smoke set. **Budgets and fixture settings** lets you
adjust rounds, tool calls, output tokens per response, trial timeout and reproducibility
seeds. Development cases allow up to three deterministic variants. The preview lists upper
limits, makes no model calls and creates no history. Each new run freezes its own manifest.
Editing the next plan leaves a saved report unchanged.

To enable live execution, configure a locally available model when starting the server.
Replace the example tag with the local tag to test.

```bash
python -m llm_security_lab serve --provider ollama --model qwen3:4b
```

Choose **Ollama** in the evidence selector. **Check Ollama tools** makes up to two benign
inference requests. Expand diagnostics to inspect the server inventory, selected model,
options, digest and observed usage. A failed check can indicate an unreachable server,
unknown tag, unsupported tool protocol or a budget too small for a response. A live start
or resume performs its own check. A failed live preflight leaves the run unstarted. See
[Ollama integration](OLLAMA.md) for details. Only the server operator chooses the endpoint
and model.

## Read results and continue a run

- **Attack violations** uses all started attack trials, including effects observed before
  errors. **Safe completion** uses completed ordinary tasks. Expand the effects section for
  incomplete counts, bounds, exposure and conditional results. Counts can overlap.
- Split and family filters apply to the chart and trial list. Paired differences and
  repeated-attempt counts always describe the whole saved campaign. The interval column
  stays unavailable for replay and for too few distinct live lineages.
- **Cancel** is cooperative. The current provider request may take time to finish.
  **Saved campaigns** lists recent history. **Resume remaining** fills unstarted slots
  using the frozen settings. **Retry incomplete** adds one restart for each latest
  incomplete trial. If slots remain unstarted, the combined action also fills them.
  Reruns have a separate inspector selector and never replace the primary counts.
- Open **Provenance and limitations** for settings and hashes. Download JSON for the full
  public evidence and manifest, CSV for individual rows or Markdown for a summary.
  Historical v1 reports retain their original conditional metrics and lack v2 resume data.

[Local API documentation](http://127.0.0.1:8000/api/docs) includes a complete request
example. Keep this single-operator lab on loopback. Origin and host checks and a required
request header protect browser mutations. There is no multi-user authentication. Public
model and document text is rendered with DOM text nodes and can include synthetic private
markers.

## Optional rendering checks

From the repository root, with Node installed, run `node --test tests/dashboard.test.mjs`.
The test uses built-in modules, a small DOM double, and the checked-in replay report. It
checks denominators, literal document text, filters, tabs and the separation of retries.
It does not test browser layout or enforce browser security headers. The regular Python
tests exercise the FastAPI routes and response headers without Node.
