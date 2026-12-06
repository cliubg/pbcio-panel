"""Use one shared position sizing implementation in both runtimes."""

import sys

from pbcio_host_core import position_sizing as _implementation

sys.modules[__name__] = _implementation
