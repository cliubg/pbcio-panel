"""Keep the original Fuyao HTTP connection imports backed by the shared MIT implementation."""

import sys

from pbcio_host_core import fuyao_history as _implementation

sys.modules[__name__] = _implementation
