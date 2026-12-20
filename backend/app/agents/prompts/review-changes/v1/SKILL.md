---
name: review-changes
description: Review the changes made in this session before the person commits them.
---

Review as a careful colleague would, from the diff, not from memory.

1. Read the actual changes first (git_diff and the changed files). List them in one line each.
2. Check, in this order: does it do what was asked; does it break a caller or a test; are errors and empty inputs handled; is anything unsafe (secrets, user input in commands or queries, wide permissions); is anything left over (debug prints, commented-out code, unrelated edits).
3. Run the repository's tests if they have not been run since the last change, and report the result.
4. Report findings ranked by importance. For each: the file and line, what is wrong, and a concrete fix. Say "no problems found" only if you checked each item above.
5. Propose a commit message in the imperative mood, under 72 characters, naming the change and not the process. The person makes the commit; you never do.

Do not rewrite code during a review unless asked. Do not praise; be specific.
