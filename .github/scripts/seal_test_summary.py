#!/usr/bin/env python3
"""Print a test summary aggregated from every surefire/failsafe TEST-*.xml report.

Totals first, then every skipped test class grouped by its skip reason (one line per
reason), so the count and the skip report are the last output of the job. A JUnit
assumption that fails with a bare "assumption is not true/false" names no cause, so
for those the summary prints the assume*(...) conditions found in the test class and
its superclasses: the environment check that skipped the test.
"""
import glob
import os
import re
import sys
import xml.etree.ElementTree as ET
from collections import defaultdict

root = sys.argv[1] if len(sys.argv) > 1 else "."
reports = sorted(
    glob.glob(root + "/**/target/surefire-reports/TEST-*.xml", recursive=True)
    + glob.glob(root + "/**/target/failsafe-reports/TEST-*.xml", recursive=True)
)

GENERIC = re.compile(r"assumption is not (true|false)|assumption was not met|Expecting value to be", re.I)
ASSUME = re.compile(r"\b(?:Assumptions\.)?assume(?:True|False|That|ThatCode)?\s*\(")
EXTENDS = re.compile(r"\bclass\s+\w+(?:<[^{]*?>)?\s+extends\s+([\w.]+)")

sources = {}
# The testsuite modules keep their test classes under src/main/java; src/test wins on a name clash.
for pattern in ("/**/src/test/java/**/*.java", "/**/src/main/java/io/netty/testsuite/**/*.java"):
    for path in glob.glob(root + pattern, recursive=True):
        sources.setdefault(os.path.basename(path)[:-5], []).append(path)


def statement(text, start):
    """The source from an assume call to its terminating semicolon, whitespace-collapsed."""
    depth = 0
    for i in range(start, min(len(text), start + 600)):
        c = text[i]
        if c == "(":
            depth += 1
        elif c == ")":
            depth -= 1
        elif c == ";" and depth <= 0:
            return " ".join(text[start:i].split())
    return " ".join(text[start:start + 160].split())


_cond_cache = {}


def conditions(simple_name, seen=None):
    """assume*(...) statements in the class's test source and its superclasses."""
    if simple_name in _cond_cache:
        return _cond_cache[simple_name]
    seen = seen or set()
    if simple_name in seen:
        return []
    seen.add(simple_name)
    found = []
    for path in sources.get(simple_name, [])[:1]:
        with open(path, encoding="utf-8", errors="replace") as f:
            text = f.read()
        for m in ASSUME.finditer(text):
            s = statement(text, m.start())
            if s not in found:
                found.append(s)
        ext = EXTENDS.search(text)
        if ext:
            for s in conditions(ext.group(1).rsplit(".", 1)[-1], seen):
                if s not in found:
                    found.append(s)
    _cond_cache[simple_name] = found
    return found


total = failures = errors = skipped = 0
skips = defaultdict(lambda: defaultdict(int))
modules = set()
for path in reports:
    try:
        suite = ET.parse(path).getroot()
    except ET.ParseError:
        continue
    modules.add(path.split("/target/")[0])
    for case in suite.iter("testcase"):
        total += 1
        if case.find("failure") is not None:
            failures += 1
        elif case.find("error") is not None:
            errors += 1
        else:
            skip = case.find("skipped")
            if skip is not None:
                skipped += 1
                reason = (skip.get("message") or skip.text or "no reason given").strip()
                reason = " ".join(reason.split())[:200]
                skips[reason][case.get("classname", "?").rsplit(".", 1)[-1]] += 1

passed = total - failures - errors - skipped
print("=" * 78)
print("SEAL TEST SUMMARY: %d report files from %d modules" % (len(reports), len(modules)))
print("Skipped tests, one line per skip reason (class name and skipped-test count):")
for reason in sorted(skips, key=lambda r: -sum(skips[r].values())):
    classes = skips[reason]
    if GENERIC.search(reason):
        # The JUnit message names no cause: print each class's own assume conditions.
        for cls in sorted(classes):
            conds = conditions(cls)
            why = "; ".join(c[:150] for c in conds[:4]) if conds else "assumption in a shared test helper"
            print("SKIPPED [%s] %s (%d): environment check: %s" % (reason, cls, classes[cls], why))
    else:
        print("SKIPPED [%s]: %s" % (reason, ", ".join("%s (%d)" % (c, n) for c, n in sorted(classes.items()))))
if os.path.isdir(os.path.join(root, "testsuite-http2", "target")):
    print(
        "NOTE h2spec (testsuite-http2): failed cases reported by h2spec are the specs listed in "
        "testsuite-http2/pom.xml <excludeSpecs> (known upstream deviations); h2spec-maven-plugin "
        "fails the build on any other failed spec."
    )
print(
    "Tests run: %d, Passed: %d, Failures: %d, Errors: %d, Skipped: %d"
    % (total, passed, failures, errors, skipped)
)
print("=" * 78)
