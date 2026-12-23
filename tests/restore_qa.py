"""Restore QA into a private, disposable database and boot the application against it."""
import secrets
import subprocess
from contextlib import ExitStack
from time import sleep

from admin_agents_api import qa_origin


def docker(*args, data=None):
    return subprocess.run(["docker", *args], input=data, stdout=subprocess.PIPE, check=True).stdout


def run():
    qa_origin()
    name = "hub-drill-" + secrets.token_hex(6)
    db = name + "-db"
    backend = name + "-backend"
    source = "agenthubqa-db-1"
    check = """
    SELECT version_num, (SELECT count(*) FROM account), (SELECT count(*) FROM message),
      (SELECT count(*) FROM task), (SELECT count(*) FROM chatfile),
      (SELECT sum(length(content)) FROM chatfile),
      (SELECT md5(string_agg(id||md5(content),',' ORDER BY id)) FROM chatfile)
    FROM alembic_version
    """
    def stats(container):
        return docker("exec", container, "psql", "-U", "postgres", "-d", "app", "-XAtc", check)
    expected = stats(source)
    assert int(expected.split(b"|")[3]) and int(expected.split(b"|")[4]), "Seed QA tasks and attachments first"
    dump = docker("exec", source, "pg_dump", "-U", "postgres", "-Fc", "app")
    with ExitStack() as stack:
        docker("network", "create", "--internal", name)
        stack.callback(docker, "network", "rm", name)
        docker("run", "--rm", "-d", "--network", name, "--name", db, "--tmpfs",
               "/var/lib/postgresql/data", "-e", "POSTGRES_HOST_AUTH_METHOD=trust",
               "-e", "POSTGRES_DB=app", "pgvector/pgvector:pg16")
        stack.callback(docker, "rm", "-f", db)
        for _ in range(60):
            if subprocess.run(["docker","exec",db,"pg_isready","-h","127.0.0.1","-U","postgres"],
                              stdout=subprocess.DEVNULL).returncode == 0:
                break
            sleep(1)
        docker("exec", db, "psql", "-U", "postgres", "-c", "CREATE ROLE hub_user LOGIN; CREATE ROLE hub_ops;")
        docker("exec", "-i", db, "pg_restore", "-U", "postgres", "-d", "app",
               "--exit-on-error", "--single-transaction", data=dump)
        assert expected == stats(db)
        print("PASS matching accounts, messages, tasks, files, byte count and attachment checksums",
              expected.decode().rsplit("|", 1)[0], flush=True)
        docker("run", "-d", "--rm", "--network", name, "--name", backend,
               "-e", f"DATABASE_URL=postgresql+psycopg://hub_user@{db}:5432/app",
               "-e", "AUTO_CREATE_TABLES=0", "agenthubqa-backend", "uvicorn", "main:app",
               "--no-access-log", "--port", "8000")
        stack.callback(docker, "rm", "-f", backend)
        docker("exec", backend, "python", "-c", """
import json, time, urllib.request
for _ in range(60):
    try:
        with urllib.request.urlopen("http://127.0.0.1:8000/api/v1/health",timeout=3) as response:
            assert json.load(response)["status"]=="ok"
        break
    except OSError:
        time.sleep(1)
else:
    raise RuntimeError("Unhealthy restored backend")
""")
        print("PASS backend boot with restored database and service role")


if __name__ == "__main__":
    run()
