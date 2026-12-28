"""Starts admit.py for the tests of issue 08. Never use it for a real run.

Only what a test container cannot have is replaced: the home of the account in the
user database, the cgroup directory and the refusal of the test identity of Jobs.
The path of the record is still derived by admit.py itself.
"""

import os
import sys
from types import SimpleNamespace

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import admit  # noqa: E402


def account(uid):
    if not os.environ["ADMIT_TEST_ACCOUNT_HOME"]:
        raise KeyError(uid)  # as pwd does for a user ID without an account
    return SimpleNamespace(pw_dir=os.environ["ADMIT_TEST_ACCOUNT_HOME"])


if __name__ == "__main__":
    admit.pwd = SimpleNamespace(getpwuid=account)
    admit.CGROUP = os.environ["ADMIT_TEST_CGROUP"]
    if not os.environ.get("ADMIT_TEST_KEEP_IDENTITY_CHECK"):
        admit.FOREIGN_IDENTITY = ()
    sys.exit(admit.main())
