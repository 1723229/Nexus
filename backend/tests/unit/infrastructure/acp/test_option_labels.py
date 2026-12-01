from src.infrastructure.acp.contracts import OptionValue, option_labels, resolve_option

DSH_MODELS = (
    OptionValue('["platform","model-a"]', "model-a", "platform"),
    OptionValue('["platform","model-b"]', "model-b", "platform"),
)


def test_a_unique_name_is_the_label():
    assert option_labels(DSH_MODELS) == ["model-a", "model-b"]


def test_a_name_two_groups_share_is_told_apart_by_its_group():
    values = (OptionValue("one", "fast", "alpha"), OptionValue("two", "fast", "beta"), OptionValue("three", "slow", "beta"))

    assert option_labels(values) == ["alpha/fast", "beta/fast", "slow"]


def test_a_shared_name_without_a_group_falls_back_to_the_value():
    values = (OptionValue("one", "same"), OptionValue("two", "same"))

    assert option_labels(values) == ["one", "two"]


def test_a_label_and_a_value_both_resolve_to_the_agents_value():
    assert resolve_option("model-b", DSH_MODELS) == '["platform","model-b"]'
    assert resolve_option('["platform","model-b"]', DSH_MODELS) == '["platform","model-b"]'


def test_a_choice_that_matches_nothing_is_passed_on_unchanged_for_the_agent_to_refuse():
    assert resolve_option("no-such-model", DSH_MODELS) == "no-such-model"


def test_the_empty_value_is_a_real_choice_and_resolves_to_itself():
    efforts = (OptionValue("", "Provider default"), OptionValue("high", "High"))

    assert resolve_option("", efforts) == ""
    assert resolve_option("Provider default", efforts) == ""
