"""PBCIO multi-market research, registered through TSP's extension lifecycle."""
from app.extensions import (
    BACKEND_EXTENSION_API_VERSION,
    BackendExtensionRegistrar,
    ExtensionContext,
)

EXTENSION_ID = "pbcio.research"
EXTENSION_API_VERSION = BACKEND_EXTENSION_API_VERSION


def setup(registrar: BackendExtensionRegistrar) -> None:
    from .routes import router
    from .source_catalog import ResearchSourceCatalog

    registrar.include_router(router)
    registrar.register_data_source_catalog('pbcio.research', ResearchSourceCatalog())


def startup(context: ExtensionContext) -> None:
    from .service import get_service

    get_service(context.data_dir, context.repository).jobs.start()
