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

The research extension retains its published archive and research source
configuration. The fund directory now reads a verified native manager table
when it matches the archive. Native source registration and the remaining
research read paths are still being migrated.

The current performance changes avoid repeating work within that compatibility
boundary:

- Published manifests are immutable. A reader can retain the last committed
  object while another request stages a publication. Atomic publication and
  the existing writer lock remain responsible for committing the next version.
  Storage schema 2 keeps each batch receipt under one digest. Readers check the
  digests and expand the existing read contract. The previous format remains
  readable. If rolling back to an older writer, restore the original index from
  the backup created before migration.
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
- Task lists cache the sorted receipts while the job directory is unchanged.
  Atomic receipt replacement refreshes the view. Individual task views still
  read their own receipt and child progress directly.

Cold task-list reads still scan the receipt files. Report storage and query
measurements separately from the packaged application's page-load time.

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

### Native extension relations (v1)

An extension table can declare `primary_key` at creation. The key identifies a
row within the snapshot or daily partition. A symbol table includes `symbol` and
at least one further dimension. Explicit relation keys use declared field types,
reject missing or invalid values, and preserve the supplied identifiers. Writes
merge on the full key, with the last write for that key prevailing. The key,
partition mode, and key types cannot change in place. An existing table without a
key retains its previous behavior, including the daily and intraday scalar feeds.

Relation tables use `/api/ext-data/{id}/rows`, including date range, filters and
pagination. They do not appear as scalar columns in the watchlist, screener or
factor catalog. A key or schema migration therefore creates another table and
verifies a copy before the read path changes. To roll back to an older writer,
restore the older data snapshot as well as the older app.

The registered `pbcio.standard.yield_curve`, `pbcio.standard.fund_managers` and
`pbcio.standard.fund_holdings` collectors project published records into typed
tables. Each collector takes one source and one symbol. Keep each table assigned
to its own scope. Its declared keys and fields are required for a write. The
curve partition is the observation day; the holdings partition is the report
end date. Manager records use a snapshot with separate appointment and disclosure
dates. Each row retains its archive generation, publication time and raw row
hash. The collectors use a pinned archive version without requesting data from
the vendor again. Missing publications keep the previous table.

The existing research worker also builds `pbcio_standard_fund_managers` from
the committed archive. It writes through `ExtConfigStore` and the native
Parquet writer, reads the result back, and verifies record count and field
values before publishing a receipt. The receipt binds the archive objects to
the exact Parquet bytes. The fund directory checks this receipt against its
pinned archive. While the table is being rebuilt, or if validation fails, the
directory reads the published manager archive. Manager details continue to
show the original records, including any provider-specific fields.

The worker builds `pbcio_standard_yield_curve` through the same native snapshot
writer. Its key adds the observation date to the source, symbol, and tenor. A
spread query uses the existing source routes and verifies both legs against the
same published archive. The native snapshot is used only when its receipt
matches the pinned archive. The daily collectors and the detailed archive
queries remain available. Holdings continue with shadow verification.

In data coverage, contract listings show their listing date range apart from
the latest futures prices. `updated_at` records publication even when the
contract listing itself has an older date.

Validation must cover source routing, original pages, complete task receipts,
native repository refreshes, concurrent publication, historical snapshots,
restart recovery, partial results and credential redaction. Compare identical
query outputs and packaged HTTP latency against the same published data.
Keep real data, private source configurations and measurements outside Git.
