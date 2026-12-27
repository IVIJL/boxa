"""Run only with the sandboxed fixture paths described in the proof record."""
import hashlib
import http.client
import json
import os
import sqlite3
from pathlib import Path
import subprocess as sp
import sys
import time

sys.path.insert(0, "/integration")
import web_hooks

assert Path.home() == Path("/tmp/user") and Path("/test/new/t3").is_file()
workspace = Path("/tmp/sample")
data = Path("/tmp/labtest")
workspace.mkdir()
data.mkdir()
assert not (data / "userdata").exists()
old_environment = None
original_threads = None
original_pid = None
expected = "3a391f2ed19a3661b8813a950f12fe1d08369dd0c2876099ef37c080f7a25f75"
for path, version in (("/old", "0.1.16"), ("/test/new", "0.1.18")):
    dist = Path(path)
    client = dist / "client"
    binary = dist / "t3"
    html = (client / "index.html").read_bytes()
    matches = hashlib.sha256(html).hexdigest() == expected
    print(version, "launch.py HTML pin", matches, "old ChatView present",
          (client / web_hooks.CHAT).exists(), "old terminal present",
          (client / web_hooks.TERMINAL_MODULE).exists(), flush=True)
    try:
        built = web_hooks.build(client, html)
    except (OSError, RuntimeError) as err:
        print(version, "web_hooks.build rejected:", str(err)[:160])
        assert version == "0.1.18" and not matches
    else:
        print(version, "Lab assets generated:", len(built))
        assert version == "0.1.16" and matches and len(built) == 4
    def run(*args):
        return sp.check_output([binary, *args, "--base-dir", data],
                               cwd=workspace, timeout=30, text=True, stderr=sp.PIPE)
    with (data / "process.log").open("ab") as log:
        proc = sp.Popen([binary, "--base-dir", data, "--host", "127.0.0.1",
                         "--port", "39830", "--no-browser"], env=dict(os.environ,
                          T3CODE_AUTO_BOOTSTRAP_PROJECT_FROM_CWD="false"),
                        stdin=sp.DEVNULL, stdout=log, stderr=log, cwd=data)
        try:
            for i in range(120):
                if proc.poll() is not None:
                    raise RuntimeError(f"server exited {proc.returncode}")
                conn = http.client.HTTPConnection("127.0.0.1",39830,timeout=3)
                try:
                    conn.request("GET","/.well-known/t3/environment")
                    resp=conn.getresponse()
                    if resp.status == 200:
                        desc=json.loads(resp.read())
                        break
                except OSError:
                    pass
                finally:
                    conn.close()
                time.sleep(.25)
            else:
                raise TimeoutError("startup")
            assert desc["serverVersion"] == version
            env_id=desc["environmentId"]
            if old_environment is None:
                old_environment=env_id
                run("project","add",str(workspace),"--title","Synthetic Boxa")
            assert old_environment==env_id
            db = sqlite3.connect((data / "userdata/statev2.sqlite").as_uri()+"?mode=ro", uri=True)
            pid, = db.execute("SELECT project_id FROM projection_projects WHERE workspace_root = ? AND deleted_at IS NULL",(str(workspace),)).fetchone()
            db.close()
            if original_pid is None:
                original_pid = pid
            assert pid == original_pid
            sp.run(["node","/test/blank.cjs",binary,pid,env_id],timeout=45,check=True)
            threads = json.loads(run("thread","list","--project",str(workspace),"--json"))
            assert isinstance(threads,list) and len(threads)==2
            ids={item["threadId"]: bool(item.get("settled")) for item in threads}
            assert all(t["runtimeMode"]=="approval-required" and t["projectId"]==pid for t in threads)
            assert len(ids)==2
            if original_threads is None:
                original_threads=ids
                assert sum(bool(t.get("settled")) for t in threads)==1
            else:
                assert ids==original_threads and sum(bool(t.get("settled")) for t in threads)==1
                print("Both empty thread IDs and one Settled state preserved")
            print(version,"server boot, synthetic project lookup OK, threads",len(threads),
                  "same environment",env_id==old_environment,flush=True)
        finally:
            proc.terminate()
            try:
                proc.wait(timeout=10)
            except sp.TimeoutExpired:
                proc.kill()
                proc.wait()

