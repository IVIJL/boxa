"""Starts enrolled.py for the tests of issue 09. Never use it for a real run.

It replaces what `admit_under_test.py` of issue 08 replaces, and the two readings of
the contract clock, which come from files that the test writes. The deadlines of 08
keep the real clock. With ENROLLED_TEST_PLAIN it starts the unchanged admit.py.
"""

import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, "..", "trial-08")]
import admit  # noqa: E402
import admit_under_test  # noqa: E402
import enrolled  # noqa: E402


def value(name):
    with open(os.environ[name], encoding="ascii") as fh:
        return fh.read().strip()


if __name__ == "__main__":
    admit.pwd = admit_under_test.SimpleNamespace(getpwuid=admit_under_test.account)
    admit.CGROUP = os.environ["ADMIT_TEST_CGROUP"]
    admit.FOREIGN_IDENTITY = ()
    if os.environ.get("ENROLLED_TEST_PLAIN"):
        sys.exit(admit.main())
    enrolled.clock = lambda: int(value("ENROLLED_TEST_CLOCK"))
    enrolled.boot_id = lambda: value("ENROLLED_TEST_BOOT")
    sys.exit(enrolled.main())
