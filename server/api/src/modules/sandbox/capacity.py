from dataclasses import dataclass

from .driver import RunnerInfo
from .quota import Limits


@dataclass(frozen=True)
class Capacity:
    total: int
    memory_slots: int
    cpu_slots: int
    admin_limit: int


def capacity(host: RunnerInfo, quota: Limits) -> Capacity:
    reserved = host.memory_mib * quota.reserve_percent // 100
    memory_slots = max(0, host.memory_mib - reserved) // quota.planning_memory_mib
    if host.memory_available_mib is not None:
        # Available memory already reflects the running sandboxes in this sample.
        free_slots = max(0, host.memory_available_mib - reserved) // quota.planning_memory_mib
        memory_slots = min(memory_slots, host.running_sandboxes + free_slots)
    cpu_slots = host.cpu_millicores // 1000
    return Capacity(min(memory_slots, cpu_slots, quota.max_live), memory_slots, cpu_slots, quota.max_live)
