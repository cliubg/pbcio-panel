# Local quantitative research tasks

The extension manages six stable strategy IDs, V3, V6, T5, DPM, STR and
ETF_MACD. Implementations, model files, input data and their access rights stay
in the user's local environment. TSP owns task receipts, schedules and the
single writer for this execution queue.

Local configuration is stored at
`DATA_DIR/user_data/pbcio_quant/strategies.json`. Its schema version is 1.
Each strategy entry specifies its ID, an absolute `python` executable,
an absolute `runner` file, an optional `input_manifest` containing `as_of`,
an optional `model_manifest`, a `timeout_seconds` and metadata.
The schedule has `enabled`, `hour` and `minute`, in Asia/Shanghai time.
Schedules start disabled. Runtime commands use argument arrays without a shell.

The runner accepts `--strategy`, `--mode`, `--date`, `--output` and
`--tsp-data-dir`, plus optional `--start-date`, `--end-date` and
`--candidate`. Supported modes are inference, historical replay, training,
activation, rollback and input refresh. Training and model switching apply to the three
model-based strategies. Every task has an isolated output directory.
The runner writes a finite JSON `result.json` with matching `strategy_id`
and a `signals` array, plus applicable `input_as_of`, `model_version`,
`health`, `paper`, `metrics`, `candidate` and `validation`.
Candidate model paths are relative to that task's directory.

The HTTP prefix is `/api/custom/pbcio-quant`. Read endpoints list strategies,
individual strategy details, tasks and task receipts. Management-session
authorization applies to submissions, schedules, retries and model changes.
Model activation accepts a successful training run with passed validation.
The configured runner verifies candidate content before changing its local
active-model reference and preserves its preceding reference for rollback.
Daily inference may declare `refresh_before_infer` in its local configuration.
That creates a persistent refresh prerequisite. Inference waits for successful
publication; failed refresh produces a HALT receipt without starting the model.
Monthly training schedules are independent from inference schedules and create
at most one candidate-training attempt each month. They remain disabled until
the user enables them.
The default training calendar is `first_saturday` at 08:05, preserving the
legacy first-Saturday rule. Weekend filtering applies to daily inference only.
`rule: day_of_month` explicitly selects a calendar-day schedule. An omitted
rule preserves the saved rule. Manual training does not consume the monthly
scheduled attempt. A training candidate is shown separately from the latest
inference status and health.

Daily plans record one `daily:YYYY-MM-DD` inference attempt per session.
The application uses its published Shanghai Stock Exchange calendar for
covered years and retains the weekday schedule for other years. Strategy details
include the next daily time, based on the same calendar and the recorded daily
submissions. The monthly training calendar remains independent. A completed
morning refresh cannot satisfy a later manual refresh or nightly plan.
Refresh requests share active work; after it finishes, another request creates
a new persistent attempt. Repeated in-flight inference requests share their
existing refresh dependency. Other tasks remain idempotent for their strategy,
mode, dates, configured runner and input publication. Editing schedule settings
does not change an existing task's identity.
SQLite serializes queue transitions; a separate database lease permits one
worker per data directory. A restarted worker requeues interrupted tasks.
The lease owner publishes its PID and fencing token in `worker_owner.json`.
Controlled external adapters must stop their own process group if that owner
exits or changes. Per-task leases prevent a restarted attempt from overlapping
an older process while it exits. The adapter protocol is verified separately
with real local processes as well as the extension's synthetic tests.
The private runner must also protect its output and accounting operations
against repeated execution. Last successful non-HALT signal results remain
queryable after a failed or halted task. If a runner is unavailable, the
overview reports that the local entry is unconfigured and keeps the last
observed health with its historical result. Automatic retry checks the recorded
runner and input versions before restoring a failed task; when a task depends
on a refresh, its own successful refresh provides its input publication.
Task lists include bounded previews and counts. The individual task endpoint
returns its complete stored receipt for detailed review.

An input publication must explicitly pass its own source, time, unit and model
validation. A HALT receipt preserves existing simulated positions and records
the reason. Local private implementations define the corresponding strategy's
signal timing, fill rules, fees and historical-data meaning. Real-service
verification is recorded separately from synthetic extension tests.
