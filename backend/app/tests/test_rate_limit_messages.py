"""A rate limit says, in plain words, what was too much and when the caller can go again."""

import pytest

from app import rate_limit
from app.errors import RateLimited
from app.rate_limit import SlidingWindow, wait_words


@pytest.mark.parametrize(("seconds", "words"), [
    (0, "in a few seconds"), (9.9, "in a few seconds"), (17, "in about 15 seconds"), (52, "in about 50 seconds"),
    (59, "in about a minute"), (60, "in about a minute"), (61, "in about 2 minutes"), (2950, "in about 50 minutes"),
])
def test_waits_are_said_the_way_people_say_them(seconds: float, words: str) -> None:
    assert wait_words(seconds) == words


def test_the_limit_says_when_the_oldest_call_in_the_window_ages_out() -> None:
    window = SlidingWindow(3600.0, "You can plan another {wait}.")
    window.hit("u", 2, now=0.0)
    window.hit("u", 2, now=600.0)
    with pytest.raises(RateLimited) as refused:
        window.hit("u", 2, now=1200.0)
    assert refused.value.message == "You can plan another in about 40 minutes."  # the call at 0 frees up at 3600


@pytest.mark.parametrize("window", [rate_limit.generation_window, rate_limit.regeneration_window,
                                    rate_limit.chat_window, rate_limit.upload_window, rate_limit.places_window])
def test_the_limits_that_people_hit_say_what_they_were_doing(window: SlidingWindow) -> None:
    window.hit("u", 1, now=0.0)
    with pytest.raises(RateLimited) as refused:
        window.hit("u", 1, now=1.0)
    assert refused.value.message and "{wait}" not in refused.value.message and "Too many requests" not in refused.value.message
    window.reset()
