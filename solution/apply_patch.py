#!/usr/bin/env python3
"""Apply a unified diff without requiring git or patch binaries.

Usage:
  python3 solution/apply_patch.py <patch> [root]
  python3 solution/apply_patch.py --reverse <patch> [root]
  python3 solution/apply_patch.py --check <patch> [root]

Forward application is safe to repeat.  When the target already
contains the requested patch, the applier verifies that state by
reversing and reapplying it in memory.  For the shipped reference
and alternative patch pair, it can also convert a target that
contains the sibling patch by reversing that patch first.  This
matters in live verification, where the workspace may already have
been patched so the API service runs the oracle or alternative
implementation while the verifier stages fresh copies from it.

All file changes are simulated before any file is written.  A
strict reverse application only succeeds when the named patch is
actually present, which lets callers reconstruct the baseline.
"""
import os
import re
import stat
import sys
import tempfile


HUNK_RE = re.compile(
    r"^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@")
SIBLING_PATCHES = {
    "reference.patch": "alt_impl.patch",
    "alt_impl.patch": "reference.patch",
}


class PatchError(ValueError):
    pass


def clean_path(raw):
    path = raw.strip().split("\t")[0].strip()
    if path == "/dev/null":
        return None
    if path.startswith(("a/", "b/")):
        path = path[2:]
    parts = path.split("/")
    if not path or os.path.isabs(path) or ".." in parts:
        raise PatchError("unsafe patch path: %r" % raw)
    return path


def parse_patch(text):
    files = []
    current = None
    hunk = None
    pending_old = None
    old_left = 0
    new_left = 0

    for line in text.splitlines():
        if hunk is not None and (old_left > 0 or new_left > 0):
            if line.startswith("\\"):
                hunk["lines"].append(line)
                continue
            if line == "":
                # Some transports strip the single space that marks
                # a blank context line.
                entry = " "
            elif line[:1] in (" ", "+", "-"):
                entry = line
            else:
                # Likewise, tolerate a context line whose leading
                # space was stripped.  Hunk counts still tell us
                # that this line belongs to the current hunk, even
                # when its text resembles a file header.
                entry = " " + line
            tag = entry[:1]
            if tag == " ":
                old_left -= 1
                new_left -= 1
            elif tag == "-":
                old_left -= 1
            else:
                new_left -= 1
            if old_left < 0 or new_left < 0:
                raise PatchError("hunk line counts do not reconcile")
            hunk["lines"].append(entry)
            continue

        hunk = None
        if line.startswith("diff --git "):
            current = None
            pending_old = None
            continue
        if line.startswith("--- "):
            pending_old = clean_path(line[4:])
            current = None
            continue
        if line.startswith("+++ "):
            new_path = clean_path(line[4:])
            old_path = pending_old
            if old_path is None and new_path is not None:
                old_path = new_path
            current = {
                "old_path": old_path,
                "new_path": new_path,
                "path": new_path or old_path,
                "hunks": [],
            }
            files.append(current)
            pending_old = None
            continue
        if line.startswith("@@ ") and current is not None:
            match = HUNK_RE.match(line)
            if not match:
                raise PatchError("bad hunk header: %s" % line)
            hunk = {
                "old_start": int(match.group(1)),
                "old_count": int(match.group(2) or "1"),
                "new_start": int(match.group(3)),
                "new_count": int(match.group(4) or "1"),
                "lines": [],
            }
            current["hunks"].append(hunk)
            old_left = hunk["old_count"]
            new_left = hunk["new_count"]
            continue
        # Index, mode and other extended headers carry no content
        # needed by this applier.

    if hunk is not None and (old_left > 0 or new_left > 0):
        raise PatchError("truncated patch hunk")
    if not files:
        raise PatchError("no file sections in patch")
    for entry in files:
        if not entry["hunks"]:
            raise PatchError("no hunks for %s" % entry["path"])
    return files


def reverse_files(files):
    reversed_files = []
    # Keep file and hunk order ascending.  The applier walks each
    # file from top to bottom, and reversed hunks are already in
    # ascending order in the patched file.
    for entry in files:
        hunks = []
        for hunk in entry["hunks"]:
            lines = []
            for line in hunk["lines"]:
                tag = line[:1]
                if tag == "+":
                    lines.append("-" + line[1:])
                elif tag == "-":
                    lines.append("+" + line[1:])
                else:
                    lines.append(line)
            hunks.append({
                "old_start": hunk["new_start"],
                "old_count": hunk["new_count"],
                "new_start": hunk["old_start"],
                "new_count": hunk["old_count"],
                "lines": lines,
            })
        reversed_files.append({
            "old_path": entry["new_path"],
            "new_path": entry["old_path"],
            "path": entry["old_path"] or entry["new_path"],
            "hunks": hunks,
        })
    return reversed_files


def find_block(source, block, cursor, expected):
    if not block:
        return min(max(expected, cursor), len(source))
    matches = []
    last = len(source) - len(block)
    for index in range(cursor, last + 1):
        if source[index:index + len(block)] == block:
            matches.append(index)
    if not matches:
        return None
    return min(matches, key=lambda index: (abs(index - expected), index))


def hunk_variants(lines):
    """Yield context trimmed variants in increasing fuzz order."""
    body = [line for line in lines if not line.startswith("\\")]
    leading = 0
    while leading < len(body) and body[leading].startswith(" "):
        leading += 1
    trailing = 0
    while (trailing < len(body) - leading
           and body[len(body) - 1 - trailing].startswith(" ")):
        trailing += 1
    variants = []
    for start_trim in range(min(3, leading) + 1):
        for end_trim in range(min(3, trailing) + 1):
            end = len(body) - end_trim if end_trim else len(body)
            variants.append((start_trim + end_trim,
                             body[start_trim:end]))
    variants.sort(key=lambda item: item[0])
    return variants


def apply_hunks(original, hunks, path):
    source = original.splitlines()
    output = []
    cursor = 0
    offset = 0
    for hunk in hunks:
        expected = (hunk["old_start"] - 1
                    if hunk["old_start"] > 0 else 0) + offset
        candidates = []
        for fuzz, lines in hunk_variants(hunk["lines"]):
            old_block = [line[1:] for line in lines
                         if line[:1] in (" ", "-")]
            new_block = [line[1:] for line in lines
                         if line[:1] in (" ", "+")]
            position = find_block(source, old_block, cursor, expected)
            if position is not None:
                candidates.append((fuzz, abs(position - expected),
                                   position, old_block, new_block))
        if not candidates:
            raise PatchError(
                "context mismatch in %s near line %d"
                % (path, max(expected + 1, 1)))
        candidates.sort(key=lambda item: (item[0], item[1], item[2]))
        _fuzz, _distance, position, old_block, new_block = candidates[0]
        output.extend(source[cursor:position])
        output.extend(new_block)
        cursor = position + len(old_block)
        offset = len(output) - cursor
    output.extend(source[cursor:])
    return "\n".join(output) + ("\n" if output else "")


def apply_files(state, files):
    result = dict(state)
    for entry in files:
        source_path = entry["old_path"] or entry["new_path"]
        target_path = entry["new_path"] or entry["old_path"]
        original = result.get(source_path)
        if entry["old_path"] is None:
            if original not in (None, ""):
                raise PatchError("%s already exists" % source_path)
            original = ""
        elif original is None:
            raise PatchError("missing target file %s" % source_path)
        updated = apply_hunks(original, entry["hunks"], source_path)
        if source_path != target_path:
            result[source_path] = None
        result[target_path] = (
            updated if entry["new_path"] is not None else None)
    return result


def load_patch(path):
    with open(path, encoding="utf-8-sig") as fh:
        return parse_patch(fh.read())


def collect_state(root, sequences):
    paths = set()
    for files in sequences:
        for entry in files:
            if entry["old_path"]:
                paths.add(entry["old_path"])
            if entry["new_path"]:
                paths.add(entry["new_path"])
    state = {}
    for path in paths:
        target = os.path.join(root, path)
        if os.path.exists(target):
            with open(target, encoding="utf-8-sig") as fh:
                state[path] = fh.read()
        else:
            state[path] = None
    return state


def simulate(root, sequence):
    state = collect_state(root, sequence)
    original = dict(state)
    for files in sequence:
        state = apply_files(state, files)
    return original, state


def sibling_patch_path(patch_path):
    sibling = SIBLING_PATCHES.get(os.path.basename(patch_path))
    if not sibling:
        return None
    candidate = os.path.join(os.path.dirname(patch_path), sibling)
    return candidate if os.path.exists(candidate) else None


def transition(root, patch_path, reverse=False):
    desired = load_patch(patch_path)
    if reverse:
        original, state = simulate(root, [reverse_files(desired)])
        return original, state, "reversed"

    sequences = [
        ([desired], "applied"),
        ([reverse_files(desired), desired], "already applied"),
    ]
    sibling_path = sibling_patch_path(patch_path)
    if sibling_path:
        sibling = load_patch(sibling_path)
        sequences.append((
            [reverse_files(sibling), desired],
            "converted from %s" % os.path.basename(sibling_path),
        ))

    errors = []
    for sequence, label in sequences:
        try:
            original, state = simulate(root, sequence)
            return original, state, label
        except (OSError, PatchError) as exc:
            errors.append("%s: %s" % (label, exc))
    raise PatchError(
        "cannot apply %s to %s (%s)"
        % (patch_path, root, "; ".join(errors)))


def write_text(target, content):
    directory = os.path.dirname(target) or "."
    try:
        os.makedirs(directory, exist_ok=True)
    except PermissionError:
        os.chmod(directory, 0o755)
        os.makedirs(directory, exist_ok=True)
    try:
        with open(target, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(content)
        return
    except PermissionError:
        pass

    # Staged copies can inherit read only file modes from a bind
    # mounted checkout.  The copy is disposable, so make the file
    # writable; if that is not enough, replace it atomically.
    try:
        mode = stat.S_IMODE(os.stat(target).st_mode)
        os.chmod(target, mode | stat.S_IWUSR)
        with open(target, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(content)
        return
    except (OSError, PermissionError):
        pass

    try:
        os.chmod(directory, 0o755)
    except OSError:
        pass
    fd, temporary = tempfile.mkstemp(
        prefix=".apply-patch-", dir=directory)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(content)
        os.chmod(temporary, 0o644)
        os.replace(temporary, target)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def remove_file(target):
    try:
        os.unlink(target)
    except PermissionError:
        directory = os.path.dirname(target) or "."
        os.chmod(directory, 0o755)
        os.unlink(target)


def write_state(root, original, state):
    for path in sorted(state):
        if original.get(path) == state[path]:
            continue
        target = os.path.join(root, path)
        if state[path] is None:
            if os.path.exists(target):
                remove_file(target)
                print("removed %s" % target)
        else:
            write_text(target, state[path])
            print("patched %s" % target)


def main(argv):
    reverse = False
    check = False
    args = []
    for arg in argv[1:]:
        if arg == "--reverse":
            reverse = True
        elif arg == "--check":
            check = True
        else:
            args.append(arg)
    if len(args) not in (1, 2):
        print("usage: apply_patch.py [--reverse|--check] "
              "<patch> [root]", file=sys.stderr)
        return 2
    patch_path = args[0]
    root = args[1] if len(args) > 1 else "."
    try:
        original, state, label = transition(root, patch_path, reverse)
        if check:
            print("check ok: %s (%s)" % (patch_path, label))
        else:
            write_state(root, original, state)
            print("patch %s: %s" % (label, patch_path))
    except (OSError, PatchError) as exc:
        print("apply_patch: %s" % exc, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
