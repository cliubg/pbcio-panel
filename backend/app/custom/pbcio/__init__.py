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

    registrar.include_router(router)


def startup(context: ExtensionContext) -> None:
    from .service import get_service

    get_service(context.data_dir, context.repository).jobs.start()
