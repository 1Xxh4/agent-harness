"""Docker boundary for one fixed arithmetic job. Never accepts executable input."""

import json
import subprocess
import uuid

from core.tools import Pair, Tool, ToolError

PROGRAM = """import sys,json
p=json.load(sys.stdin)
print(p['a']+p['b'])
"""


def command(name):
    return [
        "docker",
        "run",
        "--rm",
        "-i",
        "--name",
        name,
        "--pull=never",
        "--network=none",
        "--read-only",
        "--cap-drop=ALL",
        "--security-opt=no-new-privileges",
        "--user=65532:65532",
        "--memory=96m",
        "--memory-swap=96m",
        "--cpus=0.5",
        "--pids-limit=16",
        "--tmpfs=/job:rw,noexec,nosuid,nodev,size=1m,mode=700,uid=65532,gid=65532",
        "--workdir=/job",
        "python:3.14-slim",
        "python",
        "-I",
        "-B",
        "-c",
        PROGRAM,
    ]


def isolated_add(pair: Pair) -> int:
    if max(abs(pair.a), abs(pair.b)) > 10**18:
        raise ValueError("input_limit")
    name = "harness-job-" + uuid.uuid4().hex
    try:
        proc = subprocess.run(
            command(name),
            input=pair.model_dump_json(),
            capture_output=True,
            text=True,
            timeout=8,
            check=True,
        )
    except (subprocess.TimeoutExpired, subprocess.CalledProcessError) as failure:
        cleanup = subprocess.run(
            ["docker", "rm", "-f", name], capture_output=True, timeout=5, check=False
        )
        if (
            cleanup
            and cleanup.returncode
            and b"No such container" not in cleanup.stderr
        ):
            raise ToolError("sandbox_cleanup_failed") from None
        if isinstance(failure, subprocess.CalledProcessError):
            raise ToolError("sandbox_exit") from None
        raise
    if len(proc.stdout.encode()) > 64:
        raise ValueError("output_limit")
    value = json.loads(proc.stdout)
    if type(value) is not int:
        raise ValueError("invalid_result")
    return value


ISOLATED_ADD = Tool(
    "add", "Add two integers inside Docker", Pair, isolated_add, timeout=14
)

SANDBOX = Tool(
    "sandbox_add",
    "Fixed Docker arithmetic job",
    Pair,
    isolated_add,
    "sandbox.add",
    15,
    replay_safe=True,
)
