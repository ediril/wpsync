# Changelog

## Unreleased

### Added

- Filters for `ls`: `-p` / `--public` (including scheduled), `-L` /
  `--published` (synced, public, and not future-dated), `-P` / `--private`,
  `-s` / `--scheduled` (combining with OR), `-i` / `--issues`, `-c` /
  `--category`, `-t` / `--tag`, and an optional subfolder under `content/`
  (combining with AND).
- Tab completion in zsh and bash, installed by `wpsync setup`: commands,
  options, profile names, and the file names of a profile's posts from anywhere
  in its folder, or from any folder after a profile name.
- An optional `subtitle:` header line, synced with the blog's `subtitle` post
  meta field where a plugin provides one. On a blog without that field, push
  sends the post without its subtitle and says so, and the file keeps it.
- Profiles map one local folder to one blog, following HLSync: `init`,
  `map`, `remove`, `root`, `profile`, and `profiles`, stored in
  `~/.wpsync/config.json`, with current-directory inference, a profile-prefix
  override, and an Application Password read from an environment variable.
  `init` checks that the address is a WordPress site without signing in.
- Read and write post files: Markdown under `content/` with a YAML header.
  WPSync rewrites its own fields canonically, keeps other header entries and
  their comments byte for byte, and reports every invalid file and every post
  ID shared by two files at once.
- Convert post content between WordPress and Markdown. Push renders plain HTML
  that WordPress displays as written. Pull reads stored block and classic
  content, uses Pandoc-style attributes and fenced divs only where a post has
  styling plain Markdown cannot express, and checks every conversion against a
  model of what WordPress displays. Anything that would display differently is
  kept as its exact original source, as plain HTML or in a ```` ```{=html} ````
  fence.
  Blank paragraphs and repeated line breaks, used only to force vertical space,
  are left out.
- Post `status` is `public` or `private`, and new files are private. Push
  will publish public posts and never send private ones, except to turn a
  published post that became private into a draft. Pull writes published posts
  as public and drafts, scheduled, pending, and WordPress-private posts as
  private.
- `diff [ID|SLUG]` shows what push would do in HLSync's layout: folders
  before files with posts indented, and status slots for the action, `x` for a
  private post push skips, and whether the post exists only locally (`l`), only
  on WordPress (`r`), or on both. `-a` shows unchanged posts and `-x` private
  ones. It contacts the blog only for changed or new posts, and a new file
  whose slug belongs to a post is a conflict. `ls` lists local posts by ID,
  title, file, and number of issues, fitting the terminal; `ls -l` puts each post's
  file and address on the blog on their own lines. `show ID|SLUG` gives one post's details and lists its
  issues, finding the post by ID, slug, file, or title.
- `pull [ID|SLUG]` brings new posts into `content/imported/<slug>.md` and downloads the
  images they display into `content/images/`, in the same year and month
  folders as WordPress's uploads, referred to relative to each post
  file so Markdown editors preview them. Edited files are replaced, and unlinked
  files are linked with WordPress's changes, only after confirmation or
  `--yes`. A file that WordPress's version would only fill in is linked without
  asking. Pull never restores or deletes local files. Titles are written as
  readers see them, so `&amp;` in a stored title becomes `&`.
  An image whose file is gone from the server, or that comes back as something
  other than an image, is reported, and the post still converts. Later pulls
  add the file if the server has it again.
  Iframes showing uploaded files are checked too.
- `create [FILE] [-t TITLE] [-s SLUG]` starts a private post file under
  `content/`, named after the date and time when no file is given. A post may
  stay untitled; WordPress then uses its ID as its address.
- `open [ID|SLUG]` opens a post's file in Obsidian or VS Code, or without a
  name the post edited last; `create -o` opens the new file at once. The
  editor is chosen with `editor [obsidian|vscode]` and saved in
  `~/.wpsync/config.json`; both ask when no editor is chosen.
- `push [ID|SLUG]` creates and updates posts from changed files, sending only the
  content or the header fields that changed. It writes what WordPress assigned
  back into new files, uploads local images, turns a published post made private
  into a draft, and asks before replacing a remotely changed post or one this
  folder never synced, duplicating a title, converting a block post, or
  creating terms. A slug WordPress changed is a highlighted warning with the
  post's new address.
- `cd [PROFILE]` changes to a profile's folder, through a shell function that
  `setup` adds to `~/.zshrc` or `~/.bashrc`, as in HLSync.
- `validate [ID|SLUG]` checks every post file, or one. It adds a private
  header to a file that has none, titled from its opening `# heading` or its
  file name, and updates the image paths of post files moved since the last
  sync. Then it lists missing images, images outside the profile folder,
  images gone from the blog, and misspelled header keys, exiting 1 when it
  finds any.
- `scripts/publish.sh [--prepare]` builds, checks, and publishes releases to
  PyPI.
- `delete ID|SLUG` deletes a post from the blog, with the library images no
  other post or page uses, after asking, and keeps its file and images in the
  profile folder's `.trash/`. `trash` lists what is there and `restore` brings
  a post back, so the next push creates it again.
- `push -p` / `--prune` deletes posts whose files you deleted the same way,
  saving each post's current version in `.trash/` first, and asks first for a
  post that changed on WordPress since the last sync; `diff -p` previews it.
  Without `-p`, push still deletes nothing.

### Changed

- Whole-folder `ls`, `diff`, `pull`, and `open` (without a name) no longer stop
  on unrelated headerless, invalid, or duplicate-ID files under `content/`: `ls`
  lists them with their issue count, `diff` shows them as `?` with notes, and
  `pull` skips them. Whole-folder `push` and `validate` still validate every
  file, while single-post commands validate only the named post.
- A post changed both locally and on WordPress is no longer a conflict when
  the file already says what the blog shows: `diff` shows it unchanged, and
  push or pull records it without asking or rewriting the file.
- WPSync writes `subtitle:` and `date:` in every post header, blank until
  set, so a new post shows where to fill them in; a blank date means the post
  is dated when push publishes it.
- License WPSync under MIT instead of PolyForm Strict 1.0.0; drop commercial licensing
  and the website's pricing section.
- `create NAME` makes a post's title, slug, and file name from one name: a
  title such as `"Working with AI"` gives the slug and file `working-with-ai`,
  and a slug such as `something-like-this` gives the title "Something like
  this". `-t` and `-s` still set a different title or slug.
- `push` and `pull` exit with status 1 when any post failed, as HLSync does,
  after finishing the other posts. A declined question is not a failure.
- Pull writes a post it has no local file for into `content/imported/`; a post
  pulled before is updated wherever its file is.
- A post file moved by hand keeps its images: its image paths are updated on
  the next `push` or `pull` of it, or `validate`, and `diff` says so. The
  update alone does not count as an edit.
- A public post whose `date` is still ahead waits locally instead of being
  scheduled on WordPress: push skips it, with a note saying until when, and
  the first push on or after its date and time publishes it. `diff -x` shows
  it in the `x` slot.
- Push never updates a post whose slug a new file shares, even with `--yes`; it
  reports the file as failed. `pull` links a file to its post instead.
- A post's `date` can be just a day, `2026-11-10`, or a day and time,
  `2026-11-10 09:30`, in your computer's time zone. WPSync writes dates in
  that local form, leaving off a midnight time and zero seconds.
- `diff`, `push`, and `pull` show paths relative to `content/`, so only its
  subfolders appear as folders.
- `diff` lists the images push would upload under the post that shows them,
  new (`+  l`) or replaced (`~`), and marks a post whose image is missing or
  outside the profile folder with `?`, since push cannot send it. A
  replaced image counts as a change to every post that shows it, so push
  uploads it again and updates those posts even if their files did not change.
- `diff`, `push`, and `pull` say what they are doing as HLSync does, such as
  `Preparing push for profile 'myblog'...` and `Connecting to ...`, and push
  and pull show HLSync's progress bar on a terminal. Status lines, file lines,
  and the bar go to standard error; results go to standard output.
- `push` and `pull` print each file they change as HLSync does, `  + path`,
  `  ~ path`, or `  - path`, uploaded and downloaded images included, with
  `?` for a skipped post and `failed` with the reason for one that cannot be
  sent, and end with `Push complete: N changes.` or `Pull complete: N changes.`
  Pull lists posts deleted on either side after the summary, and push's notes
  report what WordPress changed from what was sent.
- License WPSync under PolyForm Strict 1.0.0.
- `show`, `open`, `diff`, and `push` find a post by its file name without a
  folder, such as `vibing` or `vibing.md`, in any folder under `content/`;
  `pull` does so for a name ending in `.md`.
- Derive versions from Git history like HLSync: `<major>.<work-day>.<increment>`
  starting from `version.json`. The history starts at 1.0.1, so
  releases begin at 1.1 and follow the 1.0.x releases a previous `wpsync`
  project published on PyPI.

### Fixed

- Pushing a header-only edit (or unpublishing) on a moved post whose image
  paths were just updated now saves the updated body checksum instead of
  leaving the post looking modified on the next `diff`.
- A post with an empty `categories` list is put in the blog's WordPress default
  category, as in the WordPress editor, instead of in no category or a
  hardcoded `Uncategorized`.
- Push shows an uploaded GIF at its original size, since the resized copies
  WordPress makes keep only the first frame of an animation.
- Pull downloads the images a post shows when it links a local file that
  already matches the post, instead of leaving them missing unreported.
