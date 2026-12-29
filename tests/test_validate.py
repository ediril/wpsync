from wordpress_fake import FakeWordPress, add_profile, invoke


def run(store, wordpress, *arguments):
    return invoke(["myblog", *arguments], store, wordpress=wordpress)


def test_validate_adds_a_private_header_titled_from_the_heading_or_file_name(
    tmp_path, store
):
    wordpress = FakeWordPress(post_count=0)
    add_profile(store, "myblog", tmp_path)
    content = tmp_path / "content"
    content.mkdir()
    trip = content / "trip.md"
    trip.write_text("# Our *trip* to Kas\n\nWe swam.\n\n# Day two\n\nMore.\n")
    note = content / "my-note.md"
    note.write_text("I quit my job last week.\nNot because I hated it.\n")

    status, _, errors = run(store, wordpress, "push")
    assert status == 1
    assert "content/my-note.md: no header; run 'wpsync validate' to add one" in errors

    status, output, _ = run(store, wordpress, "validate")
    assert status == 0
    assert output.splitlines() == [
        "  ~ my-note.md: added a header, title from its file name",
        "  ~ trip.md: added a header, title from its heading",
        "Checked 2 posts: 2 updated.",
    ]
    assert trip.read_text() == (
        "---\ntitle: Our trip to Kas\nsubtitle:\ndate:\nstatus: private\n"
        "categories: []\ntags: []\n---\n\nWe swam.\n\n# Day two\n\nMore.\n"
    )
    assert note.read_text().startswith("---\ntitle: My note\nsubtitle:\ndate:\n")
    assert note.read_text().endswith(
        "---\n\nI quit my job last week.\nNot because I hated it.\n"
    )
    assert run(store, wordpress, "push")[:2] == (0, "  Nothing to push.\n")
    assert wordpress.saved == []


def test_validate_one_post_adds_only_its_header(tmp_path, store):
    wordpress = FakeWordPress(post_count=0)
    add_profile(store, "myblog", tmp_path)
    content = tmp_path / "content"
    content.mkdir()
    (content / "first.md").write_text("Some text.\n")
    other = content / "second.md"
    other.write_text("Other text.\n")

    status, output, _ = run(store, wordpress, "validate", "first")

    assert status == 0
    assert output.splitlines() == [
        "  ~ first.md: added a header, title from its file name",
        "Checked 1 post: 1 updated.",
    ]
    assert other.read_text() == "Other text.\n"


def test_single_post_commands_ignore_unrelated_broken_files_while_whole_folder_stops(
    tmp_path, store
):
    wordpress = FakeWordPress(post_count=0)
    add_profile(store, "myblog", tmp_path)
    invoke(["editor", "vscode"], store)
    content = tmp_path / "content"
    content.mkdir()
    (content / "ready.md").write_text(
        "---\ntitle: Ready\nslug: ready\nstatus: public\n---\n\nBody.\n"
    )
    (content / "raw.md").write_text("# Unvalidated note\n\nStill drafting.\n")
    (content / "broken.md").write_text("---\nstatus: publish\n---\n\nBad status.\n")
    (content / "dup-a.md").write_text("---\nid: 99\ntitle: Dup A\n---\n")
    (content / "dup-b.md").write_text("---\nid: 99\ntitle: Dup B\n---\n")

    # Whole-folder push still validates everything and stops.
    status, _, errors = run(store, wordpress, "push")
    assert status == 1
    assert "content/raw.md: no header" in errors
    assert "content/broken.md:" in errors
    assert "post id 99 is used by more than one file" in errors

    # Whole-folder ls, diff, pull, and open do not abort on broken/headerless files.
    status, output, _ = run(store, wordpress, "ls")
    assert status == 0
    assert "(no header) (raw.md)" in output
    assert "(invalid header) (broken.md)" in output
    assert "Ready (ready.md)" in output
    assert "Dup A (dup-a.md)" in output

    status, output, _ = run(store, wordpress, "diff")
    assert status == 0
    assert "+  l ready.md" in output.splitlines()
    assert "?  l raw.md" in output.splitlines()
    assert "?  l broken.md" in output.splitlines()
    assert "?  l dup-a.md" in output.splitlines()
    assert "Note: raw.md: no header; run 'wpsync validate' to add one" in output

    status, _, _ = run(store, wordpress, "pull")
    assert status == 0

    launched = []
    assert (
        invoke(
            ["myblog", "open"],
            store,
            launch=launched.append,
            password=None,
        )[0]
        == 0
    )
    assert len(launched) == 1

    # Single-post commands work on the named post despite unrelated broken files.
    assert run(store, wordpress, "diff", "ready.md")[0] == 0
    assert run(store, wordpress, "validate", "ready.md")[0] == 0
    assert run(store, wordpress, "push", "ready.md")[0] == 0
    assert run(store, wordpress, "show", "ready.md")[0] == 0
    assert (
        invoke(
            ["myblog", "open", "ready.md"],
            store,
            launch=launched.append,
            password=None,
        )[0]
        == 0
    )
    assert len(launched) == 2
    assert run(store, wordpress, "pull", "ready.md")[0] == 0
    assert run(store, wordpress, "move", "ready.md", "content/notes")[0] == 0
    assert (content / "notes/ready.md").exists()
    assert run(store, wordpress, "create", "fresh-idea")[0] == 0
    assert run(store, wordpress, "delete", "ready.md", "-y")[0] == 0


def test_single_post_commands_report_errors_on_the_targeted_post(tmp_path, store):
    wordpress = FakeWordPress(post_count=0)
    add_profile(store, "myblog", tmp_path)
    content = tmp_path / "content"
    content.mkdir()
    (content / "raw.md").write_text("# No header yet\n")
    (content / "broken.md").write_text("---\nstatus: publish\n---\n")
    (content / "dup-a.md").write_text("---\nid: 99\ntitle: Dup A\n---\n")
    (content / "dup-b.md").write_text("---\nid: 99\ntitle: Dup B\n---\n")

    for selector in ("raw.md", "raw", "content/raw.md"):
        status, _, errors = run(store, wordpress, "push", selector)
        assert status == 1
        assert "content/raw.md: no header; run 'wpsync validate' to add one" in errors

    status, _, errors = run(store, wordpress, "diff", "broken.md")
    assert status == 1
    assert "content/broken.md: status 'publish' must be one of" in errors

    for command in (
        ("push", "dup-a.md"),
        ("push", "99"),
        ("show", "dup-a.md"),
        ("pull", "dup-a.md"),
        ("pull", "99"),
    ):
        status, _, errors = run(store, wordpress, *command)
        assert status == 1
        assert "post id 99 is used by more than one file" in errors


def test_delete_preserves_images_used_by_headerless_drafts_and_validate_keeps_ambiguity(
    tmp_path, store
):
    wordpress = FakeWordPress(post_count=1)
    wordpress.post(1)["content"]["raw"] = (
        '<!-- wp:image {"id":42,"sizeSlug":"large"} -->\n'
        '<figure class="wp-block-image size-large"><img src="https://blog.test/'
        'wp-content/uploads/2026/01/shared.jpg" alt="" class="wp-image-42"/>'
        "</figure>\n<!-- /wp:image -->"
    )
    add_profile(store, "myblog", tmp_path)
    assert run(store, wordpress, "pull")[0] == 0
    content = tmp_path / "content"
    (content / "draft.md").write_text(
        "# Draft\n\n![Shared](images/2026/01/shared.jpg)\n"
    )

    status, _, _ = run(store, wordpress, "delete", "post-1", "-y")
    assert status == 0
    assert wordpress.deleted == [("posts", 1)]
    assert (content / "images/2026/01/shared.jpg").exists()

    # Ambiguous validate must not mutate the headerless copy.
    (content / "a").mkdir()
    (content / "b").mkdir()
    (content / "a/same.md").write_text("---\ntitle: A\n---\n")
    headerless = content / "b/same.md"
    headerless.write_text("No header.\n")
    status, _, errors = run(store, wordpress, "validate", "same.md")
    assert status == 1
    assert "matches content/a/same.md, content/b/same.md" in errors
    assert headerless.read_text() == "No header.\n"
