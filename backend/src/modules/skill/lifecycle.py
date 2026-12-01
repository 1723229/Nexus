from enum import StrEnum


class SkillState(StrEnum):
    DRAFT = "draft"
    EVALUATING = "evaluating"
    REVIEW = "review"
    PUBLISHED = "published"
    ARCHIVED = "archived"


_TRANSITIONS: dict[SkillState, frozenset[SkillState]] = {
    SkillState.DRAFT: frozenset({SkillState.EVALUATING}),
    SkillState.EVALUATING: frozenset({SkillState.REVIEW, SkillState.DRAFT}),
    SkillState.REVIEW: frozenset({SkillState.PUBLISHED, SkillState.DRAFT}),
    SkillState.PUBLISHED: frozenset({SkillState.ARCHIVED}),
    SkillState.ARCHIVED: frozenset(),
}


def can_transition(current: SkillState | str, target: SkillState | str) -> bool:
    return SkillState(target) in _TRANSITIONS[SkillState(current)]
