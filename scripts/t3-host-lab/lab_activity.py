"""Read-only background activity checks shared by the picker and its sleep guard."""
from contextlib import closing
import json
import re
import subprocess as sp

import routing

# A detached Claude agent can outlive a completed run with an idle provider
# and an empty pendingBackgroundTasks array. Conversely a crashed provider
# can leave 'running' forever. Never refresh this deadline just by polling.
SUBAGENTS = """
    SELECT s.thread_id
    FROM orchestration_v2_projection_subagents s
    JOIN orchestration_v2_projection_threads t ON t.thread_id = s.thread_id
    WHERE s.status = 'running' AND s.completed_at IS NULL
      AND t.deleted_at IS NULL AND t.archived_at IS NULL
      AND julianday(s.updated_at) BETWEEN julianday('now', '-15 minutes')
                                     AND julianday('now', '+1 minute')
"""


def enabled():
    settings = routing.DATA / "userdata/settings.json"
    data = json.loads(settings.read_text())
    if not isinstance(data, dict):
        raise ValueError("Invalid Lab settings")
    return data.get("keepAwakeWhileAgentsWork", True) is True


def subagents(db):
    return bool(db.execute("SELECT EXISTS (" + SUBAGENTS + ")").fetchone()[0])


def lab_work():
    with closing(routing.open_db()) as db:
        return subagents(db) or bool(db.execute("""
            SELECT EXISTS (SELECT 1 FROM orchestration_v2_projection_runs
                           WHERE status IN ('preparing','starting','running')
                           AND completed_at IS NULL)
                OR EXISTS (
                    SELECT 1 FROM orchestration_v2_projection_provider_threads p
                    JOIN orchestration_v2_projection_threads t ON t.thread_id=p.thread_id
                    JOIN json_each(p.payload_json, '$.pendingBackgroundTasks') task
                    WHERE t.deleted_at IS NULL AND t.archived_at IS NULL
                      AND julianday(p.updated_at) BETWEEN julianday('now','-15 minutes')
                                                     AND julianday('now','+1 minute')
                      AND json_extract(task.value,'$.kind') IN ('subagent','background_task')
                      AND json_extract(task.value,'$.needsUserAction') IS NOT 1)
        """).fetchone()[0])


# ADR 0037. Both a spawn worker and an adopted worker use python -m jobs.worker
# until the *whole tree* ends. Inspect only the fixed argv prefix in the
# Container, even on old images. No job files or command arguments leave it.
WORKER_CHECK = r"""
import os
for pid in os.listdir('/proc'):
    if not pid.isdecimal():
        continue
    try:
        with open('/proc/'+pid+'/cmdline','rb') as f:
            parts=f.read(96).split(b'\0')
    except OSError:
        continue
    if parts[1:3]==[b'-m',b'jobs.worker'] and os.path.basename(parts[0]).startswith(b'python'):
        raise SystemExit(0)
raise SystemExit(3)
"""


def has_job(cid):
    if not re.fullmatch('[a-f0-9]{64}', cid):
        raise ValueError("Invalid container identity")
    result = sp.run(["docker", "exec", "-u", "node", "-w", "/", cid,
                     "/usr/bin/python3", "-IBS", "-c", WORKER_CHECK],
                    stdin=sp.DEVNULL, stdout=sp.DEVNULL, stderr=sp.DEVNULL, timeout=3)
    if result.returncode not in (0, 3):
        raise RuntimeError("Cannot verify Job workers")
    return result.returncode == 0


def jobs(stopping):
    # Filter by the actual per-Project volume before probing. No new containers,
    # docker socket mounts, shell expansion, or access to a project's checkout.
    output = sp.check_output([
        "docker", "ps", "-q", "--no-trunc", "--filter", "name=^/boxa-",
        "--filter", "volume=/home/node/.local/state/boxa/jobs",
    ], stdin=sp.DEVNULL, stderr=sp.DEVNULL, timeout=3, text=True)
    unknown = False
    for cid in output.splitlines():
        if stopping.is_set():
            return False
        try:
            if has_job(cid):
                return True
        except (OSError, ValueError, RuntimeError, sp.SubprocessError):
            unknown = True  # A stopping project must not hide a different live Job.
    if unknown:
        raise RuntimeError("Incomplete Docker snapshot")
    return False
