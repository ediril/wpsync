# Work Queue

- [ ] Pass `followed.records` (not the pre-move `records`) to `Pusher` in
  `_push` (`src/wpsync/cli.py`): after a moved post's image paths are rebased,
  a header-only push or unpublish currently overwrites `state.db` with the old
  `body_checksum`, leaving the post looking modified on the next `diff`.
- [ ] In `delete_post` (`src/wpsync/trash.py`), do not move a local image file
  into `.trash/` while keeping its `media` row in `state.db` when
  `remote.media_in_use()` keeps the image on WordPress (e.g. used by a page):
  the stale row makes later pulls skip downloading the image and hides the
  missing file from `validate`.
- [ ] Fix `WordPressRemote._featured_media()` (`src/wpsync/wordpress/remote.py`)
  going stale across multiple deletions in `push -p`: the cache includes a
  later deleted post's own `featured_media`, so `media_in_use()` falsely skips
  deleting that image from WordPress.
- [ ] Upload a previously missing-from-blog image (`checksum == ""`) when the
  user provides a local file at its path: `_image_upload` (`sync.py`) and
  `_upload_images` (`push.py`) currently ignore the file and keep pointing at
  the broken remote URL.
- [ ] Guard `Converter.table()` (`src/wpsync/markup/markdown.py`) against an
  empty `<thead>` (`<table><thead></thead></table>`), which currently raises
  `IndexError` instead of `Unconvertible` and aborts `pull`.
- [ ] Catch `UnrepresentableContent` in `Pusher._delete()` (`src/wpsync/push.py`)
  and `cli.run()` (`src/wpsync/cli.py`) so an unconvertible remote post during
  `push -p` reports a failure instead of crashing with a traceback.
- [ ] Handle non-numeric `id` values in frontmatter without crashing `ls`,
  `diff`, `push`, and `pull` with `ValueError` on `key=int`: either reject
  invalid IDs at parse/platform validation time or sort non-numeric IDs
  safely.
- [ ] Wrap `response.json()` decoding failures in `WordPressClient`
  (`src/wpsync/wordpress/client.py`) as `WordPressError` (e.g. when a host or
  WAF returns HTTP 200 HTML), and check `response.is_error` in
  `discover_api_root()` so HTTP 4xx/5xx errors are not reported as "not a
  WordPress site".
- [ ] Reject profile names in `init` (`src/wpsync/cli.py`) that collide with
  `COMMANDS` (e.g. `push`, `ls`), since `_resolve_invocation` cannot use them
  as a profile prefix.
- [ ] Reject hidden (dot-prefixed) folder segments in `create` / `_named_post`
  (`src/wpsync/cli.py`), matching `move`, so `create` never writes files under
  `content/` that WPSync immediately ignores.
- [ ] Handle flow-style YAML frontmatter (`{title: Hi, layout: post}`) in
  `parse_document()` (`src/wpsync/documents.py`) without silently dropping
  `extra` keys when rewriting the file.
- [ ] Fix the `push` progress bar (`src/wpsync/cli.py`): stop `self.done` from
  exceeding `self.total` when conflicts (`entry.step is None`) or pruned media
  are reported (and undercounting declined posts with images), and clear the
  bar before `connect()` prints the first-sync `Signed in` status line.
- [ ] Fix shell wrapper and Tab completion edge cases (`src/wpsync/shell.py`,
  `src/wpsync/cli.py`): pass `wpsync cd -h`/`--help` to `cd` help instead of
  trying to `cd` into `root`'s help output, guard `"${1:-}"` for `set -u`,
  prevent glob expansion in bash `COMPREPLY=($output)`, and complete folders
  under `content/` for `wpsync move <Tab>`.
- [ ] Clean up stale docs, website copy, and the unused `site_timezone()` call:
  update the timezone note in `docs/push-and-pull.md` (and drop the unused
  `site_timezone()` HTTP fetch in `WordPressRemote._fetched` if no longer
  needed), update the `show` date example in `docs/listing-and-diff.md`,
  clarify the working directory in `README.md`'s `move` example, update
  `website/index.php` (hero terminal output, mini-diff `~`/`-` markers, and
  future-date wording), and remove the superseded PolyForm Strict entry from
  `CHANGELOG.md`.

- [ ] Obsidian's image links with its default settings: `![[image]]` embeds and
  "shortest path" links such as `![](photo.png)`, which name only the file.
  Resolve them as Obsidian does, by file name anywhere in the profile folder,
  so push uploads the image; a name that matches no file, or several, is `?`.
  Such posts preview their images in Obsidian only, not in other editors.
- [ ] `docs/limitations.md`, linked from the README: what WPSync does not do.
  Pages and other post types are not synced, nor featured images or comments
  (lost on `delete`); WordPress-side edits show only through `pull` or a
  local change; no conditional update, so an edit made between the check and
  the save is overwritten; content kept as HTML; the image-in-use check skips
  themes and widgets.
- [ ] A push interrupted after WordPress creates a post but before the file
  gets its `id` leaves the file looking new, so the next push creates a
  second post. Pull can link a post with a slug back to its file, but an
  untitled post's slug is its ID, so nothing matches it. Find how the REST
  API, or established sync tools, make creating a post safe to retry.

## Backlog

- [ ] A profile setting for where pull writes posts it has no file for,
  `content/imported/` by default, for people who prefer `content/` itself.
- [ ] `diff -t POST`: show the text difference push would make, comparing the
  file with the current post converted to Markdown.

- [ ] `import apple-notes [-f FOLDER]...`: read Apple Notes' database (macOS,
  Full Disk Access) and write each note to `content/apple-notes/<slug>.md` as a
  private post with an `apple-notes-id` header key, so importing again updates
  the same file without touching wpsync's fields. If both the note and the file
  changed since the last import, report the conflict and leave the file alone,
  without asking. A Python port of notemodo's `noteslib` (gzip plus a small
  protobuf decoder for the note schema from the MIT-licensed
  apple_cloud_notes_parser), kept in its own module that the sync code never
  imports, and checked against real notes. Copies attachments into
  `content/images/`.

- [ ] Markdown forms for content still kept as HTML: galleries, images wrapped
  in links, embeds with captions, preformatted text that is not code, tables
  without a header row, and classic-editor tables (push wraps tables in
  WordPress's `wp-block-table` figure, so an unwrapped table does not compare
  equal).

- [ ] Platform-neutral attribute aliases, such as `{align=right}` for
  WordPress's `has-text-align-right`, mapped per platform. Needed once a second
  blogging platform represents the same styling differently.
