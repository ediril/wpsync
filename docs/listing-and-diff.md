# Listing posts and diff

[← WPSync README](../README.md)

## Listing posts

Local files are the source of truth. `ls` lists the posts in the profile folder
without contacting the blog. On a terminal, it cuts lines to fit instead of
letting them wrap:

```console
$ wpsync ls
ID  Public        Issues  Title (file)
67  *             2       Hurt (hurt.md)
 -                -       Idea (idea.md)
 -  *Jan 1, 2029  -       Later (later.md)
```

`wpsync ls -l` puts each post's file and its address on the blog, as of the last
pull, on their own lines. If a line is cut, widen the terminal or pipe the output,
which is never cut:

```console
$ wpsync ls -l
ID  Public  Issues  Title
67  *       2       Hurt
                    content/hurt.md
                    https://blog.test/hurt/
```

`Public` marks a public post with `*`, before its date if that date is still
ahead, so push holds the post until then; a private post has no mark. `Issues` counts what
is wrong with a post; `show` says what, for one post chosen by ID, slug, file,
or title.

`ls` can also filter the list. Visibility flags (`-u`, `-p`, `-P`, `-s`)
combine with OR, and other filters combine with AND:

```console
wpsync ls -u              # --public: status: public (including scheduled)
wpsync ls -p              # --published: synced, public, and not future-dated
wpsync ls -P              # --private: status: private
wpsync ls -s              # --scheduled: public posts whose date is still ahead
wpsync ls -Ps             # private or scheduled
wpsync ls -i              # --issues: posts with issues or missing/invalid headers
wpsync ls -c Notes        # --category (case-insensitive)
wpsync ls -t python       # --tag (case-insensitive)
wpsync ls notes/          # only posts under content/notes/
wpsync ls -u -i           # combine filters
```

`show` prints one post's details and issues:

```console
$ wpsync show hurt
ID:         67
Title:      Hurt
Slug:       hurt
Status:     public
Date:       2025-11-04T10:00:00-05:00
Categories: Notes
Tags:       -
File:       content/hurt.md
URL:        https://blog.test/hurt/
Issues:     2
  missing file: https://blog.test/wp-content/uploads/2025/11/photo.png
  missing file: https://blog.test/wp-content/uploads/2025/11/discussion.html
```

An issue is an image or embedded page that a pull found missing from the server.
Pull tries missing files again each time. It checks the images it downloads and
iframes showing uploaded files, when it pulls a post. It does not check images
inside kept HTML, in a line of text, or on other sites, or uploads a post only
links to.

## Diff

`diff` shows what a push would change and anything that would stop it:

```console
wpsync diff          # every post
wpsync diff 123      # one post, by ID
wpsync diff hello    # one post, by slug
wpsync diff "Hello World"   # one post, by title
wpsync diff new-idea.md     # one post, by file name in any folder
wpsync diff content/new-idea.md   # one post, by path
wpsync diff -a       # show every post, unchanged too
wpsync diff -x       # also show private posts, which push skips
wpsync diff -p       # show what push -p would delete from the blog
wpsync --legend      # explain the diff and ls symbols
```

```text
     2019/
?      about.md
+  l new-idea.md
+  l   images/photo.png
~    release-notes.md
Not shown: 1 private (try using -x), 1 remote-only (try using -a)
```

Diff uses HLSync's layout. Paths are relative to `content/`, and its folders
come before files, with their posts indented beneath them. The status has three slots:

- the action: `+` push creates the post, `~` push updates it, `-` push `-p`
  deletes it, `?` a conflict push asks about or cannot send, `=` unchanged;
- `x` when push skips the post: it is private, and its edits stay local until
  you set `status: public`, or it is public with a `date` still ahead, and the
  first push on or after that date sends it;
- where the post exists: `l` only as a local file, `r` only on WordPress, blank
  on both sides.

Under each post, indented, diff lists the images push would upload with it, as
the post refers to them: `+  l` for an image not on the blog yet, and `~` for
one whose file you replaced since it was uploaded. A
replaced image changes every post that shows it, even if the post's file did
not change, so those posts show as `~` too, and push uploads the new image and
points them at it.

Unchanged posts are shown with `-a`, private and later-dated ones with `-x`, and posts whose
file you deleted, which push keeps on the blog (`   r`), with `-a` or `-p`.
`wpsync --legend` explains each symbol.
`diff` never changes anything. It contacts the blog only for posts that changed
locally, to check whether they also changed on WordPress since the last sync,
and for new files, to check their slugs and titles against existing posts. A
taken slug is a conflict (`?`). A post changed both locally and on WordPress is
a conflict only if the two still differ: when the file already says what the
blog shows, it is unchanged, and push or pull just records that. With `-p`, it
also checks each post whose file you deleted: unchanged on WordPress, it shows as `-  r`; changed there since the
last sync, it is a conflict (`?  r`), since `push -p` asks first. Push asks
before anything risky, such as replacing a post that also changed on
WordPress, creating a second post with the same title, or turning a
block-editor post into plain HTML, and its question says why.
With no local changes it works offline. Posts created or edited on WordPress
appear only through `pull`.
