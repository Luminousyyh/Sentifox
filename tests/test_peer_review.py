import asyncio

import httpx
import json
import pytest

from sentifox.adapters.delegate import Ledger, STAGES
from sentifox.services.peer_review import STAGE, Session, Task, catalogue, components, parsed, run


def test_topology_and_source_counts(tmp_path):
    (tmp_path / "a.py").write_text("class A:\n def f(self): pass\nasync def g(): pass\n")
    assert catalogue(tmp_path) == [Task("a.py", 1, 1, 1, 2)]
    assert components(9, [(1, 2), (2, 1), (2, 3), (4, 6)]) == [3, 2]
    for answer in ['{"id":7,"count":2}', '{"id":true,"count":2}', '{"id":1,"count":-1}']:
        with pytest.raises(ValueError):
            parsed(answer, [1])


@pytest.mark.parametrize("fail", [False, True])
def test_end_to_end_with_fake_transport(tmp_path, fail):
    s = Session([Task(f"test_{i}.py", i, 2, 1, i + 2) for i in range(6)], "f" * 40)
    db = Ledger(tmp_path / "budget.sqlite3")
    trace = tmp_path / "public.json"
    calls = []

    def handler(req):
        payload = json.loads(req.content)
        calls.append(payload)
        if fail:
            return httpx.Response(401, text="secret error")
        user = payload["messages"][1]["content"]
        agent = int(user.split("agent ", 1)[1].split()[0].rstrip("."))
        if len(calls) <= 6:
            target, count = (agent + 1) % 6, agent + 2
        else:
            target = (agent - 1) % 6
            count = target + 2
        message = {"content": json.dumps({"id": target, "count": count})}
        return httpx.Response(200, json={
            "usage": {"prompt_tokens": 40, "completion_tokens": 10}, "id": "private" + str(len(calls)),
            "choices": [{"finish_reason": "stop", "message": message}],
        })

    async def check():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            return await run(s, db, "secret", trace, 2, 0, client)

    assert asyncio.run(check()) != fail
    result = json.loads(trace.read_text())
    assert "secret" not in trace.read_text() and "private" not in trace.read_text()
    assert db.report()["stages"][STAGE][0] == len(calls) == (1 if fail else 12)
    if fail:
        assert result["status"] == "stopped" and result["agents"] == 0
    else:
        assert result["verified"] == result["accepted"] == 6
        assert result["teams"] == [6] and result["status"] == "complete"
        assert result["input"] == 480 and result["output"] == 120
        assert len({e["receipt"] for e in result["events"]}) == 12
        assert len(calls) <= STAGES[STAGE][0]
