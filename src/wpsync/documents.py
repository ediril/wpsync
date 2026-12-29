"""Local post files: Markdown with YAML frontmatter.

WPSync owns the synchronized fields and rewrites them canonically. Any other
frontmatter entry is kept byte for byte, including its comments, and is never
sent to the blog.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import unicodedata
from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path, PurePosixPath

import yaml
from yaml.nodes import MappingNode, Node, ScalarNode, SequenceNode

from wpsync.markup.markdown import leading_heading
from wpsync.posts import Post, PostStatus
from wpsync.storage import write_text_atomic

CONTENT_DIR = "content"
TRASH_DIR = ".trash"


def display_path(path: str | PurePosixPath) -> str:
    """A path as output shows it: under content/, which goes without saying."""
    path = PurePosixPath(path)
    if path.parts[:1] == (CONTENT_DIR,):
        path = path.relative_to(CONTENT_DIR)
    return str(path)


FENCE = "---"
FIELDS = ("id", "title", "subtitle", "slug", "date", "status", "categories", "tags")


class DocumentError(ValueError):
    """Raised when a post file cannot be read as a WPSync document."""


class MissingHeader(DocumentError):
    """A post file that does not start with a header."""


@dataclass(frozen=True)
class Document:
    post_id: str | None
    post: Post
    extra: tuple[tuple[str, str], ...] = ()
    """Unsynchronized frontmatter entries as (key, original text)."""

    @property
    def extra_keys(self) -> tuple[str, ...]:
        return tuple(key for key, _ in self.extra)


@dataclass(frozen=True)
class LocalDocument:
    path: Path
    """Relative to the profile's local root."""
    document: Document


def duplicate_id_message(post_id: str, paths: Sequence[Path]) -> str:
    listed = ", ".join(str(path) for path in paths)
    return f"post id {post_id} is used by more than one file: {listed}"


@dataclass(frozen=True)
class Scan:
    """Every post file under content/, keeping readable files and problems apart."""

    documents: list[LocalDocument]
    errors: dict[Path, DocumentError]
    """Unreadable or invalid files, keyed by path relative to the profile root."""
    duplicate_ids: dict[str, tuple[Path, ...]]
    """Post IDs claimed by more than one readable file."""

    def check_all(self) -> list[LocalDocument]:
        """Raise DocumentError if any file is invalid or shares an ID."""
        problems = [f"{path}: {error}" for path, error in sorted(self.errors.items())]
        for post_id, paths in sorted(self.duplicate_ids.items()):
            problems.append(duplicate_id_message(post_id, paths))
        if problems:
            raise DocumentError("\n".join(problems))
        return self.documents


def _scalar(node: Node, key: str) -> str:
    if not isinstance(node, ScalarNode):
        raise DocumentError(f"'{key}' must be a single value")
    return node.value


def _terms(node: Node, key: str) -> tuple[str, ...]:
    if isinstance(node, ScalarNode) and node.value == "":
        return ()
    if not isinstance(node, SequenceNode):
        raise DocumentError(f"'{key}' must be a list, such as {key}: [One, Two]")
    names = [_scalar(item, key).strip() for item in node.value]
    if not all(names):
        raise DocumentError(f"'{key}' cannot contain empty names")
    return tuple(sorted(set(names)))


def _date(value: str) -> datetime | None:
    if value == "":
        return None
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError as error:
        raise DocumentError(
            f"date '{value}' is not a date, such as 2026-10-01 or 2026-10-01 09:30"
        ) from error
    # A date without a time zone is in this computer's; a missing time is 00:00.
    return parsed if parsed.tzinfo is not None else parsed.astimezone()


def format_date(date: datetime) -> str:
    """A date in this computer's time zone, in its shortest exact form."""
    local = date.astimezone()
    if local.replace(tzinfo=None).astimezone() != date:
        # A time the clocks pass twice keeps its offset to say which one.
        return local.isoformat(sep=" ")
    if local.microsecond:
        return local.replace(tzinfo=None).isoformat(sep=" ")
    if local.second:
        return f"{local:%Y-%m-%d %H:%M:%S}"
    if local.hour or local.minute:
        return f"{local:%Y-%m-%d %H:%M}"
    return f"{local:%Y-%m-%d}"


def _status(value: str) -> PostStatus:
    if value == "":
        return PostStatus.PRIVATE
    try:
        return PostStatus(value)
    except ValueError as error:
        choices = ", ".join(status.value for status in PostStatus)
        raise DocumentError(f"status '{value}' must be one of: {choices}") from error


def _line_end(text: str, index: int) -> int:
    if index > 0 and text[index - 1] == "\n":
        return index
    newline = text.find("\n", index)
    return len(text) if newline == -1 else newline + 1


def _split(text: str) -> tuple[str, str]:
    lines = text.split("\n")
    if lines[0] != FENCE:
        if next((line for line in lines if line.strip()), None) == FENCE:
            raise DocumentError("the header must start on the first line")
        raise MissingHeader("no header; run 'wpsync validate' to add one")
    for index, line in enumerate(lines[1:], start=1):
        if line in (FENCE, "..."):
            return "\n".join(lines[1:index]) + "\n", "\n".join(lines[index + 1 :])
    raise DocumentError("frontmatter is not closed with a '---' line")


def parse_document(text: str) -> Document:
    text = text.removeprefix("﻿").replace("\r\n", "\n")
    header, body = _split(text)
    try:
        root = yaml.compose(header, Loader=yaml.BaseLoader)
    except yaml.YAMLError as error:
        raise DocumentError(f"frontmatter is not valid YAML: {error}") from error
    if root is None:
        entries = []
    elif isinstance(root, MappingNode):
        entries = root.value
    else:
        raise DocumentError("frontmatter must be a set of 'key: value' lines")
    values: dict[str, Node] = {}
    extra: list[tuple[str, str]] = []
    seen: set[str] = set()
    start = 0
    for index, (key_node, value_node) in enumerate(entries):
        key = _scalar(key_node, "frontmatter key")
        last = index == len(entries) - 1
        end = len(header) if last else _line_end(header, value_node.end_mark.index)
        if key in seen:
            raise DocumentError(f"'{key}' appears more than once")
        seen.add(key)
        if key in FIELDS:
            values[key] = value_node
        else:
            extra.append((key, header[start:end]))
        start = end
    post_id = _scalar(values["id"], "id").strip() if "id" in values else ""
    post = Post(
        title=_scalar(values["title"], "title") if "title" in values else "",
        subtitle=_scalar(values["subtitle"], "subtitle")
        if "subtitle" in values
        else "",
        slug=_scalar(values["slug"], "slug").strip() if "slug" in values else "",
        date=_date(_scalar(values["date"], "date").strip())
        if "date" in values
        else None,
        status=_status(_scalar(values["status"], "status").strip())
        if "status" in values
        else PostStatus.PRIVATE,
        categories=_terms(values["categories"], "categories")
        if "categories" in values
        else (),
        tags=_terms(values["tags"], "tags") if "tags" in values else (),
        body=body.strip("\n"),
    )
    return Document(post_id or None, post, tuple(extra))


def _yaml_value(key: str, value: object) -> str:
    return yaml.safe_dump(
        {key: value}, allow_unicode=True, sort_keys=False, width=1_000_000
    )


def serialize_document(document: Document) -> str:
    post = document.post
    lines = []
    if document.post_id is not None:
        if document.post_id.isdigit():
            lines.append(f"id: {document.post_id}\n")
        else:
            lines.append(_yaml_value("id", document.post_id))
    lines.append(_yaml_value("title", post.title))
    # Blank fields stay in the file as the place to fill them in.
    lines.append(
        _yaml_value("subtitle", post.subtitle) if post.subtitle else "subtitle:\n"
    )
    if post.slug:
        lines.append(_yaml_value("slug", post.slug))
    # Until a date is set, the blog dates the post when push publishes it.
    date = "" if post.date is None else f" {format_date(post.date)}"
    lines.append(f"date:{date}\n")
    lines.append(f"status: {post.status}\n")
    lines.append(_yaml_value("categories", list(post.categories)))
    lines.append(_yaml_value("tags", list(post.tags)))
    for _, text in document.extra:
        lines.append(text if text.endswith("\n") else text + "\n")
    header = "".join(lines)
    body = f"\n{post.body}\n" if post.body else ""
    return f"{FENCE}\n{header}{FENCE}\n{body}"


def _load(path: Path) -> Document:
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as error:
        raise DocumentError(f"cannot read: {error}") from error
    return parse_document(text)


def write_document(path: Path, document: Document) -> None:
    write_text_atomic(path, serialize_document(document), mode=0o644)


def post_files(posts_dir: Path) -> list[Path]:
    """The post files under a folder, skipping hidden files and folders."""
    files = []
    for directory, subdirectories, names in os.walk(posts_dir):
        subdirectories[:] = [
            name for name in subdirectories if not name.startswith(".")
        ]
        files.extend(
            Path(directory, name)
            for name in names
            if name.endswith(".md") and not name.startswith(".")
        )
    return sorted(files)


def scan_trash(root: Path) -> list[LocalDocument]:
    """Read the post files in the profile folder's trash."""
    documents: list[LocalDocument] = []
    problems: list[str] = []
    for path in post_files(root / TRASH_DIR):
        relative = path.relative_to(root)
        try:
            documents.append(LocalDocument(relative, _load(path)))
        except DocumentError as error:
            problems.append(f"{relative}: {error}")
    if problems:
        raise DocumentError("\n".join(problems))
    return documents


def scan_folder(root: Path) -> Scan:
    """Read every post file under content/, collecting errors without raising."""
    documents: list[LocalDocument] = []
    errors: dict[Path, DocumentError] = {}
    for path in post_files(root / CONTENT_DIR):
        relative = path.relative_to(root)
        try:
            documents.append(LocalDocument(relative, _load(path)))
        except DocumentError as error:
            errors[relative] = error
    users: dict[str, list[Path]] = {}
    for item in documents:
        if item.document.post_id is not None:
            users.setdefault(item.document.post_id, []).append(item.path)
    duplicate_ids = {
        post_id: tuple(paths) for post_id, paths in users.items() if len(paths) > 1
    }
    return Scan(documents, errors, duplicate_ids)


def scan_documents(root: Path) -> list[LocalDocument]:
    """Read every post file under the root, reporting all problems together."""
    return scan_folder(root).check_all()


def content_bodies(root: Path) -> Iterator[tuple[PurePosixPath, str]]:
    """Every post file's path and Markdown text under content/, valid or not."""
    for path in post_files(root / CONTENT_DIR):
        relative = PurePosixPath(path.relative_to(root).as_posix())
        try:
            text = path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            continue
        try:
            body = parse_document(text).post.body
        except DocumentError:
            body = text
        yield relative, body


def headerless_documents(root: Path) -> list[tuple[LocalDocument, bool]]:
    """The post files with no header, each as it reads with one added.

    The added header's title is the body's opening level-one heading, taken
    out of the body since the blog shows the title above it, or else comes
    from the file name. The flag says whether it came from the heading. The
    rest of the header is what a new post starts with.
    """
    found = []
    for path in post_files(root / CONTENT_DIR):
        try:
            _load(path)
        except MissingHeader:
            text = path.read_text(encoding="utf-8")
            body = text.removeprefix("\ufeff").replace("\r\n", "\n").strip("\n")
            heading = leading_heading(body)
            title, body = heading or (name_title(path.stem), body)
            document = Document(None, Post(title=title, body=body))
            item = LocalDocument(path.relative_to(root), document)
            found.append((item, heading is not None))
        except DocumentError:
            continue
    return found


def slugify(text: str) -> str:
    """Lowercase words joined by hyphens, accents dropped, as blogs make slugs."""
    decomposed = unicodedata.normalize("NFKD", text)
    plain = "".join(c for c in decomposed if not unicodedata.combining(c))
    return re.sub(r"\W+", "-", plain.casefold()).strip("-")


def name_title(name: str) -> str:
    """The title a name gives: the words of a slug, or any other name as is."""
    return name.replace("-", " ").capitalize() if slugify(name) == name else name


def body_checksum(post: Post) -> str:
    return hashlib.sha256(post.body.encode()).hexdigest()


def fields_checksum(post: Post) -> str:
    """One checksum over every synchronized header field."""
    fields = {
        "title": post.title,
        "slug": post.slug,
        "date": post.date.astimezone(UTC).isoformat() if post.date else None,
        "status": post.status.value,
        "categories": list(post.categories),
        "tags": list(post.tags),
    }
    # Only a post with a subtitle counts it, so others keep their checksums.
    if post.subtitle:
        fields["subtitle"] = post.subtitle
    encoded = json.dumps(fields, sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(encoded.encode()).hexdigest()
