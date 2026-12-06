"""Use one shared pacing implementation in both runtimes."""

import sys

from pbcio_host_core import pacing as _implementation

sys.modules[__name__] = _implementation
