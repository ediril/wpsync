from wordpress_fake import FakeWordPress, add_profile, invoke

IMAGE = "images/2026/01/sunset-1024x768.jpg"


def pulled_blog(tmp_path, store):
    """A blog whose first post shows an image, pulled into content/imported/."""
    wordpress = FakeWordPress(post_count=2)
    wordpress.post(1)["content"]["raw"] = (
        '<!-- wp:image {"id":42,"sizeSlug":"large"} -->\n'
        '<figure class="wp-block-image size-large"><img src="https://blog.test/'
        'wp-content/uploads/2026/01/sunset-1024x768.jpg" alt="Sunset" '
        'class="wp-image-42"/></figure>\n<!-- /wp:image -->'
    )
    add_profile(store, "myblog", tmp_path)
    run(store, wordpress, "pull")
    wordpress.requests.clear()
    return wordpress, tmp_path / "content/imported/post-1.md"


def run(store, wordpress, *arguments):
    return invoke(["myblog", *arguments], store, wordpress=wordpress)


def test_a_post_moved_by_hand_keeps_its_images_and_is_not_taken_for_an_edit(
    tmp_path, store
):
    wordpress, post = pulled_blog(tmp_path, store)
    assert f"![Sunset](../{IMAGE})" in post.read_text()
    moved = tmp_path / "content/post-1.md"
    post.rename(moved)

    _, output, _ = run(store, wordpress, "diff")
    assert output.splitlines() == [
        "No local changes.",
        "Note: post-1.md: push will update 1 image path after its move from "
        "imported/post-1.md",
    ]
    assert f"../{IMAGE}" in moved.read_text()

    status, output, errors = run(store, wordpress, "push")
    assert (status, output) == (0, "  Nothing to push.\n")
    assert (
        "Note: post-1.md: updated 1 image path after its move from imported/post-1.md"
        in errors.splitlines()
    )
    assert f"![Sunset]({IMAGE})" in moved.read_text()
    assert wordpress.saved == []

    wordpress.post(1)["title"]["raw"] = "Retitled"
    status, _, errors = run(store, wordpress, "pull")
    assert status == 0
    assert "  ~ post-1.md" in errors.splitlines()
    assert "title: Retitled\n" in moved.read_text()
    assert not post.exists()


def test_pushing_one_post_leaves_other_moved_files_for_validate(tmp_path, store):
    wordpress, post = pulled_blog(tmp_path, store)
    moved = tmp_path / "content/post-1.md"
    post.rename(moved)

    run(store, wordpress, "push", "post-2")
    assert f"../{IMAGE}" in moved.read_text()

    status, output, _ = run(store, wordpress, "validate")
    assert status == 0
    assert output.splitlines() == [
        "  ~ post-1.md: updated 1 image path after its move from imported/post-1.md",
        "Checked 2 posts: 1 updated.",
    ]
    assert f"![Sunset]({IMAGE})" in moved.read_text()


def test_pushing_header_edit_on_a_moved_post_keeps_its_rebased_body_in_sync(
    tmp_path, store
):
    wordpress, post = pulled_blog(tmp_path, store)
    moved = tmp_path / "content/post-1.md"
    moved.write_text(post.read_text().replace("title: Post 1", "title: Post 1 Moved"))
    post.unlink()

    status, _, _ = run(store, wordpress, "push")
    assert status == 0
    assert f"![Sunset]({IMAGE})" in moved.read_text()
    assert wordpress.post(1)["title"]["raw"] == "Post 1 Moved"

    wordpress.requests.clear()
    status, output, _ = run(store, wordpress, "diff")
    assert (status, output) == (0, "No local changes.\n")
    assert wordpress.requests == []


def test_validate_reports_what_push_cannot_send_and_exits_1(tmp_path, store):
    wordpress, _ = pulled_blog(tmp_path, store)
    lost = tmp_path / "content/lost.md"
    lost.write_text("---\ntitel: Lost\n---\n\n![](images/nope.png)\n")

    status, output, _ = run(store, wordpress, "validate")

    assert status == 1
    lines = output.splitlines()
    assert "  ? lost.md: image not found: images/nope.png" in lines
    assert any("'titel' is not synced; did you mean 'title'?" in line for line in lines)
    assert lines[-1] == "Checked 3 posts: 2 issues."
