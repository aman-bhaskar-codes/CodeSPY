import json
import sqlite3
import sys

db = sqlite3.connect(":memory:")
print(
    json.dumps(
        {
            "python": sys.version_info[:2],
            "sqlite": db.execute("select 6*7").fetchone()[0],
        }
    )
)
