"""The in-process queue follows the SQS contract: bounded, invisible while held, gone once acked."""

import pytest
from app.adapters.queue import memory
from app.adapters.queue.memory import MemoryQueue


async def test_a_message_is_delivered_once_until_it_is_released_or_acked():
    queue = MemoryQueue()
    await queue.send(b"job-1")
    [first] = await queue.receive(wait_seconds=0)
    assert first.body == b"job-1"
    assert await queue.receive(wait_seconds=0) == []  # held: invisible
    await queue.extend(first.receipt, 0)
    [again] = await queue.receive(wait_seconds=0)
    assert again.body == b"job-1" and again.receipt != first.receipt
    await queue.ack(again.receipt)
    await queue.extend(first.receipt, 0)  # a stale receipt changes nothing
    assert await queue.receive(wait_seconds=0) == []


async def test_order_and_two_at_a_time():
    queue = MemoryQueue()
    for n in range(3):
        await queue.send(f"m{n}".encode())
    got = await queue.receive(2, wait_seconds=0)
    assert [d.body for d in got] == [b"m0", b"m1"]
    assert [d.body for d in await queue.receive(2, wait_seconds=0)] == [b"m2"]


async def test_a_waiting_receive_wakes_for_a_new_message():
    import asyncio

    queue = MemoryQueue()
    task = asyncio.create_task(queue.receive(wait_seconds=5))
    await asyncio.sleep(0.05)
    await queue.send(b"late")
    assert [d.body for d in await asyncio.wait_for(task, 2)] == [b"late"]


async def test_bounds_are_enforced(monkeypatch):
    queue = MemoryQueue()
    for body in (b"", b"x" * 4097):
        with pytest.raises(ValueError, match="bounded"):
            await queue.send(body)
    with pytest.raises(ValueError, match="receive"):
        await queue.receive(3)
    with pytest.raises(ValueError, match="visibility"):
        await queue.extend("r", 121)
    monkeypatch.setattr(memory, "MAX_PENDING", 1)
    await queue.send(b"a")
    with pytest.raises(ValueError, match="full"):
        await queue.send(b"b")
