"""Minimal unified-diff applier using only the standard library.

The pinned runtime image carries no patch or git binary, so solve.sh
uses this applier. It handles the single-file patches shipped in
solution/ and fails loudly on any context mismatch instead of guessing.
"""
import pathlib
import re
import sys

HUNK = re.compile(r"^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@")


def apply_patch(root, patch_path):
    lines = pathlib.Path(patch_path).read_text(encoding="utf-8").splitlines()
    target = None
    hunks = []
    current = None
    for line in lines:
        if line.startswith("+++ b/"):
            target = line[6:].strip()
        elif line.startswith("@@"):
            m = HUNK.match(line)
            if not m:
                raise ValueError("bad hunk header: " + line)
            current = {"start": int(m.group(1)), "body": []}
            hunks.append(current)
        elif current is not None and line[:1] in (" ", "+", "-", "\\"):
            current["body"].append(line)
    if target is None or not hunks:
        raise ValueError("no target or hunks in patch")
    path = pathlib.Path(root) / target
    original = path.read_text(encoding="utf-8").splitlines()
    out = []
    cursor = 0
    for hunk in hunks:
        start = hunk["start"] - 1
        if start < cursor:
            raise ValueError("overlapping hunks")
        out.extend(original[cursor:start])
        cursor = start
        for entry in hunk["body"]:
            tag, text = entry[:1], entry[1:]
            if tag == " ":
                if cursor >= len(original) or original[cursor] != text:
                    raise ValueError("context mismatch at line %d" % (cursor + 1))
                out.append(text)
                cursor += 1
            elif tag == "-":
                if cursor >= len(original) or original[cursor] != text:
                    raise ValueError("removal mismatch at line %d" % (cursor + 1))
                cursor += 1
            elif tag == "+":
                out.append(text)
    out.extend(original[cursor:])
    path.write_text("\n".join(out) + "\n", encoding="utf-8")
    return target


if __name__ == "__main__":
    root = sys.argv[1] if len(sys.argv) > 1 else "."
    patch = sys.argv[2]
    print("patched", apply_patch(root, patch))
