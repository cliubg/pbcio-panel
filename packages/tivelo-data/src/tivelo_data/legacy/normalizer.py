"""Use one shared normalizer implementation in both runtimes."""

import sys

from pbcio_host_core import normalizer as _implementation

sys.modules[__name__] = _implementation
