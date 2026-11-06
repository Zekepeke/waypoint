"""Who may remove a must-visit place the group voted on (Story 41), and what happens when its voter leaves."""

from app.services import must_visit_rules as rules

MEMBERS = {"own": {"role": "owner"}, "ed": {"role": "editor"}, "ed2": {"role": "editor"}}
GROUP = {"placeId": "a", "name": "A", "addedBy": "ed", "addedByVote": True}
HAND = {"placeId": "b", "name": "B", "addedBy": "ed"}


def test_only_the_owner_may_remove_a_group_pick():
    assert rules.can_remove(GROUP, MEMBERS, "own") is True
    assert rules.can_remove(GROUP, MEMBERS, "ed") is False  # the member whose vote decided it
    assert rules.can_remove(GROUP, MEMBERS, "ed2") is False


def test_a_hand_added_place_is_removed_by_whoever_added_it_or_the_owner():
    assert rules.can_remove(HAND, MEMBERS, "ed") is True
    assert rules.can_remove(HAND, MEMBERS, "own") is True
    assert rules.can_remove(HAND, MEMBERS, "ed2") is False


def test_a_member_leaving_takes_their_own_places_but_not_the_groups():
    assert rules.without_member([GROUP, HAND], MEMBERS, "ed") == [GROUP]
    assert rules.without_member([GROUP], MEMBERS, "ed") is None
