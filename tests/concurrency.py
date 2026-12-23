"""Bounded local concurrency and row policy checks. Never target a public site."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from time import perf_counter
from admin_agents_api import qa_origin, compose
from collaboration_api import Fixture, key


def run():
    with ExitStack() as stack:
        f = Fixture(stack, qa_origin())
        msg = f.a.write("/messages/" + f.bob["id"], body="并发验收", client_id=key())
        tid = f.a.write("/tasks", title="并发验收", agent_id=f.xid, client_id=key())["id"]
        # A single backend connection must lose all user scope at COMMIT.
        sql = f"""
        BEGIN;
        SET ROLE hub_user;
        SELECT count(*) FROM message;
        SELECT set_config('hub.uid','{f.alice["id"]}',true);
        SELECT count(*) FROM message WHERE id={msg["id"]};
        SELECT count(*) FROM task WHERE id='{tid}';
        COMMIT;
        SELECT count(*) FROM task;
        BEGIN;
        SELECT set_config('hub.uid','{f.other["id"]}',true);
        SELECT count(*) FROM message WHERE id={msg["id"]};
        SELECT count(*) FROM task WHERE id='{tid}';
        ROLLBACK;
        """
        result = compose("exec", "-T", "db", "psql", "-XqAt", "-U", "postgres",
                         "-d", "app", "-v", "ON_ERROR_STOP=1", "-c", sql)
        assert result.splitlines() == ["0", f.alice["id"], "1", "1", "0", f.other["id"], "0", "0"]
        print("PASS no-context, owner, cross-user and pooled connection visibility")
        calls = [(f.a, "/conversations"), (f.b, "/messages/" + f.alice["id"]),
                 (f.x, "/agent/inbox"), (f.a, "/settings")]

        def read(n):
            client, path = calls[n % len(calls)]
            start = perf_counter()
            client.read(path)
            return perf_counter() - start

        with ThreadPoolExecutor(max_workers=8) as pool:
            start = perf_counter()
            times = sorted(pool.map(read, range(160)))
            total = perf_counter() - start
            print(f"PASS 160 reads / 8 workers, {160/total:.1f} req/s, p95 {times[151]*1000:.0f}ms")
            def claim(_):
                return f.x.post("/agent/tasks/" + tid + "/claim", json={"client_id":key()}).status_code
            statuses = list(pool.map(claim, range(8)))
            assert statuses.count(200) == 1 and statuses.count(409) == 7, statuses
            print("PASS one lease issued for 8 competing requests")


if __name__ == "__main__":
    run()
