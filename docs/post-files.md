# Post files

[← WPSync README](../README.md)

## Header and body

Each post is a Markdown file under the profile folder's `content/` directory, in
any subfolder. Everything else in the profile folder is yours: WPSync reads only
`.md` files under `content/`, and skips files and folders whose names start
with a dot. The file starts with a YAML header:

```markdown
---
id: 123
title: Hello world
subtitle: A first post
slug: hello-world
date: 2026-10-01 09:30
status: public
categories:
- News
tags:
- python
---

The post body in Markdown.
```

- `id` links the file to a WordPress post. Leave it out for a new post.
- `title`, `slug`, and `date` are optional. A blank `date` means the moment
  push publishes the post, which push then writes into the file. A `date` is
  a day, such as `2026-10-01`, or a day and time, such as `2026-10-01 09:30`,
  in your computer's time zone; a missing time means midnight. Add an offset,
  such as `2026-10-01 09:30+02:00`, or `Z` for UTC, to give another zone. WPSync writes
  dates back in your local time, in the shortest form that keeps them exact, so
  a post's date reads differently on a computer in another time zone.
- `status` is `public` or `private`, and defaults to `private`. Push publishes
  a public post. A public post whose `date` is still ahead waits: push skips
  it, and the first push on or after that date and time publishes it, so
  WPSync never leaves it to WordPress's scheduling. Push never
  sends a private post, except to turn a published post that became private
  into a WordPress draft, which keeps its ID, comments, and address for when it
  is made public again. Pull writes published posts as `public` and drafts,
  scheduled, pending, and WordPress-private posts as `private`.
- `subtitle` is optional, and only for a blog that has a subtitle field:
  WordPress has none of its own, so a plugin must register the post meta field
  `subtitle` with `show_in_rest`. Blank means none. Pull writes a post's
  subtitle when it has one. On a blog without the field, push sends the post
  without its subtitle and says so, and the file keeps it.
- `categories` and `tags` are lists of names. An empty `categories` list uses
  the blog's default category (from WordPress's **Settings > Writing**), since
  WordPress keeps every post in at least one category; push puts the post there
  and writes that category back into the file.

The body is Markdown. Styling that plain Markdown cannot express uses
Pandoc-style attributes, and only where a post has such styling:

```markdown
Some [red text]{style="color: #c00"} and [a link](https://example.com/){target=_blank}.

{.has-text-align-right}
A right-aligned paragraph.

![Sunset](images/sunset.jpg "Caption"){.aligncenter}

:::: {.wp-block-columns}
::: {.wp-block-column}
Left column.
:::
::::
```

A video or other embeddable URL alone in a paragraph is embedded by WordPress.
Content with no Markdown form, such as galleries, stays in the file as its
exact original HTML; WPSync never drops it. When plain HTML would not survive
Markdown unchanged, it is wrapped in a raw HTML fence, which is published
exactly as written:

````markdown
```{=html}
<!-- wp:gallery -->
<figure class="wp-block-gallery">…</figure>
<!-- /wp:gallery -->
```
````

Other header entries, such as `layout:` from another tool, stay in the file
exactly as written and are never sent to WordPress. When WPSync rewrites a file,
it writes its own fields in the order above, sorts category and tag names, and
leaves other entries and their comments unchanged. Two files with the same `id`
are an error.

## Images

An image's path is relative to the post file that shows it, as Markdown editors
such as VS Code and Obsidian read it, so their previews show the image. Pull
saves images in `content/images/`, in the same folders WordPress keeps them
in: an image uploaded to `wp-content/uploads/2025/11/photo.png` becomes
`content/images/2025/11/photo.png`. Two uploads with the same file name in
different months therefore never collide, and an image is saved at the same
path on every pull. A post in `content/` refers to
`images/2025/11/photo.png`, and one in `content/2019/` to
`../images/2025/11/photo.png`. An
image you add can be anywhere in the profile folder, so an editor that saves
pasted images next to the post works too. When a post moves to another folder,
WPSync updates its image paths so they name the same images; see
[Moving posts](#moving-posts).

In Obsidian, turn off **Use [[Wikilinks]]** and set **New link format** to
**Relative path to file** under Settings, Files and links. WPSync reads standard
Markdown images, `![alt](path)`, and sends `![[photo.png]]` as plain text.

## Starting a post

`create` starts a post file under `content/`. Give it a title or a slug, and
it makes the other, with the slug as the file name. A name in lowercase with
hyphens is a slug; anything else is a title. Without a name, the post starts
untitled, for a short piece, and is named from the date and time:

```console
wpsync create "Working with AI"      # title "Working with AI", slug and file working-with-ai
wpsync create something-like-this    # title "Something like this", slug and file something-like-this
wpsync create "drafts/Hello, World!" # content/drafts/hello-world.md
wpsync create                        # content/2026-11-10-1432.md, untitled
wpsync create hello -t "Hi there"    # a different title (-t) or slug (-s)
wpsync create -o                     # and open it in your editor
```

```markdown
---
title: ''
subtitle:
date:
status: private
categories: []
tags: []
---
```

A new post is private, so nothing is published until you set `status: public`
and run `push`. A post can stay untitled, which suits short pieces: WordPress
shows it without a title, and its address uses its ID, such as
`https://example.com/203/`, unless you set a slug. Without a slug, WordPress
assigns one from the title when the post is created.

You can rename or move a post's file and change its title at any time. The
`id` in its header ties the file to its post, so push updates the same post
instead of creating a new one. `create` never overwrites a file and only
touches local files.

## Moving posts

Move a post's file however you like: with `move`, in Finder, or in your editor.
Its image paths are relative to the file, so a move would break them; WPSync
updates them to name the same images from the new place. An image that moved
with the post, such as one saved next to it, is left as it is.

Paths are relative to the folder you are in, as in the shell; from `content/`:

```console
wpsync move imported/hello.md .        # into content/
wpsync move hello.md notes/            # into notes/, created if needed
wpsync move hello.md notes/hi.md       # and rename it
wpsync move imported 2019              # a folder of posts, renamed to 2019/
```

`move` takes a post, by ID, slug, file, or title, or a folder under `content/`,
and moves it into the destination when that is an existing folder. Otherwise
the destination is the new name: a folder for a folder, created as needed, and
a folder to move a post into unless it ends in `.md`. It updates the moved posts' image paths at once. It
never replaces an existing file or folder, and refuses a folder that holds
images other posts show.

For a file moved another way, WPSync knows where it was until the move is
recorded, and updates its image paths then: on the next `push` or `pull` of
that post, or `validate`. `diff` says what push will update. The update is not
an edit: a post you did not otherwise change is still unchanged, so push sends
nothing and pull does not ask before updating it. Moving a file that was never
pushed or pulled leaves its image paths to you, since WPSync has no record of
where it was.

## Checking posts

`validate` checks every post file without contacting the blog, or one post
when you name it by ID, slug, title, or file. It first adds a header to files
that have none, such as a post you pasted into an empty file, and updates the
image paths of files moved since they were last recorded. Then it lists what
push could not send or the blog no longer has: images missing or outside the
profile folder, images gone from the blog since the last pull, and header keys
that look misspelled. It exits with status 1 when it finds any.

```console
$ wpsync validate
  ~ trip.md: added a header, title from its heading
  ~ post-1.md: updated 1 image path after its move from imported/post-1.md
  ? lost.md: image not found: images/nope.png
Checked 3 posts: 2 updated, 1 issue.
```

An added header makes the post private, like a new post from `create`. Its
title is the post's opening `# heading`, which moves into the header since the
blog shows the title above the post, or else comes from the file name:
`my-trip.md` gets `My trip`. Edit it before you set `status: public`.

Whole-folder `push` and `validate` stop on any file with no header, an invalid
header, or a duplicate `id` (`validate` adds missing headers first). `ls` lists
those files with an issue count, `diff` shows them as `?` with a note, `pull`
leaves unrelated broken files alone, and `open` without a name opens the most
recently modified file. Commands that name one post (`push`, `diff`, `pull`,
`show`, `open`, `delete`, `move`, and `validate` with a post) validate only
that post, still stopping if the named file itself is invalid or shares its
`id` with another file.

## Opening a post

`open` opens a post's file in your Markdown editor, chosen by ID, slug, title,
or file. Choose the editor with `editor`, which is saved in
`~/.wpsync/config.json` for every profile. Without a name it asks, and so does
`open` the first time if no editor is chosen:

```console
wpsync editor vscode     # or obsidian
wpsync open hello
wpsync open              # the post edited last
```

Without a name, `open` opens the post file under `content/` that was modified
last: the one `create` just made when you forgot `-o`, or the one you were
working on.

VS Code opens the file with the profile folder as its workspace, using the
`code` command; on macOS without that command, it opens the Visual Studio Code
app instead. Obsidian opens files only inside a vault, so open the profile
folder, or a folder above it, as a vault first. Other editors are not supported
yet.
