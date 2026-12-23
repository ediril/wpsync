from wordpress_fake import FakeWordPress, add_profile, invoke


def run(store, wordpress, *arguments):
    return invoke(["myblog", *arguments], store, wordpress=wordpress)


def changed_alike(tmp_path, store):
    """A pulled post whose file and blog post were then edited the same way,
    the file spelling its emphasis differently."""
    wordpress = FakeWordPress(post_count=1)
    add_profile(store, "myblog", tmp_path)
    run(store, wordpress, "pull")
    path = tmp_path / "content/imported/post-1.md"
    path.write_text(
        path.read_text()
        .replace("title: Post 1", "title: Agreed")
        .replace("Body 1", "New _words_.")
    )
    wordpress.post(1)["title"]["raw"] = "Agreed"
    wordpress.post(1)["content"]["raw"] = "<p>New <em>words</em>.</p>"
    wordpress.requests.clear()
    return wordpress, path


def test_push_treats_a_post_changed_alike_on_both_sides_as_in_sync(tmp_path, store):
    wordpress, path = changed_alike(tmp_path, store)

    assert run(store, wordpress, "diff")[1] == "No local changes.\n"
    status, output, _ = run(store, wordpress, "push")
    assert (status, output) == (0, "  Nothing to push.\n")
    assert wordpress.saved == []

    # The record caught up, so a later edit on the blog is no conflict.
    wordpress.post(1)["title"]["raw"] = "Later"
    status, _, errors = run(store, wordpress, "pull")
    assert status == 0
    assert "title: Later\n" in path.read_text()


def test_pull_keeps_a_file_changed_alike_on_both_sides_as_written(tmp_path, store):
    wordpress, path = changed_alike(tmp_path, store)
    written = path.read_text()

    status, _, errors = run(store, wordpress, "pull")
    assert status == 0
    assert "?" not in errors
    assert path.read_text() == written

    path.write_text(written.replace("New _words_.", "Newer."))
    assert run(store, wordpress, "push")[:2] == (0, "Push complete: 1 change.\n")
