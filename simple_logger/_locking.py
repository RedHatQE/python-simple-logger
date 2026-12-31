"""Platform support shared by the text and JSON file handlers."""

import errno
from typing import Any

fcntl: Any
try:
    import fcntl
except ImportError:
    fcntl = None

_UNSUPPORTED_LOCK_ERRNOS: frozenset[int] = frozenset({
    errno.ENOSYS,
    errno.EOPNOTSUPP,
    getattr(errno, "ENOTSUP", errno.EOPNOTSUPP),
    errno.EINVAL,
})
