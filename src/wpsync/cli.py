from __future__ import annotations

import argparse
import os
import posixpath
import shutil
import sys
import time
import unicodedata
from collections import Counter
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path, PurePosixPath
from typing import TextIO

import httpx

from wpsync import __version__
from wpsync.completion import post_names
from wpsync.config import (
    Configuration,
    ConfigurationError,
    ConfigurationStore,
    Profile,
    canonical_local_root,
    default_password_env,
    validate_environment_name,
    validate_profile_name,
)
from wpsync.documents import (
    CONTENT_DIR,
    TRASH_DIR,
    Document,
    DocumentError,
    LocalDocument,
    MissingHeader,
    content_bodies,
    display_path,
    duplicate_id_message,
    format_date,
    headerless_documents,
    name_title,
    post_files,
    scan_folder,
    scan_trash,
    slugify,
    write_document,
)
from wpsync.editors import Editor, EditorError, editor_command, launch
from wpsync.media import Media, post_images
from wpsync.moves import Move, follow_moves
from wpsync.posts import FetchedPost, Post, PostStatus, PostSummary, RemoteState
from wpsync.pull import Puller
from wpsync.push import Pusher
from wpsync.shell import (
    ShellSetupError,
    home_relative,
    install_shell_function,
    login_shell,
    startup_file,
)
from wpsync.state import (
    PostRecord,
    StateError,
    read_media,
    read_records,
)
from wpsync.sync import (
    Action,
    DiffEntry,
    Outcome,
    Selection,
    SelectionError,
    compare,
    image_problems,
    select,
    typo_notes,
)
from wpsync.trash import TrashError, delete_post, restore_post
from wpsync.wordpress.client import WordPressClient, WordPressError, discover_api_root
from wpsync.wordpress.remote import WordPressRemote

COMMANDS = (
    "init",
    "map",
    "remove",
    "root",
    "cd",
    "profile",
    "profiles",
    "editor",
    "create",
    "ls",
    "show",
    "open",
    "diff",
    "pull",
    "push",
    "delete",
    "trash",
    "restore",
    "move",
    "validate",
    "setup",
)
PROFILE_AWARE_COMMANDS = frozenset(
    {
        "map",
        "remove",
        "root",
        "profile",
        "create",
        "ls",
        "show",
        "open",
        "diff",
        "pull",
        "push",
        "delete",
        "trash",
        "restore",
        "move",
        "validate",
    }
)
COMPLETE = "__complete"
"""The hidden command the shell function calls for tab completion."""
POST_COMMANDS = frozenset(
    {"show", "open", "diff", "push", "delete", "pull", "move", "validate"}
)
PROFILE_NAME_COMMANDS = frozenset({"map", "remove", "root", "cd", "profile"})
TIMESTAMP_FORMAT = "%Y-%m-%d-%H%M"
NO_POSTS = "No posts here yet. Run wpsync pull, or add Markdown files under content/."
RESET = "\033[0m"
MARKER_COLORS = {
    "+": "\033[38;5;82m",
    "~": "\033[33m",
    "-": "\033[31m",
    "?": "\033[35m",
    "x": "\033[90m",
    "l": "\033[38;5;51m",
    "r": "\033[38;5;30m",
}
DIRECTORY_COLOR = "\033[38;5;75m"
WARNING_COLOR = "\033[1;33m"
LEGEND = (
    ("+  l", "local only; push creates the post"),
    ("~   ", "on both sides; push updates the post"),
    ("   r", "on WordPress only; push keeps it"),
    ("-  r", "on WordPress only; push -p deletes it"),
    (" x  ", "private, or public and dated later; push skips it"),
    ("l", "local only"),
    ("r", "on WordPress only"),
    (" ", "blank side column: on both sides"),
    ("?", "conflict; push asks first, or cannot send it"),
    ("=", "unchanged"),
    ("x", "private, or dated later"),
    ("/", "folder"),
)
EXCLUDED = (Action.PRIVATE, Action.SCHEDULED)
"""What push skips, shown in diff's exclusion slot."""
HIDDEN_HINTS = {
    Action.PRIVATE: ("private", "-x"),
    Action.SCHEDULED: ("scheduled", "-x"),
    Action.KEPT: ("remote-only", "-a"),
}
LS_LEGEND = (
    ("*", "Public: push publishes it (blank means private)"),
    ("*Jan 1, 2029", "Public, dated later: push publishes it from that date"),
)


class _Session:
    """The process context a command runs in."""

    def __init__(
        self,
        store: ConfigurationStore,
        stdin: TextIO,
        stdout: TextIO,
        progress: TextIO,
        environ: Mapping[str, str],
        transport: httpx.BaseTransport | None,
        launch: Callable[[list[str]], None],
    ) -> None:
        self.store = store
        self.stdin = stdin
        self.stdout = stdout
        self.progress = progress
        """Where status lines, file lines, and the progress bar go: stderr."""
        self.environ = environ
        self.transport = transport
        self.launch = launch

    def ask(self, prompt: str) -> str:
        print(prompt, end="", file=self.stdout, flush=True)
        return self.stdin.readline().strip()

    def confirm(self, prompt: str, *, default: bool) -> bool:
        """Ask a yes/no question. End of input counts as No."""
        while True:
            print(prompt, end="", file=self.stdout, flush=True)
            answer = self.stdin.readline()
            if answer == "":
                print(file=self.stdout)
                return False
            normalized = answer.strip().lower()
            if normalized in {"y", "yes"}:
                return True
            if normalized in {"n", "no"}:
                return False
            if normalized == "":
                return default
            print("Please answer yes or no.", file=self.stdout)

    def status(self, text: str) -> None:
        print(text, file=self.progress, flush=True)

    def password(self, profile: Profile) -> str:
        password = self.environ.get(profile.password_env)
        if not password:
            raise ConfigurationError(f"{profile.password_env} is not set")
        return password


def _resolve_command(value: str) -> str:
    if value in COMMANDS:
        return value
    matches = [command for command in COMMANDS if command.startswith(value)]
    if not matches:
        raise ConfigurationError(f"unknown command '{value}'")
    if len(matches) > 1:
        raise ConfigurationError(f"ambiguous command '{value}': {', '.join(matches)}")
    return matches[0]


def _could_be_command(value: str) -> bool:
    return any(command.startswith(value) for command in COMMANDS)


def _resolve_invocation(arguments: list[str]) -> tuple[list[str], str | None]:
    """Expand command prefixes and split off a leading profile override."""
    if not arguments or arguments[0].startswith("-"):
        return arguments, None
    first = arguments[0]
    if (
        first not in COMMANDS
        and len(arguments) > 1
        and not arguments[1].startswith("-")
        and _could_be_command(arguments[1])
    ):
        command = _resolve_command(arguments[1])
        if command not in PROFILE_AWARE_COMMANDS:
            raise ConfigurationError(
                f"profile prefix '{first}' cannot be used with '{command}'"
            )
        return [command, *arguments[2:]], validate_profile_name(first)
    return [_resolve_command(first), *arguments[1:]], None


def _command_options(command: str | None, used: Sequence[str] = ()) -> list[str]:
    """The option flags a command accepts, skipping any already on the line."""
    parser = build_parser()
    if command is None:
        target = parser
    else:
        subparsers = next(
            action
            for action in parser._actions
            if isinstance(action, argparse._SubParsersAction)
        )
        target = subparsers.choices.get(command)
        if target is None:
            return []
    given = set(used)
    return sorted(
        option
        for action in target._actions
        if not (given & set(action.option_strings))
        for option in action.option_strings
    )


def _complete(words: list[str], session: _Session) -> list[str] | None:
    """Tab completion candidates for the last word; None asks for file names.

    The words before it are read as a command line is, so a profile prefix
    and shortened commands complete as they run. A post completes as its file
    name, from the profile the prefix names or the current directory is in.
    """
    *done, current = words or [""]
    configuration = session.store.load()
    profiles = sorted(configuration.profiles)
    if not done:
        candidates = (
            _command_options(None)
            if current.startswith("-")
            else [*COMMANDS, *profiles]
        )
    elif len(done) == 1 and done[0] in profiles and done[0] not in COMMANDS:
        candidates = sorted(PROFILE_AWARE_COMMANDS)
    else:
        try:
            resolved, prefix = _resolve_invocation(done)
        except ConfigurationError:
            return []
        command, *rest = resolved
        given = [word for word in rest if not word.startswith("-")]
        if current.startswith("-"):
            candidates = _command_options(command, rest)
        elif command == "move" and len(given) == 1:
            return None
        elif command in PROFILE_NAME_COMMANDS and not given and prefix is None:
            candidates = profiles
        elif command in POST_COMMANDS | {"restore"} and not given:
            cwd = Path.cwd().resolve()
            if prefix is not None:
                profile = configuration.profiles.get(prefix)
            else:
                active = configuration.profile_for_path(cwd)
                profile = active[1] if active else None
            if profile is None:
                return []
            folder = TRASH_DIR if command == "restore" else CONTENT_DIR
            candidates = post_names(profile.local_root / folder, cwd)
        else:
            candidates = []
    return [candidate for candidate in candidates if candidate.startswith(current)]


def _profile_argument(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "profile_name",
        nargs="?",
        metavar="PROFILE",
        help="profile; inferred from the current directory when omitted",
    )


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="wpsync",
        description=(
            "Manage WordPress posts as local Markdown files. Run commands inside "
            "a mapped profile folder, or prefix a command with a profile name. "
            "Commands may be shortened to any unique prefix."
        ),
    )
    parser.add_argument("-v", "--version", action="version", version=__version__)
    parser.add_argument(
        "--legend", action="store_true", help="show diff and ls symbols and exit"
    )
    subparsers = parser.add_subparsers(dest="command")

    init = subparsers.add_parser(
        "init",
        help="create a profile that maps a local folder to a blog",
        description=(
            "Create a profile for a WordPress site without signing in. Without "
            "--local-root, offer the current directory. Pull next."
        ),
    )
    init.add_argument("profile_name", metavar="PROFILE", help="new profile name")
    init.add_argument(
        "--site", required=True, help="blog address, such as https://example.com"
    )
    init.add_argument(
        "-u", "--username", help="WordPress username; prompted when omitted"
    )
    init.add_argument(
        "--password-env",
        metavar="NAME",
        help="password environment variable (default: PROFILE_WP_PASSWORD)",
    )
    init.add_argument("--local-root", metavar="PATH", help="local folder for this blog")

    map_parser = subparsers.add_parser(
        "map",
        help="move a profile's local folder",
        usage="wpsync map [PROFILE] [--local-root PATH]\n       wpsync PROFILE map",
        description=(
            "Point a profile at a different local folder after a [y/N] "
            "confirmation. A different blog needs its own profile."
        ),
    )
    _profile_argument(map_parser)
    map_parser.add_argument(
        "--local-root",
        metavar="PATH",
        help="new local folder; defaults to the current directory",
    )

    remove = subparsers.add_parser(
        "remove",
        help="remove a profile",
        usage="wpsync remove [PROFILE]\n       wpsync PROFILE remove",
        description="Remove the profile only; local files and the blog stay unchanged.",
    )
    _profile_argument(remove)

    root = subparsers.add_parser(
        "root",
        help="print a profile's local folder",
        usage="wpsync root [PROFILE]\n       wpsync PROFILE root",
        description=(
            'Print only the local folder, suitable for cd "$(wpsync root PROFILE)".'
        ),
    )
    _profile_argument(root)

    cd = subparsers.add_parser(
        "cd",
        help="change to a profile's local folder (needs 'wpsync setup')",
        usage="wpsync cd [PROFILE]",
        description=(
            "Change the shell's directory to a profile's local folder. A program "
            "cannot change its shell's directory, so this works through the "
            "shell function that 'wpsync setup' installs."
        ),
    )
    _profile_argument(cd)

    profile = subparsers.add_parser(
        "profile",
        help="show the current or named profile",
        usage=(
            "wpsync profile [PROFILE] [--details]\n"
            "       wpsync PROFILE profile [--details]"
        ),
    )
    _profile_argument(profile)
    profile.add_argument(
        "--details",
        action="store_true",
        help="show the site, account, and local folder",
    )

    subparsers.add_parser(
        "profiles",
        help="list profiles",
        description="List profiles; * marks the one containing this directory.",
    )

    editor = subparsers.add_parser(
        "editor",
        help="choose the editor that open uses",
        usage="wpsync editor [obsidian|vscode]",
        description=(
            "Choose the Markdown editor that open uses, saved in "
            "~/.wpsync/config.json. Asks when no editor is named."
        ),
    )
    editor.add_argument(
        "name",
        nargs="?",
        choices=list(Editor),
        metavar="obsidian|vscode",
        help="the editor",
    )

    create = subparsers.add_parser(
        "create",
        help="start a new post file",
        usage=(
            "wpsync create [FILE] [-t TITLE] [-s SLUG] [-o]\n"
            "       wpsync PROFILE create [FILE] [-t TITLE] [-s SLUG] [-o]"
        ),
        description=(
            "Start a private post under content/. Set its status to public when push "
            "should publish it. A post may stay untitled."
        ),
    )
    create.add_argument(
        "file",
        nargs="?",
        metavar="FILE",
        help=(
            'a title, such as "Working with AI", or a slug, such as '
            "working-with-ai; makes the title, slug, and file name under content/. "
            "Without it, an untitled post named from the date and time"
        ),
    )
    create.add_argument("-t", "--title", default="", help="a different title")
    create.add_argument(
        "-o", "--open", action="store_true", help="open the new file in your editor"
    )
    create.add_argument(
        "-s", "--slug", help="a different slug, the post's address on the blog"
    )

    ls = subparsers.add_parser(
        "ls",
        help="list local posts and how many issues each has",
        usage=(
            "wpsync ls [FOLDER] [-l] [-u] [-p] [-P] [-s] [-i] [-c NAME] [-t NAME]\n"
            "       wpsync PROFILE ls [FOLDER] [options]"
        ),
        description=(
            "List the post files in this profile without contacting the blog. On a "
            "terminal, lines are cut to fit instead of wrapping. Visibility flags "
            "(-u, -p, -P, -s) combine with OR; other filters combine with AND."
        ),
    )
    ls.add_argument(
        "folder",
        nargs="?",
        metavar="FOLDER",
        help="only posts under this folder in content/",
    )
    ls.add_argument(
        "-l",
        "--long",
        action="store_true",
        help="show each post's file and URL on their own lines",
    )
    ls.add_argument(
        "-u",
        "--public",
        action="store_true",
        help="only posts with status public (including scheduled)",
    )
    ls.add_argument(
        "-p",
        "--published",
        action="store_true",
        help="only published posts (synced, public, and not future-dated)",
    )
    ls.add_argument(
        "-P",
        "--private",
        action="store_true",
        help="only posts with status private",
    )
    ls.add_argument(
        "-s",
        "--scheduled",
        action="store_true",
        help="only public posts whose date is still ahead",
    )
    ls.add_argument(
        "-i",
        "--issues",
        action="store_true",
        help="only posts with issues",
    )
    ls.add_argument(
        "-c",
        "--category",
        metavar="NAME",
        help="only posts in this category",
    )
    ls.add_argument(
        "-t",
        "--tag",
        metavar="NAME",
        help="only posts with this tag",
    )

    show = subparsers.add_parser(
        "show",
        help="show one post's details and issues",
        usage="wpsync show ID|SLUG\n       wpsync PROFILE show ID|SLUG",
        description=(
            "Show a post's details and what is wrong with it, without contacting "
            "the blog. A title or file also selects a post."
        ),
    )
    show.add_argument("post", metavar="ID|SLUG", help="the post")

    open_parser = subparsers.add_parser(
        "open",
        help="open a post file in your editor",
        usage="wpsync open [ID|SLUG]\n       wpsync PROFILE open [ID|SLUG]",
        description=(
            "Open a post's file in the editor chosen with wpsync editor, asking "
            "first if none is chosen. A title or file also selects the post."
        ),
    )
    open_parser.add_argument(
        "post",
        nargs="?",
        metavar="ID|SLUG",
        help="the post; the one edited last when omitted",
    )

    diff = subparsers.add_parser(
        "diff",
        help="show what push would change",
        usage=(
            "wpsync diff [ID|SLUG] [-a] [-x] [-p]\n"
            "       wpsync PROFILE diff [ID|SLUG] [-a] [-x] [-p]"
        ),
        description=(
            "Show local changes and anything that would stop a push. Contacts the "
            "blog only for changed, new, or, with -p, deleted posts. A title or file "
            "also selects a post."
        ),
    )
    diff.add_argument(
        "post", nargs="?", metavar="ID|SLUG", help="one post; all when omitted"
    )
    diff.add_argument(
        "-a", "--all", action="store_true", help="show every post, unchanged too"
    )
    diff.add_argument(
        "-x",
        "--excluded",
        action="store_true",
        help="also show private and later-dated posts, which push skips",
    )
    diff.add_argument(
        "-p",
        "--prune",
        action="store_true",
        help="show what push -p would delete from the blog",
    )

    push = subparsers.add_parser(
        "push",
        help="send local posts to the blog",
        usage=(
            "wpsync push [ID|SLUG] [-p] [-y]\n"
            "       wpsync PROFILE push [ID|SLUG] [-p] [-y]"
        ),
        description=(
            "Create and update posts on the blog from changed local files. Publishes "
            "public posts and never sends private ones, except to turn a published "
            "post that became private into a draft. Deletes nothing unless -p is "
            "given. A title or file also selects a post; select a deleted file's "
            "post by its ID."
        ),
    )
    push.add_argument(
        "post", nargs="?", metavar="ID|SLUG", help="one post; all when omitted"
    )
    push.add_argument(
        "-p",
        "--prune",
        action="store_true",
        help="delete posts whose files were deleted, keeping them in .trash/",
    )
    push.add_argument(
        "-y", "--yes", action="store_true", help="answer yes to every question"
    )

    delete = subparsers.add_parser(
        "delete",
        help="delete a post from the blog, keeping it in .trash/",
        usage="wpsync delete ID|SLUG [-y]\n       wpsync PROFILE delete ID|SLUG [-y]",
        description=(
            "Delete a post from the blog for good, with the library images no other "
            "post or page uses, and move its file and images into the profile "
            "folder's .trash/, keeping their paths. Asks first. A title or file "
            "also selects the post."
        ),
    )
    delete.add_argument("post", metavar="ID|SLUG", help="the post")
    delete.add_argument(
        "-y", "--yes", action="store_true", help="delete without asking"
    )

    subparsers.add_parser(
        "trash",
        help="list the posts in .trash/",
        usage="wpsync trash\n       wpsync PROFILE trash",
        description="List deleted posts kept in .trash/, without contacting the blog.",
    )

    restore = subparsers.add_parser(
        "restore",
        help="bring a post back from .trash/",
        usage="wpsync restore ID|SLUG\n       wpsync PROFILE restore ID|SLUG",
        description=(
            "Move a post and its images from .trash/ back where they were, as a new "
            "post: the next push creates it on the blog. A title or file also "
            "selects the post."
        ),
    )
    restore.add_argument("post", metavar="ID|SLUG", help="the post")

    pull = subparsers.add_parser(
        "pull",
        help="bring posts from the blog into local files",
        usage="wpsync pull [ID|SLUG] [-y]\n       wpsync PROFILE pull [ID|SLUG] [-y]",
        description=(
            "Create and update local post files from the blog and download their "
            "images. Local edits are never overwritten without asking. A file also "
            "selects a post."
        ),
    )
    pull.add_argument(
        "post", nargs="?", metavar="ID|SLUG", help="one post; all when omitted"
    )
    pull.add_argument(
        "-y", "--yes", action="store_true", help="answer yes to every question"
    )

    move = subparsers.add_parser(
        "move",
        help="move a post or a folder of posts, keeping their image paths",
        usage=(
            "wpsync move POST|FOLDER DESTINATION\n"
            "       wpsync PROFILE move POST|FOLDER DESTINATION"
        ),
        description=(
            "Move a post file, or a folder under content/, and update the moved "
            "posts' relative image paths so they still show the same images. "
            "Into DESTINATION when it is a folder; a post may also be renamed to "
            "a .md file. Never replaces an existing file or folder."
        ),
    )
    move.add_argument("source", metavar="POST|FOLDER", help="a post or a folder")
    move.add_argument("destination", metavar="DESTINATION", help="where it goes")

    validate = subparsers.add_parser(
        "validate",
        help="check post files, adding missing headers and fixing moved images",
        usage="wpsync validate [ID|SLUG]\n       wpsync PROFILE validate [ID|SLUG]",
        description=(
            "Add a header to post files that have none, with the title from "
            "an opening '# heading' or else the file name, and status private. "
            "Update the image paths of post files moved since the last sync. "
            "Then report what push could not send or the blog no longer has: "
            "missing images, images outside the profile folder, files gone from "
            "the blog, and misspelled header keys. Exits 1 when something is "
            "wrong. Works offline. A title or file also selects a post."
        ),
    )
    validate.add_argument(
        "post", nargs="?", metavar="ID|SLUG", help="one post; all when omitted"
    )

    subparsers.add_parser(
        "setup",
        help="enable 'wpsync cd' in your zsh or bash startup file",
        description=(
            "Add a small wpsync shell function to ~/.zshrc or ~/.bashrc, "
            "chosen from $SHELL, so 'wpsync cd PROFILE' changes directory. "
            "Running it again updates the function in place."
        ),
    )
    return parser


def _resolve_profile(
    arguments: argparse.Namespace, configuration: Configuration
) -> tuple[str, Profile]:
    prefix = arguments.profile_prefix
    positional = getattr(arguments, "profile_name", None)
    if prefix is not None and positional is not None:
        raise ConfigurationError(
            "profile was specified both before the command and as an argument"
        )
    name = prefix or positional
    if name is None:
        active = configuration.profile_for_path(Path.cwd().resolve())
        if active is None:
            raise ConfigurationError(
                "current directory is not inside a mapped profile; prefix the "
                "command with a profile (wpsync PROFILE COMMAND)"
            )
        return active
    name = validate_profile_name(name)
    if name not in configuration.profiles:
        raise ConfigurationError(f"profile '{name}' does not exist")
    return name, configuration.profiles[name]


def _normalize_site(site: str) -> str:
    site = site.strip()
    if "://" not in site:
        site = f"https://{site}"
    url = httpx.URL(site)
    if url.scheme not in {"http", "https"} or not url.host:
        raise ConfigurationError(f"'{site}' is not an http or https address")
    return site


def _sign_in(client: WordPressClient, profile: Profile) -> list[str]:
    """Check the account can sync, and describe what limits it."""
    user = client.current_user()
    capabilities = user.get("capabilities", {})
    if not capabilities.get("edit_posts"):
        raise WordPressError(
            f"'{profile.username}' cannot edit posts on {profile.site}"
        )
    roles = ", ".join(user.get("roles", [])) or "no role"
    lines = [f"Signed in to {profile.site} as '{profile.username}' ({roles})."]
    if not capabilities.get("edit_others_posts"):
        lines.append(
            "Note: this account can edit only its own posts, so posts by other "
            "authors are not pulled."
        )
    if not capabilities.get("unfiltered_html"):
        lines.append(
            "Note: this account lacks unfiltered_html, so WordPress removes "
            "markup such as iframes and scripts from saved posts."
        )
    return lines


def _init(arguments: argparse.Namespace, session: _Session) -> str:
    name = validate_profile_name(arguments.profile_name)
    configuration = session.store.load()
    if name in configuration.profiles:
        raise ConfigurationError(f"profile '{name}' already exists")
    site = _normalize_site(arguments.site)
    api_root = discover_api_root(site, session.transport)
    password_env = (
        validate_environment_name(arguments.password_env)
        if arguments.password_env
        else default_password_env(name)
    )
    username = arguments.username or session.ask("WordPress username: ")
    if not username:
        raise ConfigurationError("a WordPress username is required")
    if arguments.local_root is not None:
        local_root = canonical_local_root(arguments.local_root)
    else:
        current = canonical_local_root(Path.cwd())
        if session.confirm(
            f"Map current directory '{current}' to {site}? [Y/n] ", default=True
        ):
            local_root = current
        else:
            supplied = session.ask("What local folder should be mapped instead? ")
            if not supplied:
                raise ConfigurationError("a local folder is required; use --local-root")
            local_root = canonical_local_root(supplied)
    configuration.check_root(name, local_root)
    configuration.add(name, Profile(site, api_root, username, password_env, local_root))
    session.store.save(configuration)
    step = "run wpsync pull"
    if not session.environ.get(password_env):
        step = f"set {password_env} to an Application Password, then {step}"
    return f"Created profile '{name}': '{local_root}' maps to {site}.\nNext: {step}."


def _map(arguments: argparse.Namespace, session: _Session) -> str:
    configuration = session.store.load()
    name, profile = _resolve_profile(arguments, configuration)
    local_root = canonical_local_root(arguments.local_root or Path.cwd())
    if local_root == profile.local_root:
        return f"Profile '{name}' already uses '{local_root}'."
    configuration.remap(name, local_root)
    prompt = (
        f"Change profile '{name}' local folder from '{profile.local_root}' "
        f"to '{local_root}'? [y/N] "
    )
    if not session.confirm(prompt, default=False):
        return f"Profile '{name}' is unchanged."
    session.store.save(configuration)
    return f"Mapped '{local_root}' to {profile.site}."


def _remove(arguments: argparse.Namespace, session: _Session) -> str:
    configuration = session.store.load()
    name, _ = _resolve_profile(arguments, configuration)
    del configuration.profiles[name]
    session.store.save(configuration)
    return f"Removed profile '{name}'. Local files and the blog are unchanged."


def _root(arguments: argparse.Namespace, session: _Session) -> str:
    _, profile = _resolve_profile(arguments, session.store.load())
    return os.fspath(profile.local_root)


def _cd(arguments: argparse.Namespace, session: _Session) -> str:
    raise ConfigurationError(
        "cd needs the shell function; run 'wpsync setup', then open a new terminal"
    )


def _setup(arguments: argparse.Namespace, session: _Session) -> str:
    try:
        path = startup_file(session.environ)
        replaced = install_shell_function(path, login_shell(session.environ))
    except ShellSetupError as error:
        raise ConfigurationError(str(error)) from error
    except OSError as error:
        raise ConfigurationError(f"could not update {path}: {error}") from error
    home = Path(session.environ.get("HOME") or Path.home())
    shown = home_relative(path, home)
    action = "Updated" if replaced else "Added"
    return (
        f"{action} the wpsync shell function in {shown}.\n"
        f"Open a new terminal, or run: source {shown}\n"
        "Then 'wpsync cd PROFILE' changes to that profile's local folder, and Tab "
        "completes commands, profiles, and post file names."
    )


def _profile(arguments: argparse.Namespace, session: _Session) -> str:
    configuration = session.store.load()
    if arguments.profile_prefix is None and arguments.profile_name is None:
        active = configuration.profile_for_path(Path.cwd().resolve())
        if active is None:
            return "No active profile. Use wpsync PROFILE COMMAND."
        name, profile = active
    else:
        name, profile = _resolve_profile(arguments, configuration)
    if not arguments.details:
        return name
    return "\n".join(
        (
            f"Profile '{name}':",
            f"  Site: {profile.site}",
            f"  REST API: {profile.api_root}",
            f"  Username: {profile.username}",
            f"  Password env: {profile.password_env}",
            f"  Local root: {profile.local_root}",
        )
    )


def _profiles(arguments: argparse.Namespace, session: _Session) -> str:
    configuration = session.store.load()
    if not configuration.profiles:
        return "No profiles configured."
    active = configuration.profile_for_path(Path.cwd().resolve())
    active_name = active[0] if active else None
    return "\n".join(
        f"{'*' if name == active_name else ' '} {name}"
        for name in sorted(configuration.profiles)
    )


def _use_color(stream: TextIO, environ: Mapping[str, str]) -> bool:
    if "NO_COLOR" in environ:
        return False
    is_terminal = getattr(stream, "isatty", None)
    return bool(is_terminal and is_terminal())


def _paint(text: str, color: bool) -> str:
    if not color:
        return text
    return "".join(
        f"{MARKER_COLORS[char]}{char}{RESET}" if char in MARKER_COLORS else char
        for char in text
    )


def _legend(session: _Session) -> str:
    color = _use_color(session.stdout, session.environ)
    lines = ["Diff legend:"]
    for marker, meaning in LEGEND:
        if marker == "/":
            shown = f"{DIRECTORY_COLOR}/{RESET}" if color else marker
        else:
            shown = _paint(marker, color)
        lines.append(f"  {shown}  {meaning}")
    lines.append("ls legend:")
    width = max(len(marker) for marker, _ in LS_LEGEND)
    lines.extend(f"  {marker:<{width}}  {meaning}" for marker, meaning in LS_LEGEND)
    return "\n".join(lines)


class _LazyRemote:
    """Connects to the blog only if a command turns out to need it."""

    def __init__(self, profile: Profile, session: _Session) -> None:
        self.profile = profile
        self.session = session
        self.client: WordPressClient | None = None
        self.posts: WordPressRemote | None = None

    def connect(self) -> WordPressClient:
        if self.client is None:
            self.session.status(f"Connecting to {self.profile.site}...")
            self.client = WordPressClient(
                self.profile.api_root,
                self.profile.username,
                self.session.password(self.profile),
                self.session.transport,
            )
        return self.client

    def post_states(self, ids: list[str]) -> dict[str, RemoteState]:
        return self.connect().post_states(ids)

    def post_summaries(self) -> list[PostSummary]:
        return self.connect().post_summaries()

    def wordpress(self) -> WordPressRemote:
        """The blog's posts and media, connecting first if needed."""
        if self.posts is None:
            self.posts = WordPressRemote(self.connect(), self.session.transport)
        return self.posts

    def fetch_posts(self, ids: list[str]) -> list[FetchedPost]:
        return self.wordpress().fetch_posts(ids)

    def render(self, markdown: str, media: Media) -> str:
        return self.wordpress().render(markdown, media)

    def keeps_display(self, sent: str, stored: str) -> bool:
        return self.wordpress().keeps_display(sent, stored)

    def close(self) -> None:
        if self.posts is not None:
            self.posts.close()
        if self.client is not None:
            self.client.http.close()


def _profile_name(arguments: argparse.Namespace, session: _Session) -> str:
    return _resolve_profile(arguments, session.store.load())[0]


def _profile_root(
    arguments: argparse.Namespace, session: _Session
) -> tuple[Profile, Path]:
    _, profile = _resolve_profile(arguments, session.store.load())
    base = profile.local_root if arguments.profile_prefix else Path.cwd().resolve()
    return profile, base


def _create(arguments: argparse.Namespace, session: _Session) -> str:
    profile, _ = _profile_root(arguments, session)
    root = profile.local_root
    title, slug = arguments.title, arguments.slug or ""
    if arguments.file is None:
        relative = _timestamp_file(root, datetime.now())
    else:
        relative, named_title, named_slug = _named_post(arguments.file)
        title, slug = title or named_title, slug or named_slug
    if slug:
        users = [
            item.path
            for item in scan_folder(root).documents
            if item.document.post.slug == slug
        ]
        if users:
            raise SelectionError(f"slug '{slug}' is used by {users[0]}")
    path = root / relative
    if path.exists():
        raise SelectionError(f"{relative} already exists")
    write_document(path, Document(None, Post(title=title, slug=slug)))
    created = f"Created {relative} (private; set status: public to publish it)."
    if arguments.open:
        return f"{created}\n{_open_file(session, root, relative)}"
    return created


def _timestamp_file(root: Path, now: datetime) -> PurePosixPath:
    """A free file name under the posts folder from the current time."""
    stem = now.strftime(TIMESTAMP_FORMAT)
    for name in (stem, *(f"{stem}-{n}" for n in range(2, 100))):
        relative = PurePosixPath(CONTENT_DIR, f"{name}.md")
        if not (root / relative).exists():
            return relative
    raise SelectionError(f"too many posts named {stem} in {CONTENT_DIR}/")


def _named_post(name: str) -> tuple[PurePosixPath, str, str]:
    """A new post's file, title, and slug from the name given to create.

    A name already in slug form is the file name and slug, and its words make the
    title; any other name is the title, and its slug names the file.
    """
    folder, _, last = name.removesuffix(".md").rpartition("/")
    slug = slugify(last)
    title = name_title(last)
    if not slug or ".." in folder.split("/") or folder.startswith("/"):
        raise SelectionError(f"'{name}' does not make a file name")
    return PurePosixPath(CONTENT_DIR, folder, f"{slug}.md"), title, slug


@dataclass(frozen=True)
class _ListItem:
    post_id: str | None
    path: Path
    public: str
    title: str
    issues: int
    details: list[str]
    post: Post | None = None


def _ls_folder(folder: str, root: Path, base: Path) -> Path:
    """Resolve an ls folder filter under content/."""
    content = (root / CONTENT_DIR).resolve()
    candidate = (base / folder).resolve()
    if candidate.is_dir() and candidate.is_relative_to(content):
        return candidate
    if (
        base != content
        and not folder.startswith("/")
        and ".." not in PurePosixPath(folder).parts
    ):
        under_content = (content / folder).resolve()
        if under_content.is_dir() and under_content.is_relative_to(content):
            return under_content
    raise SelectionError(f"{folder} is not a folder under {CONTENT_DIR}/")


def _matches_ls_filters(
    item: _ListItem,
    arguments: argparse.Namespace,
    *,
    root: Path,
    folder: Path | None,
    now: datetime,
) -> bool:
    if folder is not None and not (root / item.path).resolve().is_relative_to(folder):
        return False
    if arguments.issues and not item.issues:
        return False
    post = item.post
    if any(
        (arguments.public, arguments.published, arguments.private, arguments.scheduled)
    ):
        if post is None:
            return False
        is_public = post.status is PostStatus.PUBLIC
        is_future = post.date is not None and post.date > now
        matched = (
            (arguments.public and is_public)
            or (
                arguments.published
                and item.post_id is not None
                and is_public
                and not is_future
            )
            or (arguments.private and post.status is PostStatus.PRIVATE)
            or (arguments.scheduled and is_public and is_future)
        )
        if not matched:
            return False
    if arguments.category is not None:
        wanted = arguments.category.casefold()
        if post is None or wanted not in {c.casefold() for c in post.categories}:
            return False
    if arguments.tag is not None:
        wanted = arguments.tag.casefold()
        if post is None or wanted not in {t.casefold() for t in post.tags}:
            return False
    return True


def _ls(arguments: argparse.Namespace, session: _Session) -> str:
    profile, base = _profile_root(arguments, session)
    root = profile.local_root
    folder = (
        _ls_folder(arguments.folder, root, base)
        if arguments.folder is not None
        else None
    )
    scan = scan_folder(root)
    if not scan.documents and not scan.errors:
        return NO_POSTS

    def order(item: _ListItem) -> tuple:
        post_id = item.post_id
        return (
            post_id is None,
            int(post_id) if post_id and post_id.isdigit() else 0,
            str(item.path),
        )

    records = read_records(root, profile.api_root)
    heading = "Title" if arguments.long else "Title (file)"
    now = datetime.now(UTC)
    entries: list[_ListItem] = []
    for item in scan.documents:
        post = item.document.post
        post_id = item.document.post_id
        record = records.get(post_id) if post_id else None
        missing = record.missing_files if record else ()
        issues = len(missing) + (1 if post_id in scan.duplicate_ids else 0)
        extra = [str(item.path), *([record.url] if record else [])]
        entries.append(
            _ListItem(
                post_id,
                item.path,
                _public(post, now),
                post.title or "(no title)",
                issues,
                extra,
                post,
            )
        )
    for path, error in scan.errors.items():
        label = (
            "(no header)" if isinstance(error, MissingHeader) else "(invalid header)"
        )
        entries.append(_ListItem(None, path, "", label, 1, [str(path)]))

    filtered = [
        entry
        for entry in entries
        if _matches_ls_filters(entry, arguments, root=root, folder=folder, now=now)
    ]
    if not filtered:
        return "No matching posts."

    rows = [("ID", "Public", "Issues", heading)]
    details: list[list[str]] = [[]]
    for entry in sorted(filtered, key=order):
        shown_id = entry.post_id or "-"
        issues = str(entry.issues) if entry.issues else "-"
        if arguments.long:
            rows.append((shown_id, entry.public, issues, entry.title))
            details.append(entry.details)
        else:
            name = PurePosixPath(entry.path).relative_to(CONTENT_DIR)
            rows.append((shown_id, entry.public, issues, f"{entry.title} ({name})"))
            details.append([])
    widths = [max(len(row[i]) for row in rows) for i in range(3)]
    indent = " " * (sum(widths) + 6)
    lines = []
    for (post_id, public, issues, title), extra in zip(rows, details, strict=True):
        lines.append(
            f"{post_id:>{widths[0]}}  {public:<{widths[1]}}  "
            f"{issues:<{widths[2]}}  {title}"
        )
        lines.extend(indent + line for line in extra)
    is_terminal = getattr(session.stdout, "isatty", None)
    if is_terminal and is_terminal():
        columns = shutil.get_terminal_size().columns
        lines = [_fit(line, columns) for line in lines]
    return "\n".join(lines)


def _public(post: Post, now: datetime) -> str:
    """The Public column: a mark, before the date for a post not yet shown."""
    if post.status is not PostStatus.PUBLIC:
        return ""
    if post.date is None or post.date <= now:
        return "*"
    return f"*{post.date:%b} {post.date.day}, {post.date.year}"


def _cells(character: str) -> int:
    """How many terminal columns a character takes."""
    if unicodedata.category(character) in ("Mn", "Me"):
        return 0
    return 2 if unicodedata.east_asian_width(character) in ("W", "F") else 1


def _fit(line: str, columns: int) -> str:
    """Cut a line to the terminal's width, so that it does not wrap."""
    if sum(map(_cells, line)) <= columns:
        return line
    kept, used = [], 0
    for character in line:
        used += _cells(character)
        if used > columns - 1:
            break
        kept.append(character)
    return "".join(kept) + "…"


def _one_post(
    arguments: argparse.Namespace, session: _Session
) -> tuple[Profile, LocalDocument, dict[str, PostRecord]]:
    """The profile, the file of the post a command names, and the records."""
    profile, base = _profile_root(arguments, session)
    root = profile.local_root
    records = read_records(root, profile.api_root)
    scan = scan_folder(root)
    selection = select(
        arguments.post,
        scan.documents,
        records,
        root=root,
        base=base,
        errors=scan.errors,
        duplicate_ids=scan.duplicate_ids,
    )
    if not selection.documents:
        raise SelectionError(f"post {arguments.post} has no local file")
    return profile, selection.documents[0], records


def _show(arguments: argparse.Namespace, session: _Session) -> str:
    _, item, records = _one_post(arguments, session)
    post = item.document.post
    post_id = item.document.post_id
    record = records.get(post_id) if post_id else None
    missing = record.missing_files if record else ()
    fields = (
        ("ID", post_id or "-"),
        ("Title", post.title or "(no title)"),
        ("Slug", post.slug or "-"),
        ("Status", post.status.value),
        ("Date", format_date(post.date) if post.date else "-"),
        ("Categories", ", ".join(post.categories) or "-"),
        ("Tags", ", ".join(post.tags) or "-"),
        ("File", str(item.path)),
        ("URL", record.url if record else "-"),
        ("Issues", str(len(missing)) if missing else "-"),
    )
    lines = [f"{name + ':':<12}{value}" for name, value in fields]
    lines.extend(f"  missing file: {url}" for url in missing)
    return "\n".join(lines)


def _diff(arguments: argparse.Namespace, session: _Session) -> str:
    profile, base = _profile_root(arguments, session)
    root = profile.local_root
    scan = scan_folder(root)
    records = read_records(root, profile.api_root)
    problem_entries: list[DiffEntry] = []
    problem_notes: list[str] = []
    if arguments.post is None:
        documents = [
            item
            for item in scan.documents
            if item.document.post_id not in scan.duplicate_ids
        ]
        compare_records = {
            post_id: record
            for post_id, record in records.items()
            if post_id not in scan.duplicate_ids
        }
        for path, error in sorted(scan.errors.items()):
            problem_entries.append(
                DiffEntry(Action.CONFLICT, "l", None, PurePosixPath(path.as_posix()))
            )
            problem_notes.append(f"{display_path(path)}: {error}")
        for post_id, paths in sorted(scan.duplicate_ids.items()):
            presence = "" if post_id in records else "l"
            for path in paths:
                problem_entries.append(
                    DiffEntry(
                        Action.CONFLICT,
                        presence,
                        post_id,
                        PurePosixPath(path.as_posix()),
                    )
                )
            problem_notes.append(duplicate_id_message(post_id, paths))
    else:
        documents = scan.documents
        compare_records = records
    chosen = select(
        arguments.post,
        documents,
        compare_records,
        root=root,
        base=base,
        errors=scan.errors,
        duplicate_ids=scan.duplicate_ids,
    )
    # Preview what push does first: update the image paths of moved posts.
    followed = follow_moves(
        root,
        profile.api_root,
        documents,
        compare_records,
        scope=_push_scope(arguments.post, chosen),
        save=False,
    )
    selection = select(
        arguments.post, followed.documents, followed.records, root=root, base=base
    )
    session.status(
        f"Checking differences for profile '{_profile_name(arguments, session)}'..."
    )
    session.status("Comparing local and remote posts...")
    remote = _LazyRemote(profile, session)
    try:
        result = compare(
            selection,
            remote,
            root=root,
            media=read_media(root, profile.api_root),
            now=datetime.now(UTC),
            prune=arguments.prune,
        )
    finally:
        remote.close()
    entries = [*result.entries, *problem_entries]
    if not entries:
        return NO_POSTS
    color = _use_color(session.stdout, session.environ)
    shown, hidden = [], Counter()
    for entry in entries:
        visible = (
            arguments.all
            or entry.action not in (Action.UNCHANGED, *EXCLUDED, Action.KEPT)
            or (entry.action in EXCLUDED and arguments.excluded)
        )
        if visible:
            shown.append(entry)
        elif entry.action in HIDDEN_HINTS:
            hidden[entry.action] += 1
    lines = _diff_tree(shown, color)
    if not shown:
        lines.append("No local changes.")
    if hidden:
        counts = [
            f"{hidden[action]} {name} (try using {flag})"
            for action, (name, flag) in HIDDEN_HINTS.items()
            if hidden[action]
        ]
        lines.append(f"Not shown: {', '.join(counts)}")
    lines.extend(f"Note: {note}" for note in [*problem_notes, *result.notes])
    moves = _move_notes(followed.moves, done="push will update")
    lines.extend(f"Note: {note}" for note in moves)
    return "\n".join(lines)


def _diff_tree(entries: list[DiffEntry], color: bool) -> list[str]:
    """HLSync's diff layout: status slots, then folders before files, indented."""

    def order(entry: DiffEntry) -> list[tuple[int, str]]:
        *folders, name = PurePosixPath(display_path(entry.path)).parts
        return [(0, folder) for folder in folders] + [(1, name)]

    lines: list[str] = []
    opened: tuple[str, ...] = ()
    for entry in sorted(entries, key=order):
        *folders, name = PurePosixPath(display_path(entry.path)).parts
        common = 0
        while common < min(len(opened), len(folders)) and (
            opened[common] == folders[common]
        ):
            common += 1
        for depth in range(common, len(folders)):
            folder = f"{folders[depth]}/"
            if color:
                folder = f"{DIRECTORY_COLOR}{folder}{RESET}"
            lines.append(f"     {'  ' * depth}{folder}")
        opened = tuple(folders)
        lines.append(
            _status_line(entry.action, entry.presence, name, len(folders), color)
        )
        # An image goes under the post that shows it, as the post refers to it.
        for image in entry.images:
            source = posixpath.relpath(image.path, entry.path.parent)
            presence = "l" if image.action is Action.NEW else ""
            lines.append(
                _status_line(image.action, presence, source, len(folders) + 1, color)
            )
    return lines


def _status_line(
    entry_action: Action, entry_presence: str, name: str, depth: int, color: bool
) -> str:
    """Action, exclusion, and presence slots, as HLSync shows them."""
    excluded = entry_action in EXCLUDED
    action = " " if excluded else entry_action.value
    exclusion = "x" if excluded else " "
    presence = entry_presence or " "
    status = f"{action}{exclusion} {presence}"
    if not color:
        return f"{status} {'  ' * depth}{name}"
    style = MARKER_COLORS.get(action) or MARKER_COLORS.get(presence)
    painted = f"{style}{name}{RESET}" if style else name
    return f"{_paint(status, color)} {'  ' * depth}{painted}"


def _pull_target(
    selector: str | None,
    documents: list[LocalDocument],
    root: Path,
    base: Path,
    *,
    errors: Mapping[Path, DocumentError] | None = None,
    duplicate_ids: Mapping[str, tuple[Path, ...]] | None = None,
) -> tuple[list[str] | None, str | None]:
    """The post IDs or slug a pull selector names; a slug may be remote only."""
    if selector is None:
        return None, None
    if selector.isdigit():
        if duplicate_ids and selector in duplicate_ids:
            raise DocumentError(
                duplicate_id_message(selector, duplicate_ids[selector])
            )
        return [selector], None
    if "/" in selector or selector.endswith(".md"):
        chosen = select(
            selector,
            documents,
            {},
            root=root,
            base=base,
            errors=errors,
            duplicate_ids=duplicate_ids,
        ).documents
        post_id = chosen[0].document.post_id
        if post_id is None:
            raise SelectionError(
                f"{selector} is not linked to a post yet; push it first"
            )
        return [post_id], None
    local = [d for d in documents if d.document.post.slug == selector]
    if local and local[0].document.post_id:
        post_id = local[0].document.post_id
        if duplicate_ids and post_id in duplicate_ids:
            raise DocumentError(duplicate_id_message(post_id, duplicate_ids[post_id]))
        return [post_id], None
    return None, selector


def _open(arguments: argparse.Namespace, session: _Session) -> str:
    if arguments.post is not None:
        profile, item, _ = _one_post(arguments, session)
        return _open_file(session, profile.local_root, PurePosixPath(item.path))
    # Without a name, the post edited last: the one just created when -o was
    # forgotten, or the one being worked on.
    profile, _ = _profile_root(arguments, session)
    root = profile.local_root
    files = post_files(root / CONTENT_DIR)
    if not files:
        raise SelectionError(NO_POSTS)
    latest = max(files, key=lambda path: path.stat().st_mtime)
    return _open_file(session, root, PurePosixPath(latest.relative_to(root).as_posix()))


def _open_file(session: _Session, root: Path, relative: PurePosixPath) -> str:
    configuration = session.store.load()
    editor = configuration.editor
    if editor is None:
        editor = _ask_editor(session)
        configuration.editor = editor
        session.store.save(configuration)
    session.launch(editor_command(editor, root, root / relative))
    return f"Opened {relative} in {editor.label}."


def _delete(arguments: argparse.Namespace, session: _Session) -> str:
    profile, item, records = _one_post(arguments, session)
    root = profile.local_root
    path = PurePosixPath(item.path)
    post_id = item.document.post_id
    record = records.get(post_id) if post_id else None
    if post_id is not None and record is None:
        raise SelectionError(
            f"{path} has id {post_id} but was never synced here; pull it first"
        )
    confirm = _confirmer(session, arguments.yes)
    declined = "Nothing deleted." + (
        "" if arguments.yes else " Rerun with --yes to delete it."
    )
    if record is None:
        if not confirm(f"{path} is not on WordPress. Move it to {TRASH_DIR}/?"):
            return declined
        deleted = delete_post(
            root, profile.api_root, None, None, path, item.document, on_disk=True
        )
        return f"Moved {path} to {deleted.trashed}."
    post_id = record.post_id
    lazy = _LazyRemote(profile, session)
    remote: WordPressRemote | None = None
    try:
        state = lazy.post_states([post_id]).get(post_id)
        title = item.document.post.title
        question = (
            f"Delete #{post_id} {title!r} from WordPress for good, with its "
            f"comments? The file moves to {TRASH_DIR}/."
        )
        if state is None:
            question = (
                f"#{post_id} is already gone from WordPress. "
                f"Move {path} to {TRASH_DIR}/?"
            )
        elif state.fingerprint != record.remote_fingerprint:
            question = (
                f"#{post_id} changed on WordPress since the last sync. {question}"
            )
        if not confirm(question):
            return declined
        if state is not None:
            remote = WordPressRemote(lazy.connect(), session.transport)
        deleted = delete_post(
            root, profile.api_root, remote, post_id, path, item.document, on_disk=True
        )
    finally:
        if remote is not None:
            remote.close()
        lazy.close()
    moved = f"moved {path} to {deleted.trashed}"
    if remote is None:
        return f"#{post_id} was already gone from WordPress; {moved}."
    images = ""
    if deleted.media:
        count = len(deleted.media)
        images = f", with {count} image{'s' * (count != 1)}"
    return f"Deleted #{post_id} from WordPress{images}; {moved}."


def _trash(arguments: argparse.Namespace, session: _Session) -> str:
    profile, _ = _profile_root(arguments, session)
    items = scan_trash(profile.local_root)
    if not items:
        return "The trash is empty."
    width = max(len("ID"), *(len(item.document.post_id or "-") for item in items))
    lines = [f"{'ID':>{width}}  Title (restores to)"]
    for item in items:
        post = item.document.post
        original = PurePosixPath(item.path).relative_to(TRASH_DIR)
        lines.append(
            f"{item.document.post_id or '-':>{width}}  "
            f"{post.title or '(no title)'} ({original})"
        )
    return "\n".join(lines)


def _restore(arguments: argparse.Namespace, session: _Session) -> str:
    profile, base = _profile_root(arguments, session)
    root = profile.local_root
    selection = select(arguments.post, scan_trash(root), {}, root=root, base=base)
    if not selection.documents:
        raise SelectionError(f"post {arguments.post} is not in the trash")
    item = selection.documents[0]
    original = restore_post(root, item)
    if item.document.post_id and item.document.post.status is PostStatus.PUBLIC:
        return f"Restored {original}; push puts it back on the blog."
    return f"Restored {original}."


def _editor(arguments: argparse.Namespace, session: _Session) -> str:
    editor = Editor(arguments.name) if arguments.name else _ask_editor(session)
    configuration = session.store.load()
    configuration.editor = editor
    session.store.save(configuration)
    return f"wpsync open now uses {editor.label}."


def _ask_editor(session: _Session) -> Editor:
    if not getattr(session.stdin, "isatty", lambda: False)():
        raise EditorError("no editor chosen; run wpsync editor obsidian|vscode")
    editors = list(Editor)
    print("Open posts with:", file=session.stdout)
    for number, editor in enumerate(editors, 1):
        print(f"  {number}) {editor.label}", file=session.stdout)
    other = len(editors) + 1
    print(f"  {other}) Other", file=session.stdout)
    while True:
        answer = session.ask(f"Choose 1-{other}: ")
        if not answer:
            raise EditorError("no editor chosen")
        if answer == str(other):
            raise EditorError("only Obsidian and VS Code are supported for now")
        if answer.isdigit() and 1 <= int(answer) < other:
            return editors[int(answer) - 1]


def _confirmer(session: _Session, yes: bool) -> Callable[[str], bool]:
    def confirm(question: str) -> bool:
        # Without a terminal nobody can answer, so the question counts as No.
        if yes:
            return True
        interactive = getattr(session.stdin, "isatty", lambda: False)()
        return interactive and session.confirm(f"{question} [y/N] ", default=False)

    return confirm


class _Progress:
    """Push and pull's file lines, with HLSync's progress bar on a terminal."""

    def __init__(self, session: _Session) -> None:
        self.output = session.progress
        self.color = _use_color(self.output, session.environ)
        isatty = getattr(self.output, "isatty", lambda: False)
        self.terminal = isatty() and session.environ.get("TERM") != "dumb"
        self.total = 0
        self.done = 0
        self.failed = 0
        self.unit = ""
        self.visible = False
        self.last_draw = 0.0

    def start(self, total: int, unit: str) -> None:
        self.total, self.unit = total, unit
        self.draw(force=True)

    def step(self) -> None:
        self.done += 1
        self.draw()

    def report(self, outcome: Outcome, *, step: bool = False) -> None:
        self.clear()
        if outcome.failure:
            self.failed += 1
            line = f"failed  {display_path(outcome.path)}: {outcome.failure}"
            line = f"{MARKER_COLORS['-']}{line}{RESET}" if self.color else line
        else:
            marker = outcome.action.value
            style = MARKER_COLORS.get(marker) if self.color else None
            line = f"{marker} {display_path(outcome.path)}"
            line = f"{style}{line}{RESET}" if style else line
        print(f"  {line}", file=self.output, flush=True)
        self.done += step
        self.draw(force=True)

    def clear(self) -> None:
        if self.visible:
            print("\r\033[2K", end="", file=self.output, flush=True)
            self.visible = False

    def draw(self, *, force: bool = False) -> None:
        if not self.terminal or not self.total:
            return
        now = time.monotonic()
        if not force and now - self.last_draw < 0.1:
            return
        self.last_draw = now
        filled = min(16, self.done * 16 // self.total)
        bar = "#" * filled + "-" * (16 - filled)
        line = f"  [{bar}] {self.done}/{self.total} {self.unit}"
        if self.failed:
            line += f" · {self.failed} failed"
        width = max(1, shutil.get_terminal_size().columns - 1)
        print(f"\r\033[2K{line[:width]}", end="", file=self.output, flush=True)
        self.visible = True

    def finish(self) -> None:
        """Leave the final bar on screen, on its own line."""
        if self.visible:
            self.draw(force=True)
            print(file=self.output, flush=True)
            self.visible = False

    def asking(self, confirm: Callable[[str], bool]) -> Callable[[str], bool]:
        """A question, with the bar out of its way."""

        def ask(question: str) -> bool:
            self.clear()
            answer = confirm(question)
            self.draw(force=True)
            return answer

        return ask


@dataclass(frozen=True)
class _Summary:
    """What push, pull, or validate prints, and whether something failed,
    which exits 1."""

    summary: str
    failed: bool


def _move(arguments: argparse.Namespace, session: _Session) -> str:
    profile, base = _profile_root(arguments, session)
    root = profile.local_root
    content = (root / CONTENT_DIR).resolve()
    scan = scan_folder(root)
    source = (base / arguments.source).resolve()
    if source.is_dir():
        if not source.is_relative_to(content) or source == content:
            raise SelectionError(f"{arguments.source} is not a folder under content/")
        folder_errors = [
            f"{path}: {error}"
            for path, error in sorted(scan.errors.items())
            if (root / path).resolve().is_relative_to(source)
        ]
        moving = [
            d
            for d in scan.documents
            if (root / d.path).resolve().is_relative_to(source)
        ]
        for item in moving:
            post_id = item.document.post_id
            if post_id is not None and post_id in scan.duplicate_ids:
                folder_errors.append(
                    duplicate_id_message(post_id, scan.duplicate_ids[post_id])
                )
        if folder_errors:
            raise DocumentError("\n".join(dict.fromkeys(folder_errors)))
        if not moving:
            raise SelectionError(f"{arguments.source} has no post files")
    else:
        moving = select(
            arguments.source,
            scan.documents,
            {},
            root=root,
            base=base,
            errors=scan.errors,
            duplicate_ids=scan.duplicate_ids,
        ).documents
        source = (root / moving[0].path).resolve()
    destination = (base / arguments.destination).resolve()
    if destination.is_dir():
        target = destination / source.name
    elif source.is_file() and destination.suffix == ".md":
        target = destination
    elif source.is_file():
        target = destination / source.name
    else:
        target = destination
    if not target.is_relative_to(content) or target == content:
        raise SelectionError(f"{arguments.destination} is not under content/")
    if any(part.startswith(".") for part in target.relative_to(content).parts):
        raise SelectionError(f"{arguments.destination} is hidden; WPSync skips it")
    if target.exists():
        raise SelectionError(f"{_relative(root, target)} already exists")
    if target.is_relative_to(source):
        raise SelectionError(f"cannot move {arguments.source} into itself")
    moved_files = {(root / d.path).resolve() for d in moving}
    for path, body in content_bodies(root):
        if (root / path).resolve() in moved_files:
            continue
        for image in post_images(path, body):
            if (root / image).resolve().is_relative_to(source):
                raise SelectionError(
                    f"{display_path(path)} shows {display_path(image)}, "
                    f"which would move with {arguments.source}"
                )
    folder = source.is_dir()

    def new_place(item: LocalDocument) -> PurePosixPath:
        file = (root / item.path).resolve()
        return _relative(root, target / file.relative_to(source) if folder else target)

    previous = {new_place(item): PurePosixPath(item.path) for item in moving}
    target.parent.mkdir(parents=True, exist_ok=True)
    source.rename(target)
    followed = follow_moves(
        root,
        profile.api_root,
        scan_folder(root).documents,
        read_records(root, profile.api_root),
        scope=set(),
        previous=previous,
    )
    shown = display_path(_relative(root, source))
    to = display_path(_relative(root, target))
    if folder:
        posts = f"{len(moving)} post{'s' * (len(moving) != 1)}"
        lines = [f"Moved {shown}/ to {to}/ ({posts})."]
    else:
        lines = [f"Moved {shown} to {to}."]
    lines.extend(f"Note: {note}" for note in _move_notes(followed.moves))
    return "\n".join(lines)


def _relative(root: Path, path: Path) -> PurePosixPath:
    return PurePosixPath(path.relative_to(root.resolve()).as_posix())


def _validate(arguments: argparse.Namespace, session: _Session) -> _Summary:
    profile, base = _profile_root(arguments, session)
    root = profile.local_root
    lines = [f"  ~ {note}" for note in _add_headers(root, base, arguments.post)]
    updated = len(lines)
    scan = scan_folder(root)
    documents = scan.documents if arguments.post is not None else scan.check_all()
    records = read_records(root, profile.api_root)
    chosen = select(
        arguments.post,
        documents,
        records,
        root=root,
        base=base,
        errors=scan.errors,
        duplicate_ids=scan.duplicate_ids,
    )
    followed = follow_moves(
        root,
        profile.api_root,
        documents,
        records,
        scope=_push_scope(arguments.post, chosen),
    )
    selection = select(
        arguments.post, followed.documents, followed.records, root=root, base=base
    )
    library = {record.path: record for record in read_media(root, profile.api_root)}
    moved = [move for move in followed.moves if move.images]
    lines.extend(f"  ~ {note}" for note in _move_notes(moved))
    updated += len(moved)
    issues = _move_notes([move for move in followed.moves if move.problem])
    for item in sorted(selection.documents, key=lambda d: str(d.path)):
        path = PurePosixPath(item.path)
        shown = display_path(path)
        post_id = item.document.post_id
        record = followed.records.get(post_id) if post_id else None
        issues.extend(
            f"{shown}: {reason}"
            for _, reason in image_problems(
                path, item.document.post.body, root, library
            )
        )
        issues.extend(
            f"{shown}: missing on the blog: {url}"
            for url in (record.missing_files if record else ())
        )
        issues.extend(typo_notes(item))
    lines.extend(f"  ? {issue}" for issue in issues)
    count = len(selection.documents)
    checked = f"Checked {count} post{'s' * (count != 1)}"
    parts = [f"{updated} updated"] if updated else []
    if issues:
        parts.append(f"{len(issues)} issue{'s' * (len(issues) != 1)}")
    lines.append(f"{checked}: {', '.join(parts) or 'no issues'}.")
    return _Summary("\n".join(lines), failed=bool(issues))


def _add_headers(root: Path, base: Path, selector: str | None) -> list[str]:
    """Add a header to each file in scope that has none, and say what was added.

    A selector that names no file without a header leaves them all alone.
    """
    pending = headerless_documents(root)
    from_heading = {item.path: heading for item, heading in pending}
    chosen = [item for item, _ in pending]
    if selector is not None and chosen:
        scan = scan_folder(root)
        other_errors = {
            path: error
            for path, error in scan.errors.items()
            if path not in from_heading
        }
        try:
            picked = select(
                selector,
                [*scan.documents, *chosen],
                {},
                root=root,
                base=base,
                errors=other_errors,
            ).documents
        except (SelectionError, DocumentError):
            chosen = []
        else:
            chosen = [item for item in picked if item.path in from_heading]
    notes = []
    for item in chosen:
        write_document(root / item.path, item.document)
        source = "its heading" if from_heading[item.path] else "its file name"
        notes.append(f"{display_path(item.path)}: added a header, title from {source}")
    return notes


def _pull(arguments: argparse.Namespace, session: _Session) -> _Summary:
    profile, base = _profile_root(arguments, session)
    root = profile.local_root
    yes = arguments.yes
    scan = scan_folder(root)
    documents = scan.documents
    ids, slug = _pull_target(
        arguments.post,
        documents,
        root,
        base,
        errors=scan.errors,
        duplicate_ids=scan.duplicate_ids,
    )
    followed = follow_moves(
        root,
        profile.api_root,
        documents,
        read_records(root, profile.api_root),
        scope=None if arguments.post is None else set(ids or ()),
    )
    documents, records = followed.documents, followed.records
    for note in _move_notes(followed.moves):
        session.status(f"Note: {note}")

    session.status(
        f"Preparing pull for profile '{_profile_name(arguments, session)}'..."
    )
    session.status(f"Connecting to {profile.site}...")
    client = WordPressClient(
        profile.api_root, profile.username, session.password(profile), session.transport
    )
    remote = WordPressRemote(client, session.transport)
    progress = _Progress(session)

    def started(total: int) -> None:
        session.status("Comparing local and remote posts...")
        if total:
            session.status("Pulling changes...")
        progress.start(total, "posts")

    try:
        account = _sign_in(client, profile)
        # Until something is pulled, say who signed in and what limits the account.
        if not records:
            session.status("\n".join(account))
        session.status("Reading posts from WordPress...")
        puller = Puller(
            root,
            profile.api_root,
            remote,
            documents,
            records,
            read_media(root, profile.api_root),
            progress.asking(_confirmer(session, yes)),
            progress.report,
            started,
            progress.step,
            duplicate_ids=scan.duplicate_ids,
        )
        result = puller.pull(ids=ids, slug=slug)
    finally:
        progress.finish()
        remote.close()
        client.http.close()
    summary = result.summary()
    if result.declined and not yes:
        summary += " Rerun with --yes to accept the skipped changes."
    return _Summary(summary, failed=result.failed > 0)


def _push_scope(selector: str | None, chosen: Selection) -> set[str] | None:
    """The posts whose moves push follows: the ones it sends, all when None."""
    if selector is None:
        return None
    return {d.document.post_id for d in chosen.documents if d.document.post_id}


def _move_notes(moves: list[Move], done: str = "updated") -> list[str]:
    """What following moved files changed in them, or could not."""
    notes = []
    for move in moves:
        path, previous = display_path(move.path), display_path(move.previous)
        if move.problem:
            notes.append(f"{path}: {move.problem}")
        elif move.images:
            paths = f"image path{'s' * (move.images != 1)}"
            notes.append(
                f"{path}: {done} {move.images} {paths} after its move from {previous}"
            )
    return notes


def _push(arguments: argparse.Namespace, session: _Session) -> _Summary:
    profile, base = _profile_root(arguments, session)
    root = profile.local_root
    scan = scan_folder(root)
    documents = scan.documents if arguments.post is not None else scan.check_all()
    records = read_records(root, profile.api_root)
    chosen = select(
        arguments.post,
        documents,
        records,
        root=root,
        base=base,
        errors=scan.errors,
        duplicate_ids=scan.duplicate_ids,
    )
    followed = follow_moves(
        root,
        profile.api_root,
        documents,
        records,
        scope=_push_scope(arguments.post, chosen),
    )
    for note in _move_notes(followed.moves):
        session.status(f"Note: {note}")
    selection = select(
        arguments.post, followed.documents, followed.records, root=root, base=base
    )
    lazy = _LazyRemote(profile, session)

    def connect() -> WordPressRemote:
        account = _sign_in(lazy.connect(), profile)
        # Until something is synced, say who signed in and what limits the account.
        if not records:
            session.status("\n".join(account))
        return lazy.wordpress()

    session.status(
        f"Preparing push for profile '{_profile_name(arguments, session)}'..."
    )
    session.status("Comparing local and remote posts...")
    media = read_media(root, profile.api_root)
    progress = _Progress(session)
    try:
        plan = compare(
            selection,
            lazy,
            root=root,
            media=media,
            now=datetime.now(UTC),
            prune=arguments.prune,
        )
        for note in plan.notes:
            session.status(f"Note: {note}")
        for entry in plan.entries:
            if entry.action is Action.SCHEDULED:
                session.status(f"Note: {display_path(entry.path)} {entry.reason}.")
        sending = [entry for entry in plan.entries if entry.step is not None]
        images = {image.path for entry in sending for image in entry.images}
        if sending:
            posts = f"{len(sending)} post{'s' * (len(sending) != 1)}"
            uploads = (
                f" · {len(images)} image{'s' * (len(images) != 1)}" if images else ""
            )
            session.status(f"Sending: {posts}{uploads}.")
            session.status("Pushing changes...")
            progress.start(len(sending) + len(images), "sent")
        pusher = Pusher(
            root,
            profile.api_root,
            connect,
            records,
            media,
            progress.asking(_confirmer(session, arguments.yes)),
            lambda outcome: progress.report(outcome, step=True),
        )
        result = pusher.push(plan.entries)
    finally:
        progress.finish()
        lazy.close()
    summary = result.summary()
    if result.declined and not arguments.yes:
        summary += " Rerun with --yes to accept the skipped changes."
    color = _use_color(session.stdout, session.environ)
    warnings = [
        f"{WARNING_COLOR}Warning: {warning}{RESET}" if color else f"Warning: {warning}"
        for warning in result.warnings
    ]
    notes = [f"Note: {note}" for note in result.notes]
    return _Summary("\n".join([summary, *warnings, *notes]), failed=result.failed > 0)


HANDLERS = {
    "init": _init,
    "map": _map,
    "remove": _remove,
    "root": _root,
    "cd": _cd,
    "profile": _profile,
    "profiles": _profiles,
    "editor": _editor,
    "create": _create,
    "ls": _ls,
    "show": _show,
    "open": _open,
    "diff": _diff,
    "pull": _pull,
    "push": _push,
    "delete": _delete,
    "trash": _trash,
    "restore": _restore,
    "move": _move,
    "validate": _validate,
    "setup": _setup,
}


def run(
    argv: Sequence[str] | None = None,
    *,
    store: ConfigurationStore | None = None,
    stdin: TextIO = sys.stdin,
    stdout: TextIO = sys.stdout,
    stderr: TextIO = sys.stderr,
    environ: Mapping[str, str] = os.environ,
    transport: httpx.BaseTransport | None = None,
    launch: Callable[[list[str]], None] = launch,
) -> int:
    parser = build_parser()
    raw_arguments = list(sys.argv[1:] if argv is None else argv)
    session = _Session(
        store or ConfigurationStore(), stdin, stdout, stderr, environ, transport, launch
    )
    if raw_arguments[:1] == [COMPLETE]:
        try:
            candidates = _complete(raw_arguments[1:], session)
        except (ConfigurationError, OSError):
            return 0
        if candidates is None:
            return 2
        for candidate in candidates:
            print(candidate, file=stdout)
        return 0
    try:
        raw_arguments, profile_prefix = _resolve_invocation(raw_arguments)
    except ConfigurationError as error:
        parser.error(str(error))
    arguments = parser.parse_args(raw_arguments)
    arguments.profile_prefix = profile_prefix
    if arguments.legend:
        if arguments.command is not None:
            parser.error("--legend cannot be combined with a command")
        print(_legend(session), file=stdout)
        return 0
    if arguments.command is None:
        parser.error("a command is required")
    try:
        message = HANDLERS[arguments.command](arguments, session)
    except (
        ConfigurationError,
        DocumentError,
        EditorError,
        SelectionError,
        StateError,
        TrashError,
        WordPressError,
    ) as error:
        print(f"wpsync: error: {error}", file=stderr)
        return 1
    if isinstance(message, _Summary):
        print(message.summary, file=stdout)
        return 1 if message.failed else 0
    print(message, file=stdout)
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    return run(argv)
