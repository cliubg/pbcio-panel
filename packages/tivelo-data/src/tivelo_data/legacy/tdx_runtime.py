"""Keep the original TongdaXin SDK runtime imports backed by the shared MIT implementation."""

import sys

from pbcio_host_core import tdx_runtime as _implementation

sys.modules[__name__] = _implementation
