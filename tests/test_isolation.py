import os
import subprocess
import uuid

import pytest

from core.isolation import Pair, command, isolated_add


def test_cleanup(monkeypatch):
    calls = []

    def timeout(cmd, **kwargs):
        calls.append(cmd)
        if len(calls) == 1:
            raise subprocess.TimeoutExpired(cmd, 8)

    monkeypatch.setattr(subprocess, "run", timeout)
    with pytest.raises(subprocess.TimeoutExpired):
        isolated_add(Pair(a=1, b=2))
    assert calls[1] == ["docker", "rm", "-f", calls[0][5]]


@pytest.mark.skipif(not os.getenv("CHECK_DOCKER"), reason="opt-in live Docker probe")
def test_docker():
    assert isolated_add(Pair(a=19, b=23)) == 42
    args = command("harness-probe-" + uuid.uuid4().hex)
    args[-1] = """import os
assert os.getuid()==65532
assert os.listdir('/sys/class/net')==['lo']
assert os.statvfs('/').f_flag & os.ST_RDONLY
assert open('/sys/fs/cgroup/pids.max').read().strip()=='16'
assert int(open('/sys/fs/cgroup/memory.max').read())==96*1024**2
q,p=map(int,open('/sys/fs/cgroup/cpu.max').read().split())
assert q/p==0.5
"""
    subprocess.run(args, timeout=10, check=True)


@pytest.mark.skipif(not os.getenv("CHECK_DOCKER"), reason="opt-in Docker timeout")
def test_timeout_container_removed(monkeypatch):
    from core import isolation

    token = uuid.uuid4().hex
    monkeypatch.setattr(isolation, "PROGRAM", "import time\ntime.sleep(30)")
    monkeypatch.setattr(
        isolation, "uuid", type("Ids", (), {"uuid4": lambda: uuid.UUID(token)})
    )
    with pytest.raises(subprocess.TimeoutExpired):
        isolated_add(Pair(a=1, b=2))
    remaining = subprocess.check_output(
        ["docker", "ps", "-aq", "--filter", f"name=harness-job-{token}"], text=True
    )
    assert not remaining.strip()
