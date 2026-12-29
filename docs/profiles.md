# Profiles and credentials

[← WPSync README](../README.md)

## Credentials

WPSync signs in with a WordPress Application Password, which you create in the
WordPress dashboard under **Users > Profile > Application Passwords**.
Application Passwords require the site to use HTTPS.

WPSync reads the password from an environment variable and never stores it. The
variable name comes from the profile name: profile `myblog` reads
`MYBLOG_WP_PASSWORD`. Choose a different variable with `--password-env` when
creating the profile.

## Profiles

A profile maps one local folder to one blog. Profiles are stored in
`~/.wpsync/config.json`. Folders may not overlap between profiles.

From the folder you want to use for the blog:

```console
wpsync init myblog --site https://example.com --username emrah
export MYBLOG_WP_PASSWORD='abcd efgh ijkl mnop qrst uvwx'
wpsync pull
```

`init` checks that the address is a WordPress site and saves the profile
without signing in. It offers the current directory as the profile's folder;
press Enter to accept it, or decline to name another. Use `--local-root PATH`
to name it directly, and omit `-u`/`--username` to be prompted. The username is
your WordPress login name or email address. A blog installed in a subfolder,
such as `https://example.com/blog`, works like any other.

The first `pull` downloads every post and its images (see
[Pulling posts](push-and-pull.md#pulling-posts)). It also says which account
signed in and notes any limits: an account that can edit only its own posts,
such as an Author, does not see other authors' posts.

Commands run inside a profile's folder, or any folder below it, use that
profile automatically. Elsewhere, put the profile name before the command:

```console
wpsync pull              # bring changes from the blog
wpsync myblog pull       # the same, from any directory
wpsync profiles          # list profiles; * marks the current one
wpsync profile --details # show the current profile's settings
wpsync root myblog       # print the profile's folder
wpsync cd myblog         # change to it (after a one-time wpsync setup)
wpsync map --local-root /new/folder   # move the profile to another folder
wpsync remove myblog     # remove the profile only
```

`map` asks for confirmation and only changes the local folder. A different
blog needs its own profile, because synchronization state belongs to one blog.
`remove` deletes only the profile; local files and the blog stay unchanged.

To switch to a profile's folder, run `wpsync setup` once. It adds a small
`wpsync` shell function to `~/.zshrc` or `~/.bashrc`, chosen from `$SHELL`.
Open a new terminal, and then:

```console
wpsync cd myblog   # change to the myblog profile's folder
wpsync cd          # back to the current profile's folder from a subfolder
```

A program cannot change its shell's directory, so `cd` needs that function;
without it, `wpsync cd` explains how to run `setup`. The function only handles
`wpsync cd`; every other command runs `wpsync` unchanged. Running `setup` again
updates the function in place, and a symlinked startup file stays a symlink.
Without setup, `cd "$(wpsync root myblog)"` also works.

The same setup turns on Tab completion. Tab completes commands, options, profile
names, and after a command that takes a post, the file names of that profile's
posts, from anywhere inside the profile's folder:

```console
wpsync push yan<Tab>          # wpsync push yann-lecun-jepa.md
wpsync myblog push yan<Tab>   # the same from any folder
wpsync ls --pri<Tab>          # wpsync ls --private
```

A file name shared by two folders under `content/` is offered as its path, such
as `content/drafts/idea.md`. `restore` completes the names in `.trash/`.
In bash a file name with a space completes only
while what you typed stops before the space. In zsh the completion system must
be loaded before the WPSync lines in `~/.zshrc`, which is usually the case; if
Tab does nothing, add `autoload -U compinit && compinit` above them.
