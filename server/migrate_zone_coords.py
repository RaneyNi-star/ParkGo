# -*- coding: utf-8 -*-
"""为停车区域增加地图坐标（lng/lat）并创建 sp_set_zone_coords 存储过程。

用法： python server/migrate_zone_coords.py
说明：
  1. 先备份 parking_zone 全量数据与相关存储过程到 backup/zone_coords_before_<时间>.json；
  2. 增量添加 lng/lat 列（可重复执行，已存在则跳过）；
  3. 从 database/02_procedures_triggers_events.sql 中重建 sp_set_zone_coords；
  4. 仅当区域尚未设置坐标且位置描述仍是初始种子文本时，写入鉴湖校区示意坐标与新的位置描述；
  5. 保留车位 ID、编号与全部历史业务数据，不重建数据库。
"""
import datetime
import json
import re
from pathlib import Path

from db import BASE_DIR, get_admin_conn

# 鉴湖校区（南湖校区北院）示意坐标：lng/lat 为 GCJ-02 近似值，非精确测绘
SEED_COORDS = {
    "A": ("A区·东门地面停车场", "东门入口旁，近第一教学楼", 114.3458750, 30.5132910, "工大路东门（2号门）内南侧，北教三东侧"),
    "B": ("B区·新能源充电专区", "西门南侧，配 10 个充电桩", 114.3421630, 30.5132910, "洪兴巷西门南侧，北舍宿舍区北侧，配10个充电桩"),
    "C": ("C区·地下车库", "图书馆地下负一层", 114.3441200, 30.5133790, "爱特楼（原鉴主楼）地下负一层"),
    "D": ("D区·临时停车区", "南门访客通道旁", 114.3443360, 30.5119540, "雄楚大道南门（鉴湖大门）访客通道旁"),
}


def migrate():
    root = Path(BASE_DIR)
    conn = get_admin_conn()
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT * FROM parking_zone ORDER BY zone_id")
            zones = cur.fetchall()
            backup = {"zones": zones}
            cur.execute("SELECT routine_name AS n FROM information_schema.routines "
                        "WHERE routine_schema = DATABASE() AND routine_type = 'PROCEDURE'")
            existing_procs = {r["n"] for r in cur.fetchall()}
            for name in ("sp_create_zone", "sp_update_zone", "sp_set_zone_coords"):
                if name in existing_procs:
                    cur.execute("SHOW CREATE PROCEDURE " + name)
                    row = cur.fetchone()
                    if row and row.get("Create Procedure"):
                        backup[name] = row["Create Procedure"]
            target = root / "backup" / ("zone_coords_before_" + datetime.datetime.now().strftime("%Y%m%d_%H%M%S") + ".json")
            target.write_text(json.dumps(backup, ensure_ascii=False, default=str, indent=2), encoding="utf-8")
            print("已备份区域与存储过程：" + str(target))

            cur.execute("SHOW COLUMNS FROM parking_zone LIKE 'lng'")
            if not cur.fetchone():
                cur.execute("ALTER TABLE parking_zone ADD COLUMN lng DECIMAL(10,7) NULL COMMENT '地图经度（GCJ-02，可空=未定位）' AFTER location_desc")
            cur.execute("SHOW COLUMNS FROM parking_zone LIKE 'lat'")
            if not cur.fetchone():
                cur.execute("ALTER TABLE parking_zone ADD COLUMN lat DECIMAL(10,7) NULL COMMENT '地图纬度（GCJ-02，可空=未定位）' AFTER lng")

            source = (root / "database/02_procedures_triggers_events.sql").read_text(encoding="utf-8")
            sql = re.search(r"CREATE PROCEDURE sp_set_zone_coords\(.*?END\$\$", source, re.S).group(0)[:-2]
            cur.execute("DROP PROCEDURE IF EXISTS sp_set_zone_coords")
            cur.execute(sql)

            for code, (name, old_desc, lng, lat, new_desc) in SEED_COORDS.items():
                cur.execute("SELECT zone_id, location_desc, lng, lat FROM parking_zone WHERE zone_code=%s", (code,))
                row = cur.fetchone()
                if not row:
                    continue
                if row["lng"] is not None or row["lat"] is not None:
                    continue  # 已有坐标（可能被管理员手工调整过），不覆盖
                desc = row["location_desc"]
                if desc in (old_desc, ""):
                    cur.execute("UPDATE parking_zone SET lng=%s, lat=%s, location_desc=%s WHERE zone_id=%s",
                                (lng, lat, new_desc, row["zone_id"]))
                else:
                    cur.execute("UPDATE parking_zone SET lng=%s, lat=%s WHERE zone_id=%s", (lng, lat, row["zone_id"]))
            cur.execute("SELECT zone_id, zone_code, zone_name, lng, lat, location_desc FROM parking_zone ORDER BY zone_id")
            for row in cur.fetchall():
                print("  %(zone_code)s %(zone_name)s -> lng=%(lng)s lat=%(lat)s | %(location_desc)s" % row)
        print("区域坐标迁移完成：现有车位、预约与停车记录均未改动。")
    finally:
        conn.close()


if __name__ == "__main__":
    migrate()