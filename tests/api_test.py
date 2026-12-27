# -*- coding: utf-8 -*-
"""
智慧停车管理系统 · 后端 REST 接口冒烟测试（43 项断言）

覆盖：登录态校验、剩余车位/空闲车位查询（存储过程）、预约/取消/重复预约拦截、
      占用/离场/重复离场、车辆增删改查与触发器车牌校验、越权访问被 403 拦截、
      注册、管理员概览/统计/区域与车位 CRUD/乐观锁 409/操作日志/过期处理/数据库对象/网页备份等。

前置条件：已执行 python server/init_db.py 重置为演示数据，并已启动后端 python server/app.py
用法：    python tests/api_test.py
"""
import json
import os
import sys

import requests

BASE = os.environ.get("PARKGO_BASE", "http://127.0.0.1:5000").rstrip("/")
ok_cnt = 0
fail_cnt = 0


def check(name, cond, extra=""):
    global ok_cnt, fail_cnt
    if cond:
        ok_cnt += 1
        print(f"[PASS] {name} {extra}")
    else:
        fail_cnt += 1
        print(f"[FAIL] {name} {extra}")


def login(user, pwd="123456"):
    s = requests.Session()
    r = s.post(BASE + "/api/login", json={"username": user, "password": pwd})
    assert r.status_code == 200, r.text
    return s


# 1. 未登录访问被拒绝
r = requests.get(BASE + "/api/summary")
check("未登录访问返回 401", r.status_code == 401, r.text[:80])

# 2. 错误密码
r = requests.post(BASE + "/api/login", json={"username": "user2", "password": "wrong"})
check("错误密码返回 401", r.status_code == 401)

# 3. 车主 user2 登录
s2 = login("user2")
me = s2.get(BASE + "/api/me").json()["data"]["user"]
check("user2 登录", me["username"] == "user2" and me["role"] == "owner", json.dumps(me, ensure_ascii=False))

summary = s2.get(BASE + "/api/summary").json()["data"]
print("  summary:", summary["total"])
check("剩余车位查询", summary["total"]["total_cnt"] == 40 and summary["total"]["free_cnt"] >= 30)

spaces = s2.get(BASE + "/api/spaces").json()["data"]["list"]
check("车位列表返回 40 条", len(spaces) == 40)
free_spaces = [x for x in spaces if x["status"] == "free" and x["space_type"] == "normal"]
target = free_spaces[0]
print("  目标车位:", target["space_no"], target["space_id"])

free_api = s2.get(BASE + "/api/spaces/free?type=normal").json()["data"]["list"]
check("存储过程 sp_get_free_spaces", len(free_api) > 0 and all(x["space_type"] == "normal" for x in free_api))

vehicles = s2.get(BASE + "/api/vehicles").json()["data"]["list"]
check("我的车辆", len(vehicles) >= 1, [v["plate_no"] for v in vehicles])
v2 = vehicles[0]

# 4. 预约
r = s2.post(BASE + "/api/reservations", json={"space_id": target["space_id"], "vehicle_id": v2["vehicle_id"], "hold_minutes": 30})
d = r.json()
check("预约车位成功", r.status_code == 200 and d["ok"], d.get("message"))
res_id = d["data"]["res_id"]

# 5. 重复预约同一车位（其他用户）—— user4 尝试预约同一个车位应该失败
s4 = login("user4")
v4 = s4.get(BASE + "/api/vehicles").json()["data"]["list"][0]
r = s4.post(BASE + "/api/reservations", json={"space_id": target["space_id"], "vehicle_id": v4["vehicle_id"], "hold_minutes": 30})
check("同一车位被预约后他人不可再预约", r.status_code == 400, r.json().get("message"))

# 6. user2 去占用别的车位 -> 应失败（已有预约）
other = [x for x in free_spaces if x["space_id"] != target["space_id"]][0]
r = s2.post(BASE + "/api/parking/occupy", json={"space_id": other["space_id"], "vehicle_id": v2["vehicle_id"]})
check("有预约时占用其他车位被拒绝", r.status_code == 400, r.json().get("message"))

# 7. user2 在预约车位入场
r = s2.post(BASE + "/api/parking/occupy", json={"space_id": target["space_id"], "vehicle_id": v2["vehicle_id"]})
d = r.json()
check("凭预约入场占用成功", r.status_code == 200 and d["ok"] and d["data"]["res_id"] == res_id, d.get("message"))
record_id = d["data"]["record_id"]

# 8. 我的预约状态变为 used；我的停车有 active
myres = s2.get(BASE + "/api/reservations/my").json()["data"]["list"]
check("预约状态变为已核销", any(x["res_id"] == res_id and x["status"] == "used" for x in myres))
mypark = s2.get(BASE + "/api/parking/my").json()["data"]
check("我的停车显示在停记录", len(mypark["active"]) == 1 and mypark["active"][0]["record_id"] == record_id, mypark["active"][0]["estimated_fee"] if mypark["active"] else "")

# 9. 车位状态变为 occupied
sp = [x for x in s2.get(BASE + "/api/spaces").json()["data"]["list"] if x["space_id"] == target["space_id"]][0]
check("车位状态为 occupied", sp["status"] == "occupied")

# 10. 离场结算
r = s2.post(BASE + f"/api/parking/{record_id}/exit")
d = r.json()
check("离场结算成功", r.status_code == 200 and d["ok"], d.get("message"))
check("离场后车位恢复空闲", [x for x in s2.get(BASE + "/api/spaces").json()["data"]["list"] if x["space_id"] == target["space_id"]][0]["status"] == "free")

# 11. 重复离场应失败
r = s2.post(BASE + f"/api/parking/{record_id}/exit")
check("重复离场被拒绝", r.status_code == 400, r.json().get("message"))

# 12. 车辆 CRUD
r = s2.post(BASE + "/api/vehicles", json={"plate_no": "鄂A7B8C9", "vehicle_type": "normal", "brand": "测试车", "color": "红色"})
d = r.json()
check("新增车辆", r.status_code == 200 and d["ok"], d.get("message"))
new_vid = d["data"]["vehicle_id"]
r = s2.post(BASE + "/api/vehicles", json={"plate_no": "ABC123", "vehicle_type": "normal"})
check("非法车牌被触发器拒绝", r.status_code == 400, r.json().get("message"))
r = s2.put(BASE + f"/api/vehicles/{new_vid}", json={"plate_no": "鄂A7B8C9", "vehicle_type": "normal", "brand": "测试车改", "color": "蓝色"})
check("修改车辆", r.status_code == 200 and r.json()["ok"])
r = s2.delete(BASE + f"/api/vehicles/{new_vid}")
check("删除车辆（存储过程）", r.status_code == 200 and r.json()["ok"], r.json().get("message"))
r = s2.delete(BASE + f"/api/vehicles/{v2['vehicle_id']}")
check("有记录的车辆不可删除", r.status_code == 400, r.json().get("message"))

# 13. 越权访问管理接口
r = s2.get(BASE + "/api/admin/users")
check("车主访问管理接口返回 403", r.status_code == 403)

# 14. 注册新用户
import random
uname = "tester" + str(random.randint(1000, 9999))
r = requests.post(BASE + "/api/register", json={"username": uname, "password": "abc123456", "real_name": "测试用户", "phone": "13912345678"})
check("注册新用户", r.status_code == 200 and r.json()["ok"], r.json().get("message"))
r = requests.post(BASE + "/api/register", json={"username": uname, "password": "abc123456", "real_name": "重复", "phone": "13912345678"})
check("重复用户名注册被拒绝", r.status_code == 400, r.json().get("message"))
s_new = login(uname, "abc123456")
check("新用户登录", s_new.get(BASE + "/api/me").status_code == 200)

# 15. 管理员
sa = login("admin")
ov = sa.get(BASE + "/api/admin/overview").json()["data"]
check("管理员概览", ov["total"]["total_cnt"] == 40, ov["today"])
rev = sa.get(BASE + "/api/admin/stats/revenue?days=7").json()["data"]["list"]
check("营收统计存储过程", len(rev) >= 1, rev)
spend = sa.get(BASE + "/api/admin/stats/spending?limit=8").json()["data"]["list"]
check("消费排行存储过程", len(spend) >= 1)
users = sa.get(BASE + "/api/admin/users").json()["data"]["list"]
check("用户列表", len(users) >= 8)

r = sa.post(BASE + "/api/admin/zones", json={"zone_name": "E区·测试区", "location_desc": "测试位置"})
d = r.json()
check("新增区域（存储过程）", r.status_code == 200 and d["ok"], d.get("message"))
zone_id = d["data"]["zone_id"]
r = sa.post(BASE + "/api/admin/spaces", json={"zone_id": zone_id, "space_no": "E01", "space_type": "normal", "hourly_rate": 6})
d = r.json()
check("新增车位（存储过程）", r.status_code == 200 and d["ok"], d.get("message"))
sid = d["data"]["space_id"]
sp_e = [x for x in sa.get(BASE + "/api/spaces").json()["data"]["list"] if x["space_id"] == sid][0]
# 乐观锁冲突：用过期的 version 更新
r = sa.put(BASE + f"/api/admin/spaces/{sid}", json={"zone_id": zone_id, "space_no": "E01", "space_type": "normal", "hourly_rate": 7, "status": "free", "version": sp_e["version"] + 5})
check("乐观锁冲突返回 409", r.status_code == 409, r.json().get("message"))
r = sa.put(BASE + f"/api/admin/spaces/{sid}", json={"zone_id": zone_id, "space_no": "E01", "space_type": "normal", "hourly_rate": 7, "status": "maintenance", "version": sp_e["version"]})
d = r.json()
check("正确版本号更新车位", r.status_code == 200 and d["ok"], d.get("message"))
new_ver = d["data"]["new_version"]
r = sa.delete(BASE + f"/api/admin/spaces/{sid}")
d = r.json()
check("删除车位（存储过程）", r.status_code == 200 and d["ok"], d.get("message"))
r = sa.delete(BASE + f"/api/admin/zones/{zone_id}")
check("删除区域（存储过程）", r.status_code == 200 and r.json()["ok"], r.json().get("message"))
r = sa.delete(BASE + "/api/admin/zones/1")
check("有车位的区域不可删除", r.status_code == 400, r.json().get("message"))

logs = sa.get(BASE + "/api/admin/logs?limit=20").json()["data"]
check("操作日志", len(logs["list"]) > 0 and len(logs["actions"]) >= 5, logs["actions"])
r = sa.post(BASE + "/api/admin/expire-now")
check("手动处理过期预约", r.status_code == 200, r.json().get("message"))
obj = sa.get(BASE + "/api/admin/db-objects").json()["data"]
check("数据库对象读取", len(obj["tables"]) == 7 and len(obj["procedures"]) == 17 and len(obj["triggers"]) == 12, obj["runtime"])
r = sa.post(BASE + "/api/admin/backup")
check("网页触发备份", r.status_code == 200, r.json().get("message"))
backs = sa.get(BASE + "/api/admin/backups").json()["data"]["list"]
check("备份列表", len(backs) >= 1, backs[:1])

# 16. 管理员取消他人预约 & 重置密码
s1 = login("user1")
res1 = [x for x in s1.get(BASE + "/api/reservations/my").json()["data"]["list"] if x["status"] == "pending"]
if res1:
    r = sa.post(BASE + f"/api/reservations/{res1[0]['res_id']}/cancel")
    check("管理员取消他人预约", r.status_code == 200, r.json().get("message"))
else:
    print("  (user1 无 pending 预约，跳过)")

print(f"\n==== 通过 {ok_cnt} 项，失败 {fail_cnt} 项 ====")
sys.exit(1 if fail_cnt else 0)