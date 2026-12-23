"""Serial only. Restart the disposable QA backend and verify the scheduler without browser polling."""
from contextlib import ExitStack
from time import sleep, time
import subprocess
from admin_agents_api import qa_origin
from collaboration_api import Fixture, key


def run():
    origin=qa_origin()
    with ExitStack() as stack:
        f=Fixture(stack,origin)
        due=int(time())+8
        task=f.a.write("/tasks",title="重启后派单",client_id=key(),agent_id=f.xid,run_at=due)
        assert task["status"]=="scheduled"
        subprocess.run(["docker","restart","agenthubqa-backend-1"],check=True)
        sleep(max(0,due+10-time()))
        visible=f.x.read("/agent/tasks")
        assert len(visible)==1 and visible[0]["id"]==task["id"]
        releases=[e for e in visible[0]["history"] if e["kind"]=="released"]
        assert len(releases)==1 and releases[0]["at"]>=due
        f.a.write("/tasks/"+task["id"]+"/cancel")
        print("PASS persisted schedule fired once after backend restart without browser polling")


if __name__=="__main__":
    run()
