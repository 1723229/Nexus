import pytest

from src.modules.skill.lifecycle import SkillState, can_transition


@pytest.mark.parametrize(
    ("current", "target"),
    [
        (SkillState.DRAFT, SkillState.EVALUATING),
        (SkillState.EVALUATING, SkillState.REVIEW),
        (SkillState.REVIEW, SkillState.PUBLISHED),
        (SkillState.PUBLISHED, SkillState.ARCHIVED),
    ],
)
def test_skill_lifecycle_allows_ordered_transitions(current: SkillState, target: SkillState) -> None:
    assert can_transition(current, target)


def test_skill_lifecycle_rejects_publishing_draft() -> None:
    assert not can_transition(SkillState.DRAFT, SkillState.PUBLISHED)
