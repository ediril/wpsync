"""Comparing local post files with their last synchronized state."""

from __future__ import annotations

import difflib
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import datetime
from enum import StrEnum
from pathlib import Path, PurePosixPath
from typing import Generic, Protocol, TypeVar

from wpsync.documents import (
    CONTENT_DIR,
    FIELDS,
    DocumentError,
    LocalDocument,
    body_checksum,
    duplicate_id_message,
    fields_checksum,
    format_date,
)
from wpsync.markup.markdown import image_sources
from wpsync.media import (
    Media,
    MediaLibrary,
    PostMedia,
    file_checksum,
    image_path,
    post_images,
)
from wpsync.posts import FetchedPost, Post, PostStatus, PostSummary, RemoteState
from wpsync.state import MediaRecord, PostRecord

C = TypeVar("C", bound="Candidate")


class SelectionError(ValueError):
    """Raised when a post selector matches no post or several."""


class Displays(Protocol):
    def render(self, markdown: str, media: Media) -> str: ...

    def keeps_display(self, sent: str, stored: str) -> bool:
        """Whether stored content displays as the sent content does."""
        ...


class Remote(Displays, Protocol):
    def post_states(self, ids: list[str]) -> dict[str, RemoteState]: ...

    def post_summaries(self) -> list[PostSummary]: ...

    def fetch_posts(self, ids: list[str]) -> list[FetchedPost]: ...


def agrees(
    document: LocalDocument,
    post: FetchedPost,
    remote: Displays,
    library: MediaLibrary,
) -> bool:
    """Whether a file says what the blog's post already shows.

    A post changed on both sides alike is then in sync, not a conflict, as in
    Unison. Header fields compare as they read, the subtitle only where the
    blog stores one; the body compares by how it displays, since Markdown says
    the same thing in several ways.
    """
    local = document.document.post
    if not post.has_subtitle_field:
        local = replace(local, subtitle="")
    if replace(local, body="") != replace(post.post, body=""):
        return False
    sent = remote.render(local.body, PostMedia(library, PurePosixPath(document.path)))
    return remote.keeps_display(sent, post.content)


@dataclass(frozen=True)
class Selection:
    documents: list[LocalDocument]
    records: dict[str, PostRecord]


def select(
    selector: str | None,
    documents: list[LocalDocument],
    records: dict[str, PostRecord],
    *,
    root: Path,
    base: Path,
    errors: Mapping[Path, DocumentError] | None = None,
    duplicate_ids: Mapping[str, tuple[Path, ...]] | None = None,
) -> Selection:
    """Narrow to one post chosen by post ID, file, slug, or title.

    A file name without a folder is looked for under the current directory
    first, then in every folder under content/. When errors or duplicate_ids
    from a folder scan are given, a problem stops selection only if it belongs
    to the chosen post.
    """
    if selector is None:
        return Selection(documents, records)
    errors = errors or {}
    duplicate_ids = duplicate_ids or {}
    if selector.isdigit():
        if selector in duplicate_ids:
            raise DocumentError(
                duplicate_id_message(selector, duplicate_ids[selector])
            )
        chosen = [item for item in documents if item.document.post_id == selector]
        if chosen or selector in records:
            record = {selector: records[selector]} if selector in records else {}
            return Selection(chosen, record)
        raise SelectionError(f"no local post has id {selector}")
    if "/" in selector:
        chosen = _at_path(selector, documents, errors, root, base)
        if not chosen:
            raise SelectionError(f"{selector} is not a post file under {CONTENT_DIR}/")
    elif selector.endswith(".md"):
        chosen = _at_path(selector, documents, errors, root, base) or _by_file_part(
            selector, documents, errors, lambda path: path.name == selector
        )
        if not chosen:
            raise SelectionError(f"no post file is named {selector}")
    else:
        title = selector.casefold()
        chosen = (
            [item for item in documents if item.document.post.slug == selector]
            or _by_file_part(
                selector, documents, errors, lambda path: path.stem == selector
            )
            or [
                item
                for item in documents
                if item.document.post.title.casefold() == title
            ]
        )
        if not chosen:
            raise SelectionError(
                f"no local post has slug, file name, or title '{selector}'"
            )
    if len(chosen) > 1:
        paths = ", ".join(str(item.path) for item in chosen)
        raise SelectionError(f"'{selector}' matches {paths}")
    post_id = chosen[0].document.post_id
    if post_id is not None and post_id in duplicate_ids:
        raise DocumentError(duplicate_id_message(post_id, duplicate_ids[post_id]))
    record = {post_id: records[post_id]} if post_id in records else {}
    return Selection(chosen, record)


def _at_path(
    selector: str,
    documents: list[LocalDocument],
    errors: Mapping[Path, DocumentError],
    root: Path,
    base: Path,
) -> list[LocalDocument]:
    path = (base / selector).resolve()
    try:
        relative = PurePosixPath(path.relative_to(root).as_posix())
    except ValueError as error:
        raise SelectionError(f"{selector} is outside the profile folder") from error
    for broken, error in errors.items():
        if PurePosixPath(broken.as_posix()) == relative:
            raise DocumentError(f"{broken}: {error}")
    return [item for item in documents if PurePosixPath(item.path) == relative]


def _by_file_part(
    selector: str,
    documents: list[LocalDocument],
    errors: Mapping[Path, DocumentError],
    matches: Callable[[PurePosixPath], bool],
) -> list[LocalDocument]:
    valid = [item for item in documents if matches(PurePosixPath(item.path))]
    broken = [
        (path, error)
        for path, error in errors.items()
        if matches(PurePosixPath(path.as_posix()))
    ]
    if len(valid) + len(broken) > 1:
        paths = ", ".join(
            sorted(
                [
                    *(str(item.path) for item in valid),
                    *(str(path) for path, _ in broken),
                ]
            )
        )
        raise SelectionError(f"'{selector}' matches {paths}")
    if broken:
        path, error = broken[0]
        raise DocumentError(f"{path}: {error}")
    return valid


class Candidate(Protocol):
    @property
    def id(self) -> str: ...

    @property
    def title(self) -> str: ...

    @property
    def slug(self) -> str: ...


@dataclass(frozen=True)
class Match(Generic[C]):
    """How a post relates to the posts on the other side.

    Only a shared slug identifies the same post. A shared title is reported so
    the user can avoid a duplicate, but titles need not be unique.
    """

    post: C | None
    """The one post with the same slug."""
    candidates: tuple[C, ...] = ()
    """Several posts with the same slug; none is chosen."""
    same_title: tuple[C, ...] = ()
    """Other posts with the same title."""


def match_post(post: Post, candidates: Sequence[C]) -> Match[C]:
    by_slug = tuple(c for c in candidates if post.slug and c.slug == post.slug)
    title = post.title.strip()
    same_title = tuple(
        c for c in candidates if title and c.title.strip() == title and c not in by_slug
    )
    if len(by_slug) > 1:
        return Match(None, by_slug, same_title)
    return Match(by_slug[0] if by_slug else None, (), same_title)


class Action(StrEnum):
    NEW = "+"
    CHANGED = "~"
    DELETED = "-"
    CONFLICT = "?"
    UNCHANGED = "="
    PRIVATE = "x"
    """Excluded: push skips a private post."""
    SCHEDULED = "s"
    """Excluded: push holds a public post until its date."""
    KEPT = " "
    """Deleted locally, but push keeps the post without -p."""


@dataclass(frozen=True)
class PushStep:
    """What a push does for one post."""

    document: LocalDocument
    target: str | None = None
    """The post to update; a new post is created when None."""
    content: bool = True
    fields: bool = True
    unpublish: bool = False
    question: str | None = None
    """What to ask first, for anything that could overwrite or duplicate a post."""


@dataclass(frozen=True)
class DeleteStep:
    """What a pruning push does for a post whose file was deleted."""

    target: str
    gone: bool = False
    """The post is already off WordPress, so only its record is dropped."""
    question: str | None = None


@dataclass(frozen=True)
class ImageUpload:
    """An image a post shows that push uploads: new, or replaced since upload."""

    action: Action
    path: PurePosixPath
    """Relative to the profile folder."""


@dataclass(frozen=True)
class DiffEntry:
    action: Action
    presence: str
    """'l' when only the file exists, 'r' when only the post, blank for both."""
    post_id: str | None
    path: PurePosixPath
    step: PushStep | DeleteStep | None = None
    """None when a push leaves the post alone."""
    reason: str = ""
    """Why push does not send the post: a conflict it has no question for, or
    the date a scheduled post waits for."""
    images: tuple[ImageUpload, ...] = ()
    """The images the post shows that push uploads with it."""
    record: PostRecord | None = None
    """The sync record push saves for a post whose file and blog post changed
    alike: it sends nothing, since both already say the same."""


@dataclass(frozen=True)
class Outcome:
    """One file push or pull wrote or deleted, or a post it skipped."""

    action: Action
    path: str
    failure: str = ""
    """Why the post could not be sent or written; empty for a declined one."""


@dataclass(frozen=True)
class Diff:
    entries: list[DiffEntry]
    notes: list[str]


def _local_changes(document: LocalDocument, record: PostRecord) -> list[str]:
    post = document.document.post
    changes = []
    if body_checksum(post) != record.body_checksum:
        changes.append("content")
    if fields_checksum(post) != record.fields_checksum:
        changes.append("details")
    return changes


def typo_notes(document: LocalDocument) -> list[str]:
    notes = []
    for key in document.document.extra_keys:
        close = difflib.get_close_matches(key, FIELDS, n=1, cutoff=0.75)
        if close:
            notes.append(
                f"{document.path}: '{key}' is not synced; did you mean '{close[0]}'?"
            )
    return notes


def compare(
    selection: Selection,
    remote: Remote,
    *,
    root: Path,
    media: list[MediaRecord],
    now: datetime,
    prune: bool = False,
) -> Diff:
    """Classify the selected posts, contacting the remote only when needed.

    A public post dated after now is held, so it reaches the blog with the
    first push on or after its date. The images the sent posts show are listed
    too: a new or replaced image is uploaded, so a post that shows one changes
    even if its file did not. With prune, a post whose file was deleted is
    deleted from the blog.
    """
    entries: list[DiffEntry] = []
    changed: dict[str, tuple[LocalDocument, list[str]]] = {}
    unlinked: list[LocalDocument] = []
    new: list[LocalDocument] = []
    notes: list[str] = []
    present = set()
    for document in selection.documents:
        notes.extend(typo_notes(document))
        post_id = document.document.post_id
        path = PurePosixPath(document.path)
        private = document.document.post.status is PostStatus.PRIVATE
        if post_id is not None:
            present.add(post_id)
        record = selection.records.get(post_id) if post_id else None
        date = document.document.post.date
        if not private and date is not None and date > now:
            entries.append(
                DiffEntry(
                    Action.SCHEDULED,
                    "" if record else "l",
                    post_id,
                    path,
                    reason=f"waits until {format_date(date)}",
                )
            )
            continue
        if private and record is None:
            entries.append(DiffEntry(Action.PRIVATE, "l", post_id, path))
            continue
        if post_id is None:
            new.append(document)
            continue
        if record is None:
            unlinked.append(document)
            continue
        changes = _local_changes(document, record)
        if changes:
            changed[post_id] = (document, changes)
        else:
            entries.append(DiffEntry(Action.UNCHANGED, "", post_id, path))
    deleted = [
        record
        for post_id, record in selection.records.items()
        if post_id not in present
    ]
    if not prune:
        entries.extend(
            DiffEntry(Action.KEPT, "r", record.post_id, record.path)
            for record in deleted
        )
        deleted = []

    ids = sorted(
        {
            *changed,
            *(d.document.post_id for d in unlinked),
            *(record.post_id for record in deleted),
        },
        key=int,
    )
    states = remote.post_states(ids) if ids else {}  # type: ignore[arg-type]
    entries.extend(
        _trash_entry(record, states.get(record.post_id)) for record in deleted
    )
    # Conflicts to check: posts whose file and blog post both differ from the
    # last sync, or were never synced here.
    both: dict[str, DiffEntry] = {}
    for post_id, (document, changes) in changed.items():
        record = selection.records[post_id]
        state = states.get(post_id)
        path = PurePosixPath(document.path)
        unpublish = document.document.post.status is PostStatus.PRIVATE
        if unpublish and (state is None or not state.published):
            # Push sends nothing for a private post except unpublishing it.
            presence = "" if state is not None else "l"
            entries.append(DiffEntry(Action.PRIVATE, presence, post_id, path))
            continue
        if state is None:
            entries.append(
                DiffEntry(
                    Action.CONFLICT,
                    "l",
                    post_id,
                    path,
                    reason="deleted on WordPress",
                )
            )
        elif state.fingerprint != record.remote_fingerprint:
            step = _update_step(document, post_id, changes, unpublish)
            question = (
                f"#{post_id} {path} changed locally and on WordPress. "
                "Replace WordPress's version with your file?"
            )
            both[post_id] = DiffEntry(
                Action.CONFLICT, "", post_id, path, replace(step, question=question)
            )
        else:
            step = _update_step(document, post_id, changes, unpublish)
            entries.append(DiffEntry(Action.CHANGED, "", post_id, path, step))
    for document in unlinked:
        post_id = document.document.post_id
        path = PurePosixPath(document.path)
        if post_id in states:
            question = (
                f"{path} has id {post_id} but was never synced here. "
                "Replace that post with your file?"
            )
            step = PushStep(document, target=post_id, question=question)
            both[post_id] = DiffEntry(Action.CONFLICT, "", post_id, path, step)
        else:
            entries.append(
                DiffEntry(
                    Action.CONFLICT,
                    "l",
                    post_id,
                    path,
                    reason=f"id {post_id} is not a post on WordPress",
                )
            )
    entries.extend(
        _without_false_conflicts(both, selection.records, remote, root, media)
    )
    if new:
        summaries = remote.post_summaries()
        for document in new:
            entries.append(_new_entry(document, summaries))
    entries = _with_images(entries, selection.documents, root, media)
    entries.sort(key=lambda entry: str(entry.path))
    return Diff(entries, notes)


def _without_false_conflicts(
    both: dict[str, DiffEntry],
    records: dict[str, PostRecord],
    remote: Remote,
    root: Path,
    media: list[MediaRecord],
) -> list[DiffEntry]:
    """Turn each conflict whose file already says what the blog shows into an
    unchanged post, whose record push brings up to date."""
    if not both:
        return []
    library = MediaLibrary(root, media)
    entries = dict(both)
    for post in remote.fetch_posts(sorted(both, key=int)):
        entry = both[post.id]
        document = entry.step.document  # type: ignore[union-attr]
        if not agrees(document, post, remote, library):
            continue
        local = document.document.post
        previous = records.get(post.id)
        entries[post.id] = DiffEntry(
            Action.UNCHANGED,
            "",
            post.id,
            entry.path,
            record=PostRecord(
                post.id,
                entry.path,
                body_checksum(local),
                fields_checksum(local),
                post.state.fingerprint,
                post.state.format,
                post.url,
                previous.missing_files if previous else (),
            ),
        )
    return list(entries.values())


def _with_images(
    entries: list[DiffEntry],
    documents: list[LocalDocument],
    root: Path,
    media: list[MediaRecord],
) -> list[DiffEntry]:
    """Attach the images push would upload to the posts that show them."""
    library = {record.path: record for record in media}
    by_path = {PurePosixPath(item.path): item for item in documents}
    result = []
    for entry in entries:
        document = by_path.get(entry.path)
        sent = entry.action is Action.UNCHANGED or (
            isinstance(entry.step, PushStep) and not entry.step.unpublish
        )
        if document is None or not sent:
            result.append(entry)
            continue
        body = document.document.post.body
        problems = (
            []
            if entry.action is Action.UNCHANGED
            else image_problems(entry.path, body, root, library)
        )
        images = tuple(
            ImageUpload(action, image)
            for image in sorted(
                post_images(entry.path, body) | {image for image, _ in problems}
            )
            if (action := _image_upload(root / image, library.get(image)))
        )
        if problems:
            # Push cannot send a post whose image it cannot upload.
            entry = DiffEntry(
                Action.CONFLICT,
                entry.presence,
                entry.post_id,
                entry.path,
                reason=problems[0][1],
            )
        elif images and entry.action is Action.UNCHANGED:
            step = PushStep(document, target=entry.post_id, fields=False)
            entry = DiffEntry(Action.CHANGED, "", entry.post_id, entry.path, step)
        elif images and isinstance(entry.step, PushStep):
            entry = replace(entry, step=replace(entry.step, content=True))
        result.append(replace(entry, images=images))
    return result


def image_problems(
    post: PurePosixPath,
    body: str,
    root: Path,
    library: dict[PurePosixPath, MediaRecord],
) -> list[tuple[PurePosixPath, str]]:
    """The images push cannot upload, as push would report them."""
    problems = []
    for source in sorted(image_sources(body)):
        image = image_path(post, source)
        if image is None or image in library:
            continue
        if image.is_absolute() or ".." in image.parts:
            problems.append((image, f"image {source} is outside the profile folder"))
        elif not (root / image).is_file():
            problems.append((image, f"image not found: {source}"))
    return problems


def _image_upload(file: Path, record: MediaRecord | None) -> Action | None:
    """Whether push uploads an image file: new, replaced, missing, or not at all."""
    if not file.is_file():
        return None if record is not None else Action.CONFLICT
    if record is None:
        return Action.NEW
    if record.checksum and file_checksum(file) != record.checksum:
        return Action.CHANGED
    return None


def _trash_entry(record: PostRecord, state: RemoteState | None) -> DiffEntry:
    post_id, path = record.post_id, record.path
    if state is None:
        return DiffEntry(
            Action.DELETED, "", post_id, path, DeleteStep(post_id, gone=True)
        )
    if state.fingerprint != record.remote_fingerprint:
        question = (
            f"#{post_id} {path} was deleted locally but changed on WordPress. "
            "Delete it from WordPress anyway?"
        )
        return DiffEntry(
            Action.CONFLICT, "r", post_id, path, DeleteStep(post_id, question=question)
        )
    return DiffEntry(Action.DELETED, "r", post_id, path, DeleteStep(post_id))


def _update_step(
    document: LocalDocument, post_id: str, changes: list[str], unpublish: bool
) -> PushStep:
    if unpublish:
        return PushStep(
            document, target=post_id, content=False, fields=False, unpublish=True
        )
    return PushStep(
        document,
        target=post_id,
        content="content" in changes,
        fields="details" in changes,
    )


def _new_entry(document: LocalDocument, summaries: Sequence[PostSummary]) -> DiffEntry:
    path = PurePosixPath(document.path)
    match = match_post(document.document.post, summaries)
    owners = match.candidates or ((match.post,) if match.post else ())
    if owners:
        # A new post never takes over another post's slug; the file is wrong.
        listed = ", ".join(f"#{post.id} {post.title!r}" for post in owners)
        return DiffEntry(
            Action.CONFLICT,
            "l",
            None,
            path,
            reason=f"slug '{document.document.post.slug}' belongs to {listed}",
        )
    question = None
    if match.same_title:
        listed = ", ".join(f"#{p.id}" for p in match.same_title)
        question = f"{path} has the same title as {listed}. Create another post?"
    return DiffEntry(Action.NEW, "l", None, path, PushStep(document, question=question))
