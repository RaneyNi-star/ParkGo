"""Non-destructive floor migration: python server/migrate_layout.py.

Keeps business rows and backs up the two procedures and view before replacing them.
Safe to run again; existing floor assignments are retained.
"""
import datetime
import json
import re
from pathlib import Path

from db import BASE_DIR, get_admin_conn


def migrate():
    root = Path(BASE_DIR)
    schema = (root / "database/01_schema.sql").read_text(encoding="utf-8")
    procedures = (root / "database/02_procedures_triggers_events.sql").read_text(encoding="utf-8")
    definitions = {
        name: re.search(r"CREATE PROCEDURE " + name + r"\(.*?END\$\$", procedures, re.S).group(0)[:-2]
        for name in ("sp_create_space", "sp_update_space")
    }
    view = re.search(r"CREATE OR REPLACE VIEW v_space_status AS.*?;", schema, re.S).group(0)
    conn = get_admin_conn()
    try:
        with conn.cursor() as cur:
            backup = {}
            for name in definitions:
                cur.execute("SHOW CREATE PROCEDURE " + name)
                backup[name] = cur.fetchone()
            cur.execute("SHOW CREATE VIEW v_space_status")
            backup["v_space_status"] = cur.fetchone()
            cur.execute("SELECT space_id, zone_id, version FROM parking_space ORDER BY space_id")
            backup["spaces"] = cur.fetchall()
            target = root / "backup" / ("layout_before_" + datetime.datetime.now().strftime("%Y%m%d_%H%M%S_%f") + ".json")
            target.write_text(json.dumps(backup, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
            print("Saved migration backup:", target)
            cur.execute("SHOW COLUMNS FROM parking_space LIKE 'floor_level'")
            if not cur.fetchone():
                cur.execute("ALTER TABLE parking_space ADD COLUMN floor_level SMALLINT NOT NULL DEFAULT 0 AFTER zone_id")
                # Only the known demo underground garage has an established floor.
                cur.execute("SELECT zone_id FROM parking_zone WHERE zone_name='C区·地下车库'")
                zone = cur.fetchone()
                if zone:
                    cur.execute("UPDATE parking_space SET floor_level=-1, version=version+1 WHERE zone_id=%s", (zone["zone_id"],))
            for name, sql in definitions.items():
                cur.execute("DROP PROCEDURE IF EXISTS " + name)
                try:
                    cur.execute(sql)
                except Exception:
                    cur.execute(backup[name]["Create Procedure"])
                    raise
            cur.execute(view)
            cur.execute("SELECT floor_level, COUNT(*) AS spaces FROM parking_space GROUP BY floor_level ORDER BY floor_level DESC")
            print("Floor migration complete:", cur.fetchall())
    finally:
        conn.close()


if __name__ == "__main__":
    migrate()
