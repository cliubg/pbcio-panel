"""Compatibility import for the normalizers now owned by Tivelo Data."""

import sys

from pbcio_host_core import normalizer as _implementation

sys.modules[__name__] = _implementation
