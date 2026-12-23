"""Sending local posts to the platform."""

from __future__ import annotations

import hashlib
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from functools import cached_property
from pathlib import Path, PurePosixPath
from typing import Protocol

from wpsync.documents import (
    Document,
    LocalDocument,
    body_checksum,
    display_path,
    fields_checksum,
    parse_document,
    serialize_document,
    write_document,
)
from wpsync.markup.markdown import image_sources
from wpsync.media import Media, MediaImage, MediaLibrary, PostMedia, image_path
from wpsync.posts import ContentFormat, Conversion, FetchedPost, Post
from wpsync.state import MediaRecord, PostRecord, write_state
from wpsync.sync import Action, DeleteStep, DiffEntry, Outcome, PushStep, Remote
from wpsync.trash import DeleteRemote, delete_post


class PushRemote(Remote, DeleteRemote, Protocol):
    def fetch_posts(self, ids: list[str]) -> list[FetchedPost]: ...

    def convert(self, post: FetchedPost, media: Media) -> Conversion: ...

    def render(self, markdown: str, media: Media) -> str: ...

    def upload(self, name: str, data: bytes) -> MediaImage: ...

    def missing_terms(self, post: Post) -> list[str]:
        """Descriptions of the post's categories and tags the platform lacks."""
        ...

    def save(
        self,
        post_id: str | None,
        post: Post,
        content: str | None,
        fields: bool,
        unpublish: bool,
    ) -> FetchedPost: ...

    def keeps_display(self, sent: str, stored: str) -> bool:
        """Whether the platform stored content that displays as it was sent."""
        ...


class _CannotSend(Exception):
    """A post that cannot be sent as it stands, which does not stop the others."""


@dataclass
class PushResult:
    changes: int = 0
    """Posts and images created, updated, or deleted on the blog."""
    skipped: int = 0
    declined: int = 0
    """Skipped posts that answering yes would have sent."""
    notes: list[str] = field(default_factory=list)
    """What WordPress did differently from what was sent."""
    warnings: list[str] = field(default_factory=list)
    """Changes WordPress made that the user must not miss, such as a new address."""

    @property
    def failed(self) -> int:
        """Skipped posts that could not be sent, as opposed to declined ones."""
        return self.skipped - self.declined

    def summary(self) -> str:
        skipped = f"; {self.skipped} skipped" if self.skipped else ""
        if not self.changes:
            return f"  Nothing to push{skipped}."
        changes = f"{self.changes} change{'s' * (self.changes != 1)}"
        return f"Push complete: {changes}{skipped}."


class Pusher:
    def __init__(
        self,
        root: Path,
        api_root: str,
        connect: Callable[[], PushRemote],
        records: dict[str, PostRecord],
        media: list[MediaRecord],
        confirm: Callable[[str], bool],
        report: Callable[[Outcome], None],
    ) -> None:
        self.root = root
        self.api_root = api_root
        self.connect = connect
        self.records = records
        self.library = MediaLibrary(root, media)
        self.confirm = confirm
        self.report = report
        self.result = PushResult()

    @cached_property
    def remote(self) -> PushRemote:
        return self.connect()

    def push(self, entries: list[DiffEntry]) -> PushResult:
        for entry in entries:
            if entry.record is not None:
                # The file already says what the blog shows: only the record is
                # behind.
                self.records[entry.record.post_id] = entry.record
                with write_state(self.root, self.api_root) as state:
                    state.save(entry.record)
            if isinstance(entry.step, DeleteStep):
                self._delete(entry, entry.step)
            elif entry.step is not None:
                self._send(entry, entry.step)
            elif entry.action is Action.CONFLICT:
                self._skip(entry, entry.reason)
        return self.result

    def _send(self, entry: DiffEntry, step: PushStep) -> None:
        document = step.document
        post = document.document.post
        path = PurePosixPath(document.path)
        if step.question and not self.confirm(step.question):
            self._decline(entry)
            return
        if step.target and step.content and self._is_block_post(step.target):
            question = (
                f"{entry.path} updates a block post, which becomes plain HTML. "
                "Continue?"
            )
            if not self.confirm(question):
                self._decline(entry)
                return
        missing = self.remote.missing_terms(post) if step.fields else []
        if missing and not self.confirm(
            f"{entry.path} needs {', '.join(missing)}. Create on WordPress?"
        ):
            self._decline(entry)
            return
        try:
            if step.content:
                self._upload_images(path, post.body)
        except _CannotSend as error:
            self._skip(entry, str(error))
            return
        media = PostMedia(self.library, path)
        content = self.remote.render(post.body, media) if step.content else None
        saved = self.remote.save(
            step.target, post, content, step.fields, step.unpublish
        )
        self._record(step, document, saved, content)
        self._report_sent(entry, step, saved, content)

    def _delete(self, entry: DiffEntry, step: DeleteStep) -> None:
        if step.question and not self.confirm(step.question):
            self._decline(entry)
            return
        self.records.pop(step.target, None)
        fetched = [] if step.gone else self.remote.fetch_posts([step.target])
        if not fetched:
            with write_state(self.root, self.api_root) as state:
                state.forget(step.target)
            self._report(Action.DELETED, entry.path)
            return
        post = fetched[0]
        # The trash keeps the blog's version, since the local file is gone.
        conversion = self.remote.convert(post, PostMedia(self.library, entry.path))
        for download in self.library.take_pending():
            self.library.release(download)
        copy = Document(
            post.id, replace(post.post, body=conversion.markdown.strip("\n"))
        )
        deleted = delete_post(
            self.root,
            self.api_root,
            self.remote,
            post.id,
            entry.path,
            copy,
            on_disk=False,
        )
        self._report(Action.DELETED, entry.path)
        for image in deleted.media:
            self._report(Action.DELETED, image)

    def _is_block_post(self, post_id: str) -> bool:
        state = self.remote.post_states([post_id]).get(post_id)
        return state is not None and state.format is ContentFormat.BLOCKS

    def _upload_images(self, post: PurePosixPath, body: str) -> None:
        """Upload the local images a body shows that the media table lacks."""
        for source in sorted(image_sources(body)):
            path = image_path(post, source)
            if path is None:
                continue
            if path.is_absolute() or ".." in path.parts:
                raise _CannotSend(f"image {source} is outside the profile folder")
            known = self.library.by_path.get(path)
            file = self.root / path
            if not file.is_file():
                # A media row without a file is an image missing from the blog
                # too: its library markup is all there is to send.
                if known is not None:
                    continue
                raise _CannotSend(f"image not found: {source}")
            data = file.read_bytes()
            checksum = hashlib.sha256(data).hexdigest()
            if known is not None and known.checksum in ("", checksum):
                continue
            image = self.remote.upload(path.name, data)
            record = MediaRecord(path, checksum, image.id, image.url, image.size)
            self.library.add(record)
            # Saved at once, so a failure below cannot upload it twice.
            with write_state(self.root, self.api_root) as state:
                state.save_media(record)
            self._report(Action.NEW if known is None else Action.CHANGED, path)

    def _record(
        self,
        step: PushStep,
        document: LocalDocument,
        saved: FetchedPost,
        content: str | None,
    ) -> None:
        current = document.document
        post = current.post
        if step.fields:
            # What the platform decided becomes the file's, as a pull would write.
            post = replace(
                post,
                slug=saved.post.slug or post.slug,
                date=post.date or saved.post.date,
                categories=saved.post.categories,
                tags=saved.post.tags,
            )
        written = Document(saved.id, post, current.extra)
        if written != current:
            write_document(self.root / document.path, written)
        reread = parse_document(serialize_document(written)).post
        previous = self.records.get(saved.id)
        # A body push did not send must still count as unsent next time.
        body = body_checksum(reread)
        if previous is not None and content is None:
            body = previous.body_checksum
        missing = previous.missing_files if previous else ()
        if content is not None:
            missing = tuple(url for url in missing if url in content)
        record = PostRecord(
            saved.id,
            PurePosixPath(document.path),
            body,
            fields_checksum(reread),
            saved.state.fingerprint,
            saved.state.format,
            saved.url,
            missing,
        )
        self.records[saved.id] = record
        with write_state(self.root, self.api_root) as state:
            state.save(record)

    def _report_sent(
        self,
        entry: DiffEntry,
        step: PushStep,
        saved: FetchedPost,
        content: str | None,
    ) -> None:
        wanted = step.document.document.post.slug
        subtitle = step.document.document.post.subtitle
        if step.fields and wanted and saved.post.slug != wanted:
            self.result.warnings.append(
                f"{display_path(entry.path)}: WordPress changed the slug from "
                f"{wanted} to {saved.post.slug}, so the post is at {saved.url}; "
                "the file now says so"
            )
        if step.fields and not saved.has_subtitle_field and subtitle:
            self.result.notes.append(
                f"{display_path(entry.path)}: the blog has no subtitle field, "
                "so the subtitle was not sent"
            )
        if content is not None and not self.remote.keeps_display(
            content, saved.content
        ):
            self.result.notes.append(
                f"{display_path(entry.path)}: WordPress changed the content; "
                "check the post"
            )
        self._report(Action.NEW if step.target is None else Action.CHANGED, entry.path)

    def _report(self, action: Action, path: PurePosixPath) -> None:
        self.result.changes += 1
        self.report(Outcome(action, str(path)))

    def _decline(self, entry: DiffEntry) -> None:
        self.result.declined += 1
        self._skip(entry, "")

    def _skip(self, entry: DiffEntry, failure: str) -> None:
        self.result.skipped += 1
        self.report(Outcome(Action.CONFLICT, str(entry.path), failure))
