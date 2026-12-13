from datetime import timedelta

import pytest

from app.core.security import (
    MemoryRateLimiter,
    generate_referral_code,
    is_valid_referral_code,
    parse_duration,
)


def test_parse_duration():
    assert parse_duration("30m") == timedelta(minutes=30)
    assert parse_duration("12h") == timedelta(hours=12)
    assert parse_duration("7d") == timedelta(days=7)
    assert parse_duration("perm") is None


@pytest.mark.parametrize("value", ["", "0d", "abc", "5w", "-1d", "99999d", "1d; drop table users"])
def test_parse_duration_rejects_bad_input(value):
    with pytest.raises(ValueError):
        parse_duration(value)


def test_referral_codes():
    codes = {generate_referral_code() for _ in range(500)}
    assert len(codes) == 500
    assert all(is_valid_referral_code(c) for c in codes)
    assert not is_valid_referral_code("../../etc")
    assert not is_valid_referral_code("ABCDEFGH")


async def test_memory_rate_limiter():
    limiter = MemoryRateLimiter()
    results = [await limiter.hit("k", limit=3, window=10) for _ in range(5)]
    assert results == [True, True, True, False, False]
    assert await limiter.hit("other", limit=3, window=10)
