---
name: token-efficiency
description: Keep context small while working in this repository. Use when a task needs code exploration, long command output or many file reads, or when asked to save tokens.
---

# Token efficiency

Most tokens go on files and command output, which are sent again on every later turn. Read less, and keep it short.

## Find code

1. Search the function index instead of opening it:
   `grep -n "function_name" docs/functions.md`
2. Each entry gives a file and line. Read that range, not the whole file. `main.py` and `modules.py` hold most of the code.
3. For setup, permissions or posting rules, search `README.md` for the heading you need.

## Run commands

- Run the narrowest check first, and the full suite once at the end:
  - `python -m unittest test_modules`, then `python -m unittest`
- Cut long output to the part you need with `| tail -40` or `grep -n`. If a check fails, read the first failure in full.
- Start with `git diff --stat`, then diff the files that matter.
- Do not read a file again if it has not changed.

## Use skills

- Load a skill only when the task needs it. Usually one is enough.
- Open a skill's reference files only when its main file sends you there.

## Reply

- Lead with the result. Do not paste whole files or repeat a diff.

Never save tokens by skipping a security check, a needed test, or an error message.
