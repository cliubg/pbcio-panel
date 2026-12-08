# Extend the existing source settings

Additional data domains use the original Settings > Data Sources page. They
appear in the same card list as builtin, plugin and YAML providers. Selecting a
card mounts its owner's detail component. No additional source-manager tab is
required.

## Backend source catalog

A backend extension can register a `DataSourceCatalog` through
`registrar.register_data_source_catalog(id, implementation)`. Its
`list_sources(DataSourceCatalogContext)` returns source metadata and redacted
configuration. The context contains the host data directory and optional
read-oriented repository. It must not fetch market data during discovery.

The existing `GET /api/settings/data-sources` includes a `managed` list. Each
entry has a host-qualified `name` (`catalog_id:source_name`), `source_name`,
`catalog_id` and `extension_id`. Original `builtin`, `plugins`, `custom`, `errors`
and `config_dir` fields remain available. The host redacts declared secret
fields and secret defaults, excludes private reference maps, and isolates a
failed catalog so original source settings remain usable.

Catalog registration follows the existing version, staging, duplicate-ID,
freeze-order and mutable-copy rules. Catalog discovery does not make an
additional data domain compatible with the original quote Provider methods.
Its actual data contracts and routing remain explicit.

## Frontend detail component

Source-code frontend extensions register `settings.data-sources.detail` with
context `{ source, refresh }`. The runtime Page Pack slot whitelist is unchanged.
`source` is the selected `ManagedDataSourceItem`; `refresh()` invalidates the
host's source list. The host selects registrations belonging to the source's
owning `extension_id`, and the existing extension error boundary isolates
render failures.

This slot has a concrete source-settings use case and does not replace
`settings.data-sources.toolbar` or `settings.data-sources.detail-actions`.
Old registrations keep their contexts and behavior.

PBCIO contributes connection settings, a read-only connection test, scoped
source selection, synchronization receipts and existing automatic plans.
Connection testing never publishes its sample rows or overwrites the last
real synchronization receipt. Manual synchronization uses the selected saved
plan's request and shows its actual job result. Changing one automatic plan
preserves other plans.

Ordinary operations use named controls. Credential references, request tuning
and source mappings belong in advanced settings. Existing aliases and links
remain readable, but the source list and detail flow are owned by the original
settings page.
