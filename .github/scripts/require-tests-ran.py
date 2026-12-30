#!/usr/bin/env python3
"""Fail unless a pytest run executed and passed exactly the expected number of tests.

usage: require-tests-ran.py JUNIT_XML EXPECTED

pytest ends with status 0 when every selected test was skipped. A job whose
point is that one test ran reads the run's JUnit report with this: the number of
test cases must be EXPECTED, and none of them skipped, failed or in error.
Exit status 0 when so, 1 otherwise, with the counts on standard error."""

import sys
import xml.etree.ElementTree as ElementTree


def counts(path: str) -> dict[str, int]:
    """The totals of every test suite in the report."""
    root = ElementTree.parse(path).getroot()
    suites = [root] if root.tag == "testsuite" else list(root.iter("testsuite"))
    if not suites:
        raise ValueError("the report holds no test suite")
    totals = {"tests": 0, "skipped": 0, "failures": 0, "errors": 0}
    for suite in suites:
        for key in totals:
            totals[key] += int(suite.attrib[key])
    return totals


def main(argv: list[str]) -> int:
    if len(argv) != 3 or not argv[2].isdigit() or int(argv[2]) < 1:
        print(__doc__, file=sys.stderr)
        return 1
    expected = int(argv[2])
    try:
        found = counts(argv[1])
    except (OSError, ValueError, KeyError, ElementTree.ParseError) as exc:
        print(f"{argv[1]}: not a readable JUnit report ({exc!r})", file=sys.stderr)
        return 1
    ran = found["tests"] - found["skipped"] - found["failures"] - found["errors"]
    if found["tests"] != expected or ran != expected:
        print(
            f"expected {expected} test(s) to run and pass, the report has {found}: "
            "a skipped test is not a passed one",
            file=sys.stderr,
        )
        return 1
    print(f"{ran} test(s) ran and passed")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
