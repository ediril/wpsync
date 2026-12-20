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
