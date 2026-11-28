"""Small, checkable tasks for the coding agent, and a harness that runs the real loop on them.

A task is a tiny repository, a request, and checks on the files and commands that follow.
Nothing is executed: a task's "tests" are checks on the files, so a run is deterministic offline
(the model's turns are recorded) and meaningful live (a real model has to make the change).
"""
