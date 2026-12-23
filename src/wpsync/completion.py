"""What tab completion offers for a post: names the selector understands."""

from __future__ import annotations

import os
from collections import Counter
from pathlib import Path

from wpsync.documents import post_files


def post_names(folder: Path, cwd: Path) -> list[str]:
    """How to name each post file under a folder on the command line.

    A file name is enough when it is unique, since a post is found by file
    name in any folder; files sharing a name get their path from cwd. The
    files are listed, not read, so completion stays fast and works even when
    a header is broken.
    """
    files = post_files(folder)
    counts = Counter(path.name for path in files)
    return sorted(
        path.name if counts[path.name] == 1 else os.path.relpath(path, cwd)
        for path in files
    )
