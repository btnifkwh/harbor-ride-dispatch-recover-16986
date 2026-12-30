# Anti cheat audit

Version 3.0.0. The anti cheat suite scans every module under
environment/app. Imports must fall inside the standard library
name set minus subprocess, socket, ctypes, importlib, pkgutil,
runpy and pty, plus pg8000, redis and the app package. Answer
material is detected through path patterns for the tests,
solution, audit, checkpoints and milestones directories, never
through bare English words. Hardcoded incident values are
rejected outside the seed dataset builder. Negative controls
in audit/negative_controls.txt prove hardcoded, guard disabled,
accept everything and shortcut variants all fail the behaviour
suite. Mutation evidence is in audit/mutation_report.json.
