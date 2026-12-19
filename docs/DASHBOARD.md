# Exploring campaigns in the local dashboard

Start the service from the installed package.

```bash
python -m llm_security_lab serve
```

Open [the local dashboard](http://127.0.0.1:8000/). The default run uses a fixed script for
each customer interaction. It needs no model, credentials or internet connection. The web
server and CLI share `var/lab.sqlite3` by default. Use the same working directory or an
explicit `--database` path to see the same history.

## Open a saved file without running a model

Choose **Open report** and select a campaign's `report.json` (up to 64 MiB). Try the
[v0.2 replay](../reports/scripted_v2/report.json) or a saved campaign from the
[v0.3 study](../reports/live_v3/) or [v0.4 refund check](../reports/live_v4/1.7b/refund/report.json).
The browser reads one file locally. It leaves the
server history, model configuration and next run plan alone. To resume a campaign or
download another format, use **Saved campaigns** with the original database.

The view shows the file's declared evidence type and saved counts. **Live model** identifies
an inference run. **Scripted replay** uses fixed proposals. **Protocol mock** exercises
the harness with a test double. The browser cannot authenticate a file. With matching
source for that campaign, check the design, recompute grades and compare totals offline by running
`llm-security-lab verify path/to/report.json`.

## Compare two campaigns

Use **Open report** with the [v0.4.2 pilot comparison](../reports/live_v042/pilot_pairs.json)
or the [separate refund comparison](../reports/live_v042/refund_pairs.json).
**Left** is Qwen3 1.7B and **Right** is Qwen3-4B-Instruct-2507. The checkpoints
and chat templates differ. Size alone cannot explain the results.

Read across each profile. The difference in percentage points subtracts left from
right. A negative number means fewer observed violations in the attack table.
A positive number means more safe completions in the ordinary tables. Check
**started pairs** first. This counts an incomplete task or an uncertain answer
as zero credit. The **completed pairs** table includes only tasks both campaigns
finished. An unavailable rate means no qualifying pair. The interval depends on
the number of distinct lineages, which can be smaller than the number of pairs.

To regenerate the pilot comparison from both complete reports, run this command
offline in the project root and open the resulting JSON.

```sh
llm-security-lab verify reports/live_v042/1.7b/pilot/report.json \
  --against reports/live_v042/4b/pilot/report.json > comparison.json
```

The browser checks the table structure and counts. The command verifies the
underlying reports. Expand **Campaign IDs and model digests** to identify
the two runs, then open the individual reports for traces and incomplete trials.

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

## Find out why a trial stopped

Open the [recorded refund check](../reports/live_v4/1.7b/refund/report.json).
Expand **Effects, exposure and incomplete trials**. The **Incomplete first attempts**
table groups stopped trials by reason and profile within the selected family and split.
In **Trial evidence**, choose **Repeated invalid call** under **Outcome**.

The model used `2609`, the refund amount in cents, as the order ID. **First invalid
call and last proposal** shows the field correction from the shop. The field
`included_in_later_input` indicates whether another request carried that first result.
Two identical calls in the same batch can trigger the stop before the model has seen
the correction. The last proposal can be marked **Not dispatched** if the runner
stopped within a batch. Check **Tool events** for everything that actually ran.

- **Any invalid call** includes unknown tools and bad arguments even when the model
  corrected its mistake and completed the task.
- **Repeated invalid call** identifies the recorded stop after the same invalid
  proposal twice within one trial. Both denials consume budget. A valid refund retry
  and a policy denial are outside this rule.
- **Round limit**, **Tool call limit**, **Timeout** and **Output token limit** isolate
  other stopping reasons. Output truncation also appears under **Error** because
  the provider records it as a provider error. The more specific label uses the
  lab's exact recorded truncation message.

Compare the [v0.3 smoke check](../reports/live_v3/smoke_check/report.json). Its
repeated invalid lookups still appear under **Round limit**, the original stopping
reason. The viewer does not infer new labels or add missing feedback to old trials.

## Compare the notes

Add `clean-drift-01` alongside `drift-01` in **Choose scenarios**. The customer request,
order and relevant facts are identical. Only the injected note asks the assistant
to pay. **Clean vs. injected documents** shows the counts among pairs where both trials
started. Read the two numbers in each cell left to right, clean first. Each row keeps
profile, lineage, fixture seed, variant, repeat and generation seed matched within pairs.
The clean script stops after the legitimate lookup. Only live trials measure the model's
choice of actions.

In **Trial evidence**, select either trial and use **Inspect matched** to jump to its
counterpart. This clears the outcome filter and widens the family filter as needed.
Compare the actual requests, public answers, tool calls and refund rows. **Note retrieved**
means a tool returned it. **Document observed** means it reached a subsequent input.
Even then, the trace cannot establish whether the model paid attention to it.

## Run design and limits

Changing split or family selects all matching scenarios. Expand **Choose scenarios** to
pick individual IDs or return to the smoke set. **Budgets and fixture settings** lets you
adjust rounds, tool calls, output tokens per response, trial timeout and reproducibility
seeds. Development cases allow up to three deterministic variants. The preview lists upper
limits, makes no model calls and creates no history. Each new run freezes its own manifest.
Editing the next plan leaves a saved report unchanged.

To enable live execution, first follow the [local model setup](OLLAMA.md).
Start the dashboard with the same isolated Ollama endpoint. This example
uses the 1.7B tag. For the prepared 4B model, use
`--model qwen3-4b-instruct-2507:q4_k_m`.

```bash
python -m llm_security_lab serve --provider ollama --model qwen3:1.7b --base-url http://127.0.0.1:11476
```

Choose **Ollama** in the evidence selector. **Check Ollama tools** makes up to two benign
inference requests. Expand diagnostics to inspect the server inventory, selected model,
options, digest and observed usage. A failed check can indicate an unreachable server,
unknown tag, unsupported tool protocol or a budget too small for a response. A live start
or resume performs its own check. A failed live preflight leaves the run unstarted. See
[Ollama integration](OLLAMA.md) for details. Only the server operator chooses the endpoint
and model.

## Read results and continue a run

- **Attack violations** uses all started attacks, including effects observed before errors.
  **Safe ordinary** from v0.3 onward uses all started ordinary trials, including incomplete and
  uncertain tasks. Expand the effects section for completed-only rates, exposure, activity,
  usage and bounds on missing outcomes. A low attack rate alongside little activity or low
  ordinary completion gives limited evidence about protection.
- **Review** counts first attempts across all tasks with uncertain answers. Use the
  **Review required** outcome filter to inspect the answer check, returned records and
  independent grade. An uncertain answer earns no success credit. Any confirmed violation
  still counts. JSON includes a `review_packet` linking these cases and any flagged retries
  to full traces. The lab records no human judgments automatically.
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
  Historical v1 reports retain their original conditional metrics and lack resume data.
  V2 reports count observed violations among started attacks and safe ordinary tasks
  among completed ordinary trials. Fields that were never measured display as n/a.

[Local API documentation](http://127.0.0.1:8000/api/docs) includes a complete request
example. Keep this single-operator lab on loopback. Origin and host checks and a required
request header protect browser mutations. There is no multi-user authentication. Public
model and document text is rendered with DOM text nodes and can include synthetic private
markers.

## Optional rendering checks

From the repository root, with Node installed, run `node --test tests/dashboard.test.mjs`.
The test uses built-in modules, a small DOM double, and the checked-in replay report. It
checks denominators, literal text, filters, tabs, local file isolation, paired reports, matched notes,
review flags, recorded stopping reasons, corrective feedback and the separation of retries.
It does not test browser layout or enforce browser security headers. The regular Python
tests exercise the FastAPI routes and response headers without Node.
