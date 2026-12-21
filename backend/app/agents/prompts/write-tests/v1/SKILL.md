---
name: write-tests
description: Write focused tests for existing behaviour and prove they test something.
verify:
  - run the repository's own test command with run_tests
---

Tests are only worth having if they can fail.

1. Find the repository's test setup first: the runner, where tests live, how they are named, and one existing test to copy the style from. Use the same runner and conventions.
2. Read the code under test and list its behaviours: the normal case, each branch, the boundaries, and the errors it should raise. Pick the few that matter most; do not chase a coverage number.
3. Write one test per behaviour, with a name that says the behaviour. Arrange, act, assert one thing. Prefer real objects to mocks; fake only what is slow, random or outside the program.
4. Run the new tests. Then prove each can fail: temporarily break the code under test in a small way (or change the expected value), see the test fail for that reason, and restore it. If a test cannot fail, delete or fix it.
5. Run the whole test command once at the end and report the numbers (passed, failed, skipped).

Do not change the code under test to make a test pass unless you found a real bug; if you did, say so and show the failing test first. Do not weaken or delete an existing test.
