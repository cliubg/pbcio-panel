"""Use one shared frame implementation in both runtimes."""

import sys

from pbcio_host_core import frame as _implementation

sys.modules[__name__] = _implementation
