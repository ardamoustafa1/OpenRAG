"""Root test configuration.

Sets mandatory secrets in the process environment *before* ``app.core.config``
is imported anywhere, so the test suite does not depend on a developer's local
``.env`` containing every required production secret.
"""

import os

# Dedicated encryption key (must differ from SECRET_KEY — config enforces this).
os.environ.setdefault(
    "ENCRYPTION_KEY",
    "0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef",
)
os.environ.setdefault("SECRET_KEY", "test_secret_key_for_local_testing_only")
