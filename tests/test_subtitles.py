from wordpress_fake import FakeWordPress, add_profile, invoke


def run(store, wordpress, *arguments):
    return invoke(["myblog", *arguments], store, wordpress=wordpress)


def test_a_subtitle_syncs_both_ways_with_a_blog_that_has_the_field(tmp_path, store):
    wordpress = FakeWordPress(post_count=2, subtitles=True)
    wordpress.post(1)["meta"]["subtitle"] = "How I learned by ear"
    add_profile(store, "myblog", tmp_path)
    run(store, wordpress, "pull")
    first = tmp_path / "content/imported/post-1.md"
    assert first.read_text().startswith(
        "---\nid: 1\ntitle: Post 1\nsubtitle: How I learned by ear\nslug: post-1\n"
    )
    assert "subtitle" not in (tmp_path / "content/imported/post-2.md").read_text()

    first.write_text(first.read_text().replace("by ear", "by listening"))
    status, output, _ = run(store, wordpress, "push")
    assert (status, output) == (0, "Push complete: 1 change.\n")
    assert wordpress.post(1)["meta"]["subtitle"] == "How I learned by listening"

    wordpress.post(1)["meta"]["subtitle"] = ""
    run(store, wordpress, "pull")
    assert "subtitle" not in first.read_text()


def test_a_blog_without_the_field_drops_the_subtitle_with_a_warning(tmp_path, store):
    wordpress = FakeWordPress(post_count=1)
    add_profile(store, "myblog", tmp_path)
    run(store, wordpress, "pull")
    post = tmp_path / "content/imported/post-1.md"
    post.write_text(
        post.read_text().replace("title: Post 1\n", "title: Post 1\nsubtitle: Kept\n")
    )

    status, output, _ = run(store, wordpress, "push")
    assert status == 0
    assert output.splitlines() == [
        "Push complete: 1 change.",
        "Note: imported/post-1.md: the blog has no subtitle field, so the "
        "subtitle was not sent",
    ]
    assert run(store, wordpress, "push")[1] == "  Nothing to push.\n"

    wordpress.post(1)["title"]["raw"] = "Retitled"
    run(store, wordpress, "pull")
    assert "title: Retitled\nsubtitle: Kept\n" in post.read_text()
