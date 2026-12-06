# PBCIO data integration

PBCIO extends the TSP workspace. TSP remains responsible for configuration,
capability routing, task execution and extension lifecycle. Published data
belongs behind the existing repository, extension-table and Tivelo Data
boundaries. Research calculations consume those published inputs.

References: [TSP architecture](https://tsp.shy313.com/architecture),
[extensions](https://tsp.shy313.com/extensions),
[external data](https://tsp.shy313.com/config-guide#ext-data),
[local data contracts](engine-platform/data-and-market-contracts.md).

## Current query implementation

The research extension currently retains a compatibility store and research
source configuration. It has not yet completed migration into native source
registration and typed extension tables. Sharing a settings page does not
remove these separate authorities.

The current performance changes avoid repeating work within that compatibility
boundary:

- Published manifests are immutable. A reader can retain the last committed
  object while another request stages a publication. Atomic publication and
  the existing writer lock remain responsible for committing the next version.
- Coverage statistics are a complete read view keyed by manifest identity and
  observation day. A separate lock shares construction between readers.
  Pinned historical snapshots cannot reuse the current manifest's statistics.
- Catalogs combine the native repository's cached frames with published
  content digests. Filtering and pagination use a columnar query view;
  returned records are copied only after selecting a page. Native frame
  refreshes, changed contents and the current day invalidate the view.
- Single-symbol daily previews filter the committed Parquet object and take
  the last requested rows before decoding payloads. Overlapping bulk objects
  retain the original merge and deduplication path.
- Task polling requests a summary. The default list response and individual
  task endpoint still return complete receipts for existing consumers.

These changes do not compact persisted metadata, replace task-file scanning,
or prove a first-load or whole-page latency target. Those require separate
measurements against the packaged application and actual user interface.

## Source and schema convergence

Use TSP's Provider or YAML contracts for compatible market and financial data.
Use registered ExtCollector implementations and typed extension tables for
additional time series and reference facts. Source adapters own vendor
requests, pagination and explicit field conversion. Host services own
credentials, scheduling, publication, validation and queries.

Research credentials now use the existing `secrets_store`, under the same
data root as the host. New saves keep `credential_refs` in the source entry
and place values in `user_data/secrets.json` with mode 0600. Existing environment
and Keychain references retain their fallback order. The native store isolates
its cache by path and file identity and serializes in-process merged writes.

Legacy source configuration remains readable. The management-only migration
endpoint defaults to a read-only preview; an explicit apply saves the original
configuration under `user_data/pbcio/credential_migrations` before switching its
references. The settings panel exposes storage states and performs that same
migration. Only field names, counts and a backup ID appear in the receipt.

Each credential edit stages a new immutable reference, so a failed configuration
write leaves the active reference usable. Old references are retained for
recovery. Missing references fail explicitly; changed configuration or referenced
values during a fetch prevent publication. Restoring the private configuration
backup restores its previous references or legacy literals. Backups, secrets
and source configuration stay local; a public export, task receipt or data
manifest must not contain their secret values.

This unifies credential persistence. Native source registration and typed-table
migration remain separate integration work.

The existing management API now has these credential behaviors:

- `GET /api/custom/pbcio/sources` returns redacted configuration and per-field
  `credential_storage`: `tsp`, `legacy_config`, `environment`, `keychain`,
  `missing` or `unset`. Storage state is separate from successful authentication
  and dataset entitlement.
- `PUT /api/custom/pbcio/sources/{name}` preserves a secret when the input is
  `********`. An empty value removes its active local reference while retaining
  explicitly configured environment and Keychain fallbacks.
- `POST /api/custom/pbcio/sources/credentials/migrate` defaults to
  `{"dry_run": true}`. Applying `{"dry_run": false}` returns the original
  configuration's private backup ID. The native management-session guard
  applies to preview and apply.

For configuration rollback, stop the related update plans, restore the selected
private backup as `user_data/pbcio/research.json`, verify the source and then
resume its plans. The staged credential values remain available for referenced
snapshots; replacing a source configuration does not delete them.

Dataset definitions must expose the following through data management:

- dataset ID, contract version, fields, scalar types and source mappings;
- complete business key, observation date, reporting period, publication time
  and effective date as distinct roles where applicable;
- units, currencies, price basis, quote direction and adjustment semantics;
- compiler or issuer identity, source provenance, validation results and
  published snapshot references;
- configured, authenticated, published, schema-valid and current coverage
  states as separate facts.

A manager history needs fund, person and tenure identity. Holdings need fund,
reporting period and held instrument identity. Curves need compiler, curve,
rating, tenor and observation day. Neither can use symbol alone as a unique
key. Source limitations must remain visible in the schema and validation.

The current shared Tivelo asset contract lists equity, fund, index and future;
its price bases are raw, qfq and hfq. Other asset observations and vendor
split-adjusted prices must retain their real semantics in extension datasets
until a compatible explicit contract exists. Never relabel them to fit an enum.

## Migration and verification

Retain the legacy archive and snapshot readers. Write typed data into the
candidate environment first, compare every business key, value, date role,
unit, currency and provenance, then switch the business read path. Shared batch
metadata should have one immutable record referenced by entity indexes.

Validation must cover source routing, original pages, complete task receipts,
native repository refreshes, concurrent publication, historical snapshots,
restart recovery, partial results and credential redaction. Compare identical
query outputs and packaged HTTP latency against the same published data.
Keep real data, private source configurations and measurements outside Git.
