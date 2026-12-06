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

Credentials belong in the existing `secrets_store`, with explicit references
to existing environment or Keychain credentials retained where configured.
Configuration migration must preserve the active connection and allow rollback;
it must not copy a secret into a public export, task receipt or data manifest.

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
