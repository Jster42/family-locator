from custom_components.family_locator.trailvyu_relay import web_members

def test_default_preserves_existing_privacy():
    assert web_members({}, {"a": {}, "b": {}}) == set()
    assert web_members({"web_view_members": ["a", "missing"]}, {"a": {}, "b": {}}) == {"a"}

def test_all_members_includes_future_members():
    settings = {"web_view_all_members": True, "web_view_members": ["a"]}
    assert web_members(settings, {"a": {}, "b": {}}) == {"a", "b"}
    settings["web_view_all_members"] = False
    assert web_members(settings, {"a": {}, "b": {}}) == {"a"}
