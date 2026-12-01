"""Finding what a provider offers by starting it: the real scripted agent as a child process, no database."""

import asyncio
import sys
from pathlib import Path

from src.infrastructure.acp.providers import ProviderRegistry, ProviderSpec
from src.modules.session.discovery import DiscoveryCache

AGENT = Path(__file__).resolve().parents[2] / "fixtures" / "minimal_acp.py"


class Clock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


def _cache(tmp_path, clock=None, **options) -> DiscoveryCache:
    registry = ProviderRegistry(
        [
            ProviderSpec("mock", "Mock", (sys.executable, str(AGENT))),
            ProviderSpec("broken", "Broken", (sys.executable, "-c", "raise SystemExit(3)")),
        ]
    )
    return DiscoveryCache(registry=registry, scratch_root=tmp_path, clock=clock or Clock(), timeout=20, **options)


async def test_a_provider_is_asked_for_its_models_and_efforts(tmp_path):
    found = await _cache(tmp_path).capabilities("mock")

    assert found is not None
    options = found.options
    assert [value.name for value in options.models] == ["model-a", "model-b"]
    assert options.model_option_id == "model" and options.effort_option_id == "reasoning_effort"
    assert "" in [value.value for value in options.efforts]  # the agent's own default is a value


async def test_the_answer_is_kept_until_it_expires(tmp_path):
    clock = Clock()
    cache = _cache(tmp_path, clock, ttl=300)

    await cache.capabilities("mock")
    clock.now += 299
    await cache.capabilities("mock")
    assert cache.probes == 1

    clock.now += 2
    await cache.capabilities("mock")
    assert cache.probes == 2


async def test_many_askers_at_once_start_one_probe(tmp_path):
    cache = _cache(tmp_path)

    answers = await asyncio.gather(*(cache.capabilities("mock") for _ in range(8)))

    assert cache.probes == 1
    assert all(answer is answers[0] for answer in answers)


async def test_a_provider_that_cannot_start_has_no_answer_and_is_asked_again_soon(tmp_path):
    clock = Clock()
    cache = _cache(tmp_path, clock, failure_ttl=30)

    assert await cache.capabilities("broken") is None
    assert await cache.capabilities("broken") is None
    assert cache.probes == 1  # not started again on every page load

    clock.now += 31
    assert await cache.capabilities("broken") is None
    assert cache.probes == 2


async def test_a_provider_that_is_not_enabled_has_no_answer_and_is_not_started(tmp_path):
    cache = _cache(tmp_path)

    assert await cache.capabilities("nobody") is None
    assert cache.probes == 0


async def test_one_asker_giving_up_does_not_stop_the_probe_for_the_others(tmp_path):
    cache = _cache(tmp_path)
    impatient = asyncio.ensure_future(cache.capabilities("mock"))
    patient = asyncio.ensure_future(cache.capabilities("mock"))
    await asyncio.sleep(0)
    impatient.cancel()

    assert await patient is not None
    assert cache.probes == 1
