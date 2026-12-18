"""Daily database backup (non-functional requirement: automated backups during off-peak hours).

    python backup_db.py                 writes backups/food_ordering-YYYYMMDD-HHMM.sql and keeps the newest 14

Schedule it for e.g. 04:00:
  Linux/macOS  crontab -e   ->   0 4 * * *  cd /path/to/backend && python backup_db.py
  Windows      Task Scheduler -> daily 04:00 -> python backup_db.py (start in the backend folder)
Copy the backups folder to cloud storage (Google Drive, S3 ...) so one dead disk cannot lose everything.
Needs the `mysqldump` program (installed with MySQL / XAMPP; add its folder to PATH).
"""
import glob
import os
import subprocess
import sys
from datetime import datetime

from config import Config

KEEP = 14
out_dir = os.path.join(os.path.dirname(os.path.abspath(__file__)), "backups")
os.makedirs(out_dir, exist_ok=True)
target = os.path.join(out_dir, f"{Config.DB_NAME}-{datetime.now():%Y%m%d-%H%M}.sql")

cmd = ["mysqldump", "-h", Config.DB_HOST, "-P", str(Config.DB_PORT), "-u", Config.DB_USER,
       "--single-transaction", "--routines", Config.DB_NAME]
env = dict(os.environ, MYSQL_PWD=Config.DB_PASSWORD)          # keeps the password off the command line
try:
    with open(target, "wb") as fh:
        subprocess.run(cmd, stdout=fh, env=env, check=True)
except (OSError, subprocess.CalledProcessError) as exc:
    if os.path.exists(target):
        os.remove(target)
    sys.exit(f"Backup failed: {exc}")

for old in sorted(glob.glob(os.path.join(out_dir, f"{Config.DB_NAME}-*.sql")))[:-KEEP]:
    os.remove(old)
print("Backup saved to", target)
