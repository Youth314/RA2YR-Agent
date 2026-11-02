"""Which logical CPU each seat may use.

The old engine is kept on a single core per process; giving every seat its own
core stops several instances from fighting over one core. The selection uses the
physical-core topology Windows reports whenever possible, so two seats never
share the two threads of one hyper-threaded core, and falls back to even logical
numbers when the topology cannot be read.
"""

from __future__ import annotations

#: .NET's ``Process.ProcessorAffinity`` addresses processor group 0 through a
#: signed mask, so bit 63 cannot be set or read back; CPUs 0-62 are addressable.
MAX_CPU = 62


def settings(config) -> dict:
    """Validate the optional ``cpu_affinity`` block; affinity is on by default."""
    if not isinstance(config, dict):
        raise ValueError("game config must be a JSON object")
    raw = config.get("cpu_affinity")
    if raw is None:
        return {"enabled": True, "cores": None}
    if not isinstance(raw, dict):
        raise ValueError("cpu_affinity must be an object")
    unknown = set(raw) - {"enabled", "cores"}
    if unknown:
        raise ValueError("cpu_affinity has unknown field(s): " + ", ".join(sorted(unknown)))
    enabled = raw.get("enabled", True)
    if not isinstance(enabled, bool):
        raise ValueError("cpu_affinity.enabled must be a boolean")
    cores = raw.get("cores")
    if cores is not None:
        if not isinstance(cores, list) or not cores:
            raise ValueError("cpu_affinity.cores must be a nonempty list of logical CPU numbers")
        for cpu in cores:
            if isinstance(cpu, bool) or not isinstance(cpu, int) or not 0 <= cpu <= MAX_CPU:
                raise ValueError(
                    f"cpu_affinity.cores entries must be integers from 0 to {MAX_CPU}")
        if len(set(cores)) != len(cores):
            raise ValueError("cpu_affinity.cores must not repeat a logical CPU")
        cores = list(cores)
    return {"enabled": enabled, "cores": cores}


def order_cores(topology) -> list[int]:
    """Logical CPUs to hand out: one per physical core, P cores first.

    ``topology`` is ``[(efficiency class, [logical CPUs]), ...]`` in the order
    Windows reports the cores. Hybrid systems report a higher class for P cores,
    which take the early seats because they are the faster ones; sorting keeps
    the reported core order within one class.
    """
    cores = [(efficiency, cpus) for efficiency, cpus in topology if cpus]
    cores.sort(key=lambda item: -item[0])
    return [cpus[0] for _efficiency, cpus in cores]


def allocation(seat, settings, *, topology=None, logical=None) -> tuple[int, int, str]:
    """``(cpu, mask, note)`` for one seat.

    An explicit ``cores`` list wins; otherwise the physical-core topology is
    used, and even logical numbers are the last resort. A seat beyond the
    available pool wraps around deterministically and says so in ``note``.
    """
    if isinstance(seat, bool) or not isinstance(seat, int) or seat < 0:
        raise ValueError("seat must be a nonnegative integer")
    pool = settings.get("cores")
    if pool:
        cpu = pool[seat % len(pool)]
        note = "" if seat < len(pool) else f"seat {seat} wraps to cpu {cpu} (cores list)"
        return cpu, 1 << cpu, note
    ordered = order_cores(topology) if topology else []
    if ordered:
        cpu = ordered[seat % len(ordered)]
        note = "" if seat < len(ordered) else (
            f"seat {seat} wraps to cpu {cpu}: {len(ordered)} physical core(s) available")
        return cpu, 1 << cpu, note
    cpu = 2 * seat
    if isinstance(logical, int) and logical > 0 and cpu >= logical:
        pairs = max(1, logical // 2)
        cpu = 2 * (seat % pairs)
        note = f"seat {seat} wraps to cpu {cpu}: {logical} logical CPU(s) available"
    else:
        note = ""
    return cpu, 1 << cpu, note
