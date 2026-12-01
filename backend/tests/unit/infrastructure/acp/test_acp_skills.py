"""Skill snapshots on a real filesystem: file layout, name safety, replacement and the prompt suffix."""

from html import escape

from src.infrastructure.acp.skills import (
    SkillDoc,
    render_prompt_suffix,
    render_secret_names,
    render_skill_catalog,
    write_skill_files,
)


def test_each_skill_becomes_a_skill_md_with_front_matter(tmp_path):
    root = tmp_path / "skills"

    locations = write_skill_files(root, [SkillDoc("Code Review", "Step one\nStep two", "Reviews code")])

    assert locations["Code Review"] == root / "Code-Review" / "SKILL.md"
    text = locations["Code Review"].read_text(encoding="utf-8")
    assert text == '---\nname: "Code Review"\ndescription: "Reviews code"\n---\n\nStep one\nStep two\n'


def test_the_description_falls_back_to_the_first_non_empty_line(tmp_path):
    locations = write_skill_files(tmp_path / "s", [SkillDoc("Plan", "\n\n  Plan first.\nthen act")])

    assert 'description: "Plan first."' in locations["Plan"].read_text(encoding="utf-8")


def test_names_that_collide_or_climb_out_of_the_root_stay_inside_it(tmp_path):
    root = tmp_path / "skills"

    locations = write_skill_files(root, [SkillDoc("Plan it", "a"), SkillDoc("Plan-it", "b"), SkillDoc("../evil", "c")])

    assert sorted(path.parent.name for path in locations.values()) == ["Plan-it", "Plan-it-2", "evil"]
    assert all(path.parent.parent == root for path in locations.values())


def test_writing_again_replaces_the_previous_snapshot(tmp_path):
    root = tmp_path / "skills"
    write_skill_files(root, [SkillDoc("First", "a"), SkillDoc("Second", "b")])

    write_skill_files(root, [SkillDoc("First", "changed")])

    assert sorted(path.name for path in root.iterdir()) == ["First"]
    assert (root / "First" / "SKILL.md").read_text(encoding="utf-8").endswith("changed\n")


def test_the_catalog_points_at_each_file_and_escapes_markup(tmp_path):
    skills = [SkillDoc("A & <B>", "body", "Does <things>")]
    locations = write_skill_files(tmp_path / "s", skills)

    catalog = render_skill_catalog(skills, locations)

    assert "<name>A &amp; &lt;B&gt;</name>" in catalog
    assert "<description>Does &lt;things&gt;</description>" in catalog
    assert "<location>" + escape(str(locations["A & <B>"])) + "</location>" in catalog


def test_secret_names_are_listed_sorted_without_duplicates():
    block = render_secret_names(["TOKEN_B", "TOKEN_A", "TOKEN_B", ""])

    assert block.index("TOKEN_A") < block.index("TOKEN_B")
    assert block.count("TOKEN_B") == 1


def test_no_secrets_means_no_block():
    assert render_secret_names([]) == ""


def test_the_suffix_joins_the_catalog_and_the_secret_names(tmp_path):
    skills = [SkillDoc("Plan", "body")]
    locations = write_skill_files(tmp_path / "s", skills)

    suffix = render_prompt_suffix(skills, locations, ["API_KEY"])

    assert suffix.index("<SKILLS>") < suffix.index("<CUSTOM_SECRETS>")
    assert "<secret>API_KEY</secret>" in suffix


def test_the_suffix_is_empty_when_there_is_nothing_to_say():
    assert render_prompt_suffix([], {}, []) == ""


def test_a_skill_without_a_written_file_is_left_out_of_the_suffix():
    assert render_prompt_suffix([SkillDoc("Lost", "x")], {}, []) == ""
