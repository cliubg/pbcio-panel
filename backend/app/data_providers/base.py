"""Compatibility import for the provider contracts now owned by Tivelo Data."""

import sys

from pbcio_host_core import provider_base as _implementation

# Preserve class identity and existing plugin imports, including monkeypatching.
sys.modules[__name__] = _implementation
