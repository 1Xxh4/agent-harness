"""Read-only POSIX capabilities. Only flat, explicitly provisioned data directories."""

import csv
import io
import os
import re
import stat
from contextlib import contextmanager
from decimal import Decimal
from pathlib import Path

from pydantic import Field

from core.tools import Inputs, Tool, ToolError


class ListFiles(Inputs):
    pass


class File(Inputs):
    path: str = Field(min_length=1, max_length=128)


class Search(Inputs):
    query: str = Field(min_length=1, max_length=80)


class Text(Inputs):
    text: str = Field(min_length=1, max_length=4000)


class Analysis(File):
    amount_column: str = Field(default="amount", min_length=1, max_length=64)
    id_column: str | None = Field(default=None, max_length=64)


def stats(p: Text):
    return {
        "characters": len(p.text),
        "lines": len(p.text.splitlines()),
        "non_whitespace": sum(not c.isspace() for c in p.text),
    }


TEXT_STATS = Tool(
    "text_stats",
    "Count characters, lines and non-whitespace characters of supplied text",
    Text,
    stats,
    replay_safe=True,
)


def permitted(name):
    return (
        bool(re.fullmatch(r"[\w-][\w .-]{0,110}\.(?:txt|csv|md)", name, re.IGNORECASE))
        and ".." not in name
    )


@contextmanager
def directory(root: Path):
    # Walk from / using dir_fd. Never follow a link, including a root ancestor.
    if not root.is_absolute() or ".." in root.parts:
        raise ToolError("workspace_denied")
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    fd = os.open("/", flags)
    try:
        for part in root.parts[1:]:
            child = os.open(part, flags, dir_fd=fd)
            os.close(fd)
            fd = child
        yield fd
    except OSError:
        raise ToolError("workspace_denied") from None
    finally:
        os.close(fd)


def names(root):
    with directory(root) as fd, os.scandir(fd) as entries:
        files = []
        for i, entry in enumerate(entries):
            if i >= 128:
                raise ToolError("directory_limit")
            if (
                permitted(entry.name)
                and entry.is_file(follow_symlinks=False)
                and entry.stat(follow_symlinks=False).st_nlink == 1
            ):
                files.append(entry.name)
        return sorted(files)


def read(root, name):
    if not permitted(name):
        raise ToolError("path_denied")
    with directory(root) as fd:
        f = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=fd)
        with os.fdopen(f, "rb") as handle:
            meta = os.fstat(f)
            if not stat.S_ISREG(meta.st_mode) or meta.st_nlink != 1:
                raise ToolError("path_denied")
            raw = handle.read(65537)
    if len(raw) > 65536:
        raise ToolError("file_limit")
    if b"\x00" in raw:
        raise ToolError("invalid_text")
    try:
        return raw.decode("utf-8-sig")
    except UnicodeError:
        raise ToolError("invalid_text") from None


def search(root, query):
    matches = []
    for name in names(root):
        if name.lower().endswith(".csv"):
            continue
        for i, line in enumerate(read(root, name).splitlines(), 1):
            if query.casefold() in line.casefold():
                matches.append({"file": name, "line": i, "text": line[:100]})
                if len(matches) == 8:
                    return matches
    return matches


def analyze(root, p: Analysis):
    if not p.path.lower().endswith(".csv"):
        raise ToolError("invalid_csv")
    rows = csv.DictReader(io.StringIO(read(root, p.path)), strict=True)
    fields = rows.fieldnames or []
    key = p.id_column or ("order_id" if "order_id" in fields else None)
    if (
        len(set(fields)) != len(fields)
        or p.amount_column not in fields
        or (key and key not in fields)
    ):
        raise ToolError("invalid_columns")
    seen = set()
    total = Decimal(0)
    errors = []
    count = 0
    for count, row in enumerate(rows, 1):
        amount = (row.get(p.amount_column) or "").strip()
        ident = (row.get(key) or "").strip() if key else str(count)
        reason = None
        if None in row or None in row.values() or not ident:
            reason = "malformed"
        elif ident in seen:
            reason = "duplicate_id"
        elif not amount:
            reason = "missing"
        elif not re.fullmatch(r"-?[0-9]{1,12}(?:\.[0-9]{1,2})?", amount):
            reason = "invalid_amount"
        elif Decimal(amount) <= 0:
            reason = "non_positive"
        else:
            seen.add(ident)
            total += Decimal(amount)
        if reason:
            errors.append({"record": count, "id": ident[:32], "reason": reason})
    return {
        "records": count,
        "valid": count - len(errors),
        "total": f"{total:.2f}",
        "anomaly_count": len(errors),
        "anomalies": errors[:15],
        "id_column": key,
    }


def workspace_tools(root: Path):
    return (
        Tool(
            "list_files",
            "List authorized workspace filenames. No arguments.",
            ListFiles,
            lambda p: names(root),
            "workspace.read",
            replay_safe=True,
        ),
        Tool(
            "read_text",
            "Read UTF-8 file by exact filename (first 1000 characters)",
            File,
            lambda p: read(root, p.path)[:1000],
            "workspace.read",
            replay_safe=True,
        ),
        Tool(
            "search_text",
            "Find literal query in workspace documents (md/txt), up to 8 hits",
            Search,
            lambda p: search(root, p.query),
            "workspace.read",
            replay_safe=True,
        ),
        Tool(
            "analyze_csv",
            "Compute exact sales total, row counts and anomalies. Exclude invalid, missing or nonpositive amounts and repeated valid IDs. Defaults: amount, order_id if present. First 15 anomalies.",
            Analysis,
            lambda p: analyze(root, p),
            "workspace.read",
            replay_safe=True,
        ),
    )
