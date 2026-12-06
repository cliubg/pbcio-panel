"""Use one shared provider base implementation in both runtimes."""

import sys

from pbcio_host_core import provider_base as _implementation

sys.modules[__name__] = _implementation
