import re
from datetime import UTC, datetime, timedelta

from wordpress_fake import FakeWordPress, add_profile, invoke, screen

IMAGE = "https://blog.test/wp-content/uploads/2026/01/sunset-1024x768.jpg"


def run(store, wordpress, *arguments):
    return invoke(["myblog", *arguments], store, wordpress=wordpress)


def write_post(root, name, header, body="Text."):
    path = root / "content" / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(f"---\n{header}---\n\n{body}\n")
    return path


def pulled_blog(tmp_path, store):
    wordpress = FakeWordPress(post_count=2)
    add_profile(store, "myblog", tmp_path)
    run(store, wordpress, "pull")
    wordpress.requests.clear()
    return wordpress, tmp_path / "content/imported/post-1.md"


def test_an_untitled_post_publishes_and_keeps_its_id_through_a_rename_and_title(
    tmp_path, store
):
    wordpress = FakeWordPress(post_count=2)
    add_profile(store, "myblog", tmp_path)

    status, output, _ = invoke(
        ["myblog", "create"], store, wordpress=wordpress, password=None
    )
    assert status == 0
    [path] = (tmp_path / "content").glob("*.md")
    assert re.fullmatch(r"\d{4}-\d{2}-\d{2}-\d{4}\.md", path.name)
    assert output == (
        f"Created content/{path.name} (private; set status: public to publish it).\n"
    )
    assert path.read_text() == (
        "---\ntitle: ''\nsubtitle:\ndate:\nstatus: private\ncategories: []\n"
        "tags: []\n---\n"
    )

    _, output, _ = invoke(["myblog", "push"], store, wordpress=wordpress, password=None)
    assert output == "  Nothing to push.\n"
    assert wordpress.requests == []

    path.write_text(path.read_text().replace("private", "public") + "\nFirst *post*.\n")
    status, output, errors = run(store, wordpress, "push")

    assert status == 0
    assert screen(output, errors) == [
        f"  + {path.name}",
        "Push complete: 1 change.",
    ]
    assert wordpress.saved == [
        {
            "content": "<p>First <em>post</em>.</p>",
            "title": "",
            "meta": {"subtitle": ""},
            "status": "publish",
            "tags": [],
        }
    ]
    assert path.read_text() == (
        "---\n"
        "id: 3\n"
        "title: ''\n"
        "subtitle:\n"
        "slug: '3'\n"
        "date: 2026-02-01 13:00\n"
        "status: public\n"
        "categories:\n"
        "- News\n"
        "tags: []\n"
        "---\n"
        "\n"
        "First *post*.\n"
    )

    renamed = path.with_name("first.md")
    path.rename(renamed)
    renamed.write_text(renamed.read_text().replace("title: ''", "title: First"))
    _, output, errors = run(store, wordpress, "push")
    assert screen(output, errors) == ["  ~ first.md", "Push complete: 1 change."]
    assert wordpress.post(3)["title"]["raw"] == "First"
    assert len(wordpress.posts) == 3

    wordpress.requests.clear()
    _, output, _ = run(store, wordpress, "diff")
    assert output.startswith("No local changes.")
    assert wordpress.requests == []


def test_a_renamed_file_keeps_its_post_when_a_new_file_takes_its_old_name(
    tmp_path, store
):
    wordpress, first = pulled_blog(tmp_path, store)
    first.rename(first.with_name("renamed.md"))
    write_post(tmp_path, "post-1.md", "title: New one\nstatus: public\n")

    _, output, errors = run(store, wordpress, "push")
    assert output.splitlines()[-1] == "Push complete: 1 change."

    _, output, _ = run(store, wordpress, "diff", "-a")
    assert output.splitlines() == [
        "     imported/",
        "=      post-2.md",
        "=      renamed.md",
        "=    post-1.md",
    ]


def test_create_takes_a_title_and_slug_and_never_overwrites(tmp_path, store):
    add_profile(store, "myblog", tmp_path)

    status, output, _ = invoke(
        ["myblog", "create", "notes/a", "-t", "Long title", "-s", "short"],
        store,
        password=None,
    )
    assert status == 0
    text = (tmp_path / "content/notes/a.md").read_text()
    assert "title: Long title\nsubtitle:\nslug: short\n" in text

    for name, file, title in (
        ("Working with AI", "working-with-ai", "Working with AI"),
        ("something-like-this", "something-like-this", "Something like this"),
    ):
        invoke(["myblog", "create", name], store, password=None)
        text = (tmp_path / f"content/{file}.md").read_text()
        assert f"title: {title}\nsubtitle:\nslug: {file}\n" in text, name

    for arguments, message in (
        (["other", "-s", "short"], "slug 'short' is used by content/notes/a.md"),
        (["notes/a.md"], "content/notes/a.md already exists"),
        (["../a"], "'../a' does not make a file name"),
        (["!!!"], "'!!!' does not make a file name"),
    ):
        status, _, errors = invoke(
            ["myblog", "create", *arguments], store, password=None
        )
        assert status == 1
        assert message in errors


def test_a_new_file_with_a_taken_slug_never_touches_the_post_even_with_yes(
    tmp_path, store
):
    wordpress = FakeWordPress(post_count=2)
    add_profile(store, "myblog", tmp_path)
    path = write_post(
        tmp_path, "mine.md", "title: Mine\nslug: post-1\nstatus: public\n"
    )

    for flags in ([], ["-y"]):
        status, output, errors = run(store, wordpress, "push", *flags)

        assert status == 1
        assert screen(output, errors) == [
            "  failed  mine.md: slug 'post-1' belongs to #1 'Post 1'",
            "  Nothing to push; 1 skipped.",
        ]
        assert wordpress.saved == []
        assert "id:" not in path.read_text()


def test_a_public_post_dated_later_waits_for_its_date(tmp_path, store):
    wordpress = FakeWordPress(post_count=2)
    add_profile(store, "myblog", tmp_path)
    later = (datetime.now() + timedelta(days=1)).replace(second=0, microsecond=0)
    header = f"title: Soon\nstatus: public\ndate: {later:%Y-%m-%d %H:%M}\n"
    path = write_post(tmp_path, "soon.md", header)

    status, output, errors = run(store, wordpress, "push")

    assert status == 0
    assert f"Note: soon.md waits until {later:%Y-%m-%d %H:%M}." in errors
    assert output == "  Nothing to push.\n"
    assert wordpress.saved == []
    assert run(store, wordpress, "diff")[1] == (
        "No local changes.\nNot shown: 1 scheduled (try using -x)\n"
    )

    earlier = later - timedelta(days=2)
    path.write_text(
        path.read_text().replace(f"{later:%Y-%m-%d}", f"{earlier:%Y-%m-%d}")
    )
    assert run(store, wordpress, "push")[0] == 0
    [sent] = wordpress.saved
    assert sent["status"] == "publish"
    assert sent["date_gmt"] == earlier.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%S")


def test_a_shared_title_needs_a_yes_before_creating_a_duplicate(tmp_path, store):
    wordpress = FakeWordPress(post_count=2)
    add_profile(store, "myblog", tmp_path)
    write_post(tmp_path, "mine.md", "title: Post 1\nslug: other\nstatus: public\n")

    status, output, errors = run(store, wordpress, "push")
    assert status == 0
    assert "  ? mine.md" in errors.splitlines()
    assert wordpress.saved == []

    _, output, errors = run(store, wordpress, "push", "--yes")
    assert "  + mine.md" in errors.splitlines()


def test_a_slug_wordpress_changes_is_reported_and_written_back(tmp_path, store):
    wordpress = FakeWordPress(post_count=1)
    add_profile(store, "myblog", tmp_path)
    path = write_post(tmp_path, "mine.md", "title: Mine\nslug: mine\nstatus: public\n")
    original = wordpress.write

    def sanitize(route, request):
        response = original(route, request)
        wordpress.posts[-1]["slug"] = "mine-renamed"
        wordpress.posts[-1]["link"] = "https://blog.test/mine-renamed/"
        response._content = response.content.replace(
            b'"mine"', b'"mine-renamed"'
        ).replace(b"/mine/", b"/mine-renamed/")
        return response

    wordpress.write = sanitize
    _, output, errors = run(store, wordpress, "push")

    assert (
        "Warning: mine.md: WordPress changed the slug from mine to mine-renamed, "
        "so the post is at https://blog.test/mine-renamed/; the file now says so"
    ) in output.splitlines()
    assert "slug: mine-renamed\n" in path.read_text()


def test_an_update_sends_only_the_side_of_the_file_that_changed(tmp_path, store):
    wordpress, path = pulled_blog(tmp_path, store)

    path.write_text(path.read_text().replace("title: Post 1", "title: Renamed"))
    _, output, errors = run(store, wordpress, "push")
    assert screen(output, errors)[-2:] == [
        "  ~ imported/post-1.md",
        "Push complete: 1 change.",
    ]
    assert "content" not in wordpress.saved[-1]
    assert wordpress.saved[-1]["title"] == "Renamed"

    path.write_text(path.read_text().replace("Body 1", "New body"))
    run(store, wordpress, "push")
    assert wordpress.saved[-1] == {"content": "<p>New body</p>"}

    wordpress.saved.clear()
    _, output, errors = run(store, wordpress, "push")
    assert output == "  Nothing to push.\n"
    assert wordpress.saved == []


def test_a_change_on_both_sides_or_to_a_block_post_needs_a_yes(tmp_path, store):
    wordpress, path = pulled_blog(tmp_path, store)
    path.write_text(path.read_text().replace("Body 1", "Mine"))
    wordpress.post(1)["title"]["raw"] = "Changed there"

    _, output, errors = run(store, wordpress, "push")
    assert "  ? imported/post-1.md" in errors.splitlines()
    assert wordpress.saved == []
    run(store, wordpress, "pull", "1", "--yes")

    wordpress.post(1)["content"]["raw"] = (
        "<!-- wp:paragraph -->\n<p>Block</p>\n<!-- /wp:paragraph -->"
    )
    run(store, wordpress, "pull", "1", "--yes")
    path.write_text(path.read_text().replace("Block", "Edited"))

    _, output, errors = run(store, wordpress, "push")
    assert "  ? imported/post-1.md" in errors.splitlines()
    assert wordpress.saved == []

    _, output, errors = run(store, wordpress, "push", "-y")
    assert wordpress.saved == [{"content": "<p>Edited</p>"}]


def test_a_private_post_becomes_a_draft_and_later_republishes_with_unsent_edits(
    tmp_path, store
):
    wordpress, path = pulled_blog(tmp_path, store)
    path.write_text(
        path.read_text()
        .replace("status: public", "status: private")
        .replace("Body 1", "Edited while private")
    )

    _, output, errors = run(store, wordpress, "push")

    assert "  ~ imported/post-1.md" in errors.splitlines()
    assert wordpress.saved == [{"status": "draft"}]
    assert wordpress.post(1)["content"]["raw"] == "<p>Body 1</p>"

    wordpress.saved.clear()
    _, output, errors = run(store, wordpress, "push")
    assert output == "  Nothing to push.\n"
    assert wordpress.saved == []

    path.write_text(path.read_text().replace("status: private", "status: public"))
    run(store, wordpress, "push")

    assert wordpress.post(1)["status"] == "publish"
    assert wordpress.post(1)["content"]["raw"] == "<p>Edited while private</p>"
    assert wordpress.post(1)["id"] == 1


def test_a_local_image_uploads_once_and_is_sent_as_library_markup(tmp_path, store):
    wordpress = FakeWordPress(post_count=1)
    add_profile(store, "myblog", tmp_path)
    (tmp_path / "content/images").mkdir(parents=True)
    (tmp_path / "content/images/cat.png").write_bytes(b"cat")
    path = write_post(
        tmp_path,
        "2026/mine.md",
        "title: Mine\nstatus: public\n",
        "![A cat](../images/cat.png)",
    )

    _, output, errors = run(store, wordpress, "push")

    assert screen(output, errors)[-3:] == [
        "  + images/cat.png",
        "  + 2026/mine.md",
        "Push complete: 2 changes.",
    ]
    assert wordpress.uploads == ['attachment; filename="cat.png"']
    url = "https://blog.test/wp-content/uploads/uploaded-901-1024x768.png"
    assert wordpress.saved[-1]["content"] == (
        '<figure class="wp-block-image size-large">'
        f'<img src="{url}" alt="A cat" class="wp-image-901" /></figure>'
    )
    assert "../images/cat.png" in path.read_text()

    path.write_text(path.read_text() + "\nMore.\n")
    write_post(
        tmp_path, "top.md", "title: Top\nstatus: public\n", "![](images/cat.png)"
    )
    run(store, wordpress, "push")
    assert len(wordpress.uploads) == 1
    assert 'class="wp-image-901"' in wordpress.saved[-1]["content"]

    (tmp_path / "content/images/cat.png").write_bytes(b"a better cat")
    path.write_text(path.read_text() + "\nEven more.\n")
    run(store, wordpress, "push")
    assert len(wordpress.uploads) == 2


def test_a_replaced_image_counts_as_a_change_to_the_post_that_shows_it(tmp_path, store):
    wordpress = FakeWordPress(post_count=1)
    add_profile(store, "myblog", tmp_path)
    (tmp_path / "content/images").mkdir(parents=True)
    image = tmp_path / "content/images/cat.png"
    image.write_bytes(b"cat")
    write_post(
        tmp_path, "top.md", "title: Top\nstatus: public\n", "![](images/cat.png)"
    )

    _, output, _ = run(store, wordpress, "diff")
    assert output.splitlines() == [
        "+  l top.md",
        "+  l   images/cat.png",
    ]
    run(store, wordpress, "push")

    image.write_bytes(b"a better cat")
    _, output, _ = run(store, wordpress, "diff")
    assert output.splitlines() == [
        "~    top.md",
        "~      images/cat.png",
    ]
    _, output, errors = run(store, wordpress, "push")
    assert screen(output, errors) == [
        "  ~ images/cat.png",
        "  ~ top.md",
        "Push complete: 2 changes.",
    ]
    assert 'class="wp-image-902"' in wordpress.post(2)["content"]["raw"]


def test_a_gif_is_shown_at_its_original_size_so_it_stays_animated(tmp_path, store):
    wordpress = FakeWordPress(post_count=1)
    add_profile(store, "myblog", tmp_path)
    (tmp_path / "content/images").mkdir(parents=True)
    (tmp_path / "content/images/demo.gif").write_bytes(b"GIF89a")
    write_post(
        tmp_path, "demo.md", "title: Demo\nstatus: public\n", "![](images/demo.gif)"
    )

    run(store, wordpress, "push")

    url = "https://blog.test/wp-content/uploads/uploaded-901.png"
    assert wordpress.saved[-1]["content"] == (
        '<figure class="wp-block-image size-full">'
        f'<img src="{url}" alt="" class="wp-image-901" /></figure>'
    )


def test_a_missing_image_is_not_uploaded_and_a_lost_one_stops_only_its_post(
    tmp_path, store
):
    wordpress = FakeWordPress(post_count=1)
    wordpress.post(1)["content"]["raw"] = (
        '<!-- wp:image {"id":42,"sizeSlug":"large"} -->\n'
        f'<figure class="wp-block-image size-large"><img src="{IMAGE}" alt="" '
        'class="wp-image-42"/></figure>\n<!-- /wp:image -->'
    )
    wordpress.broken_uploads["/wp-content/uploads/2026/01/sunset-1024x768.jpg"] = 404
    add_profile(store, "myblog", tmp_path)
    run(store, wordpress, "pull")
    pulled = tmp_path / "content/imported/post-1.md"
    pulled.write_text(pulled.read_text() + "\nMore.\n")
    write_post(
        tmp_path, "lost.md", "title: Lost\nstatus: public\n", "![](images/nope.png)"
    )
    write_post(tmp_path, "fine.md", "title: Fine\nstatus: public\n")

    _, output, _ = run(store, wordpress, "diff")
    assert output.splitlines() == [
        "     imported/",
        "~      post-1.md",
        "+  l fine.md",
        "?  l lost.md",
        "?      images/nope.png",
    ]
    _, output, errors = run(store, wordpress, "push", "-y")

    assert wordpress.uploads == []
    assert 'class="wp-image-42"' in wordpress.post(1)["content"]["raw"]
    assert "  failed  lost.md: image not found: images/nope.png" in errors.splitlines()
    assert "  + fine.md" in errors.splitlines()
    assert "1 skipped." in output


def test_missing_terms_are_created_only_after_a_yes(tmp_path, store):
    wordpress = FakeWordPress(post_count=1)
    add_profile(store, "myblog", tmp_path)
    path = write_post(
        tmp_path,
        "mine.md",
        "title: Mine\nstatus: public\ncategories: [news, Fresh]\ntags: [new-tag]\n",
    )

    _, output, errors = run(store, wordpress, "push")
    assert "  ? mine.md" in errors.splitlines()
    assert wordpress.saved == []

    run(store, wordpress, "push", "-y")

    assert sorted(wordpress.categories.values()) == ["Fresh", "News", "Travel"]
    assert "- Fresh\n- News\n" in path.read_text()
    assert "- new-tag\n" in path.read_text()


def test_clearing_categories_on_an_existing_post_uses_the_blogs_default_category(
    tmp_path, store
):
    wordpress = FakeWordPress(post_count=1, default_category=2)
    add_profile(store, "myblog", tmp_path)
    run(store, wordpress, "pull")
    post = tmp_path / "content/imported/post-1.md"
    post.write_text(post.read_text().replace("categories:\n- News", "categories: []"))

    status, _, _ = run(store, wordpress, "push")

    assert status == 0
    assert wordpress.post(1)["categories"] == [2]
    assert "categories:\n- Travel\n" in post.read_text()

    wordpress.can_manage_options = False
    post.write_text(post.read_text().replace("categories:\n- Travel", "categories: []"))
    status, _, errors = run(store, wordpress, "push")
    assert status == 1
    assert "cannot read the blog's default category" in errors
    assert wordpress.post(1)["categories"] == [2]


def test_content_wordpress_changes_when_saving_is_reported(tmp_path, store):
    wordpress = FakeWordPress(post_count=1)
    wordpress.rewrite_content = lambda content: "<p>Filtered</p>"
    add_profile(store, "myblog", tmp_path)
    write_post(tmp_path, "mine.md", "title: Mine\nstatus: public\n")

    _, output, errors = run(store, wordpress, "push")

    assert "WordPress changed the content; check the post" in output
