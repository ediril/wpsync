# Work Queue

- [x] Relicense under MIT and remove commercial licensing and pricing from
  the website, README, `llms.txt`, and package metadata.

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
