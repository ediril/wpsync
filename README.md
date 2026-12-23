# WPSync

WPSync (`wpsync`) is a command-line tool for managing blog posts as local
Markdown files: map a folder to a blog, pull its posts, edit them in any
editor, preview the differences, and push the changes back. WordPress is the
first supported platform. Website: [wpsync.dev](https://wpsync.dev).

WPSync is pre-alpha software. Profiles, pull, diff, and push work today;
commands and the post file format may change before a stable release.

## Who is it for?

WPSync is for people who would rather write blog posts in a Markdown editor,
such as VS Code or Obsidian, than in the WordPress editor.

Your files are the source of truth. Keep them in Git, edit them offline, and see
exactly what a push will change before anything reaches the blog.

## Installation

WPSync requires Python 3.11 or newer. Install it from PyPI with uv:

```console
uv tool install wpsync
```

Upgrade later with:

```console
uv tool upgrade wpsync
```

## Quick start

WPSync signs in with a WordPress Application Password, created in the WordPress
dashboard under **Users > Profile > Application Passwords**; the site must use
HTTPS. WPSync reads the password from an environment variable named after the
profile and never stores it.

From the folder you want to use for the blog:

```console
wpsync init myblog --site https://example.com --username emrah
export MYBLOG_WP_PASSWORD='abcd efgh ijkl mnop qrst uvwx'
wpsync pull              # download posts and images into content/
wpsync open hello-world  # edit a post in Obsidian or VS Code
wpsync diff              # see what push would change
wpsync push              # send the changes to the blog
```

`init` proposes the current directory as the profile's folder; pressing Enter
accepts it. Each post becomes a Markdown file under `content/` with a YAML
header, and its images go in `content/images/`.

## Everyday commands

```console
wpsync profiles                          # list profiles; * marks the current one
wpsync cd myblog                         # go to a profile's folder (after wpsync setup)
wpsync ls                                # local posts, without contacting the blog
wpsync show hello                        # one post's details and issues
wpsync create -o                         # start a new private post and open it
wpsync open idea                         # open a post in your editor
wpsync pull                              # bring changes from the blog
wpsync diff                              # what push would change, read-only
wpsync push hello                        # send one post
wpsync delete hello                      # delete a post, keeping it in .trash/
wpsync move imported/hello.md notes/     # move a post, keeping its image paths
wpsync validate                          # check posts, add missing headers
```

After `wpsync setup`, Tab completes commands, profiles, and post file names.

A new post is private until you set `status: public` in its header. Pull asks
before replacing a file you edited, and push asks before replacing a post that
also changed on WordPress. Push deletes nothing on the blog unless you pass
`-p`, and a deleted post is kept in `.trash/`, where `restore` brings it back.

## Documentation

- [Profiles and credentials](https://github.com/ediril/wpsync/blob/main/docs/profiles.md):
  Application Passwords, profiles, and running commands from anywhere.
- [Post files](https://github.com/ediril/wpsync/blob/main/docs/post-files.md):
  the header and body format, images, starting a post, and opening it in an
  editor.
- [Pull and push](https://github.com/ediril/wpsync/blob/main/docs/push-and-pull.md):
  what each changes, how they protect local and remote work, when they ask,
  and deleting posts.
- [Listing posts and diff](https://github.com/ediril/wpsync/blob/main/docs/listing-and-diff.md):
  `ls`, `show`, issues, and `diff`'s status markers.
- [Development and maintenance](https://github.com/ediril/wpsync/blob/main/docs/development.md):
  testing local changes, switching installs, and releasing.

## Command behavior

Commands accept any unique prefix, such as `wpsync di`. An ambiguous prefix
fails and lists the commands it could mean.

`show`, `open`, `diff`, and `push` take one post by ID, slug, file name, title,
or path. A file name needs no folder: `vibing` or `vibing.md` finds
`content/2019/vibing.md`, looking in the current folder first and then in every
folder under `content/`. A name that matches several files lists them. `pull`
takes an ID, a slug, a file name ending in `.md`, or a path.

Use `wpsync -h` and `wpsync COMMAND -h` for built-in help, and `wpsync --legend`
for the diff and ls symbols. `wpsync -v` and `wpsync --version` print the
installed version.

## License

WPSync is released under the [MIT License](https://github.com/ediril/wpsync/blob/main/LICENSE).
