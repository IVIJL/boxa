"""Starts enrolled.py for the tests of issue 09. Never use it for a real run.

It replaces what `admit_under_test.py` of issue 08 replaces, and the wall time of 09,
which comes from the clock file of the test. The deadlines of 08 keep the real clock.
With ENROLLED_TEST_PLAIN it starts the unchanged admit.py.
"""

import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, "..", "trial-08")]
import admit  # noqa: E402
import admit_under_test  # noqa: E402
import enrolled  # noqa: E402


def wall():
    with open(os.environ["ENROLLED_TEST_CLOCK"], encoding="ascii") as fh:
        return int(fh.read().split()[1])


if __name__ == "__main__":
    admit.pwd = admit_under_test.SimpleNamespace(getpwuid=admit_under_test.account)
    admit.CGROUP = os.environ["ADMIT_TEST_CGROUP"]
    admit.FOREIGN_IDENTITY = ()
    if os.environ.get("ENROLLED_TEST_PLAIN"):
        sys.exit(admit.main())
    enrolled.wall = wall
    sys.exit(enrolled.main())
