"""Pull yesterday's OEE for every line to a CSV. Needs an API key with `plant:read`.

    RACKLORE_URL=https://api.example.com RACKLORE_KEY=rk_live_... python oee_to_csv.py > oee.csv
"""
import csv, os, sys
from datetime import datetime, timedelta, timezone
from racklore_client import Racklore

api = Racklore(os.environ["RACKLORE_URL"], os.environ["RACKLORE_KEY"])
end = datetime.now(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)
rows = api.iter_oee(grain="day", from_=end - timedelta(days=1), to=end)
out = csv.writer(sys.stdout); out.writerow(["line_id", "day", "oee"])
out.writerows((r["line_id"], r["period_start"][:10], r["oee"]) for r in rows)
