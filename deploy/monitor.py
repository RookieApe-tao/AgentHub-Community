"""Publish numeric host metrics only. Never mount the backup directory in the console."""
import json
import os
from pathlib import Path
import shutil
import time


def cpu():
    fields = Path("/proc/stat").read_text().splitlines()[0].split()[1:9]
    ticks = list(map(int, fields))
    return sum(ticks), ticks[3] + ticks[4]


def snapshot():
    total, idle = cpu()
    time.sleep(1)
    end, rest = cpu()
    mem = {line.split(":")[0]: int(line.split()[1]) * 1024
           for line in Path("/proc/meminfo").read_text().splitlines()
           if line.startswith(("MemTotal:", "MemAvailable:"))}
    disk = shutil.disk_usage("/opt/agenthub")
    backups = [p.stat() for p in Path("/var/backups/agenthub").glob("app-*.dump")
               if not p.is_symlink() and p.is_file() and p.stat().st_size]
    last = max(backups, key=lambda x: x.st_mtime, default=None)
    return dict(at=int(time.time()), cpu=round(100 * (1 - (rest-idle)/(end-total)), 1),
                memory=mem["MemTotal"], available=mem["MemAvailable"],
                disk=disk.total, free=disk.free, backups=len(backups),
                latest=int(last.st_mtime) if last else 0, size=last.st_size if last else 0)


if __name__ == "__main__":
    folder = Path("/opt/agenthub/metrics")
    folder.mkdir(mode=0o755, exist_ok=True)
    pending = folder / "snapshot.tmp"
    pending.write_text(json.dumps(snapshot()))
    os.chmod(pending, 0o644)
    pending.replace(folder / "snapshot.json")
