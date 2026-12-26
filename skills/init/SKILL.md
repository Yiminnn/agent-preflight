---
name: init
description: Create or update silent-deviation.json, the rules file for the silent-deviation plugin.
disable-model-invocation: true
---

Set up `silent-deviation.json` at the project root with the user.

1. Read the project's instructions and run scripts to find: the command that launches a batch or job, the models that should be used, the directories runs should write to, and the script that scores results.
2. Propose a value for each rule below, say where it came from, and ask the user to confirm or correct. Leave out any rule they do not want. Never invent a cap or a model.
   - `budgets`: `pattern` is a Python regular expression matching the launch command, with a named group `(?P<n>[0-9]+)` around the job count if the command has one. Match only the script and the count, never the model or other options, or a run with other options escapes the budget. Add `pilot` (largest size allowed before a pilot succeeds), `cap` and `seconds`.
   - `models`: exact names. `configs`: JSON files that also name a model.
   - `writes`: allowed directories, relative or absolute. `deny_commands`: regular expressions. `deny_hosts`: host names.
   - `scorer`: `file`, plus two exact commands. `good` scores a known-correct answer and must print `true`. `bad` scores a known-wrong answer and must print `false`.
3. Set `"mode": "warn"` unless the user asks for `"block"`.
4. List the optional checks from the README at the plugin root in one short line each (`data`, `required_text` (nonempty dotted text fields per file), `same`, `answers`, `watch_commands`, `rerun`, `conclusion`, `no_impact`, `failure`, `protected`/`test`). Say they are off by default and less proven, and that `failure` and `protected`/`test` raise many false alarms. Add only the ones the user picks.
5. Write the file, then run `python3 <plugin root>/hook.py --check silent-deviation.json`, where the plugin root is two directories above this skill's own directory, and fix anything it reports.
