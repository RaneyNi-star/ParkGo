# -*- coding: utf-8 -*-
"""
智慧停车管理系统 · 并发控制自动化测试（真实并发，直连运行中的后端 HTTP 接口 + 数据库校验）

覆盖的并发控制场景：
  [T1] 多用户并发预约同一个空闲车位  -> 只能 1 人成功（存储过程内 SELECT ... FOR UPDATE 行锁 + 状态二次校验）
  [T2] 多用户并发直接占用同一个车位  -> 只能 1 人成功（同上）
  [T3] 同一辆车并发预约多个不同车位  -> 只能成功 1 个（触发器校验“每车最多一条有效预约” + 行锁）
  [T4] 管理员并发修改同一车位（乐观锁）-> 仅 1 个版本号生效，其余 409 冲突（version 字段 CAS）
  [T5] 隔离级别对比：REPEATABLE READ 与 READ COMMITTED 下的不可重复读/幻读差异
  [T6] 两个事务交叉加行锁（SELECT ... FOR UPDATE）-> InnoDB 自动检测死锁 1213 并回滚其中一个

前置条件：
  1. 已初始化数据库并启动后端：python server/app.py（默认 http://127.0.0.1:5000）；
  2. Python 已安装 requests、pymysql；
  3. 测试脚本通过 server/db.py 读取 config.json（或环境变量 PARKGO_DB_PORT /
     PARKGO_ADMIN_PORT / PARKGO_ADMIN_USER / PARKGO_ADMIN_PASSWORD）以管理员账号连接数据库做校验与清理。

用法：
    python tests/concurrency_test.py                 # 默认 8 个并发线程，测试结束后清理测试数据
    python tests/concurrency_test.py --threads 12
    python tests/concurrency_test.py --keep          # 保留测试创建的用户/车辆/记录，便于人工查看
    python tests/concurrency_test.py --base http://127.0.0.1:5000
    PARKGO_DB_PORT=3307 PARKGO_ADMIN_PORT=3307 python tests/concurrency_test.py   # 私有测试实例
"""
import argparse
import os
import random
import sys
import threading
import time
import traceback

import pymysql
import requests

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "server"))

from db import get_admin_conn  # noqa: E402

# ---------------------------------------------------------------------------
# 全局统计
# ---------------------------------------------------------------------------
RESULTS = []          # [(编号, 标题, 是否通过, 说明)]
ADMIN = None          # pymysql 连接（root/管理员）
RUN_TAG = "cc%d" % (int(time.time()) % 100000)
CREATED_USER_IDS = []
CREATED_SESSIONS = []  # [(session, base_url, role)]


def record(code, title, passed, detail=""):
    RESULTS.append((code, title, bool(passed), detail))
    flag = "PASS" if passed else "FAIL"
    print("  [%s] %s  %s" % (flag, code, title))
    if detail:
        for line in str(detail).splitlines():
            print("        " + line)


def aquery(sql, args=None):
    with ADMIN.cursor() as cur:
        cur.execute(sql, args or ())
        return cur.fetchall()


def aexecute(sql, args=None):
    with ADMIN.cursor() as cur:
        cur.execute(sql, args or ())
    ADMIN.commit()


# ---------------------------------------------------------------------------
# HTTP 小工具
# ---------------------------------------------------------------------------
def call(sess, method, url, **kw):
    """返回 (http_status, json_body)。"""
    try:
        r = sess.request(method, url, timeout=30, **kw)
        try:
            body = r.json()
        except Exception:
            body = {"ok": False, "message": r.text[:200]}
        return r.status_code, body
    except Exception as e:  # noqa: BLE001
        return 0, {"ok": False, "message": "请求异常: %r" % (e,)}


def register_user(base, username, password="Test@123456"):
    """通过存储过程 sp_register_user 注册一个车主账号，返回 user_id。"""
    s = requests.Session()
    st, body = call(s, "POST", base + "/api/register", json={
        "username": username, "password": password,
        "real_name": "并发测试" + username[-4:], "phone": "138" + str(random.randint(10000000, 99999999)),
    })
    if not body.get("ok"):
        raise RuntimeError("注册失败 %s: %s %s" % (username, st, body.get("message")))
    return int(body["data"]["user_id"])


def login(base, username, password="Test@123456"):
    s = requests.Session()
    st, body = call(s, "POST", base + "/api/login", json={"username": username, "password": password})
    if not body.get("ok"):
        raise RuntimeError("登录失败 %s: %s %s" % (username, st, body.get("message")))
    return s


def make_plate(used):
    """生成一个未被占用的合法车牌（鄂A + 5 位数字）。"""
    for _ in range(200):
        p = "鄂A%05d" % random.randint(10000, 99999)
        if p in used:
            continue
        if aquery("SELECT 1 FROM vehicle WHERE plate_no=%s", (p,)):
            continue
        used.add(p)
        return p
    raise RuntimeError("无法生成唯一车牌")


def add_vehicle(sess, base, plate):
    st, body = call(sess, "POST", base + "/api/vehicles", json={
        "plate_no": plate, "vehicle_type": "normal", "brand": "测试车", "color": "白色"})
    if not body.get("ok"):
        raise RuntimeError("新增车辆失败 %s: %s %s" % (plate, st, body.get("message")))
    return int(body["data"]["vehicle_id"])


class Actor(object):
    """一个测试参与者：账号 + 会话 + 一辆车。"""

    def __init__(self, base, idx, used_plates):
        self.username = "%s_%02d" % (RUN_TAG, idx)
        self.user_id = register_user(base, self.username)
        CREATED_USER_IDS.append(self.user_id)
        self.sess = login(base, self.username)
        CREATED_SESSIONS.append(self.sess)
        self.plate = make_plate(used_plates)
        self.vehicle_id = add_vehicle(self.sess, base, self.plate)


def free_spaces(n):
    rows = aquery("SELECT space_id, space_no, hourly_rate, zone_id, space_type, version "
                  "FROM parking_space WHERE status='free' ORDER BY space_id")
    if len(rows) < n:
        raise RuntimeError("空闲车位不足：需要 %d 个，实际 %d 个（可先执行 python server/init_db.py 重置数据）"
                           % (n, len(rows)))
    return rows[:n]


def parallel_run(tasks):
    """用 Barrier 让所有线程在同一时刻发起请求，返回与 tasks 同序的结果列表。"""
    n = len(tasks)
    barrier = threading.Barrier(n)
    out = [None] * n

    def worker(i, fn):
        try:
            barrier.wait(timeout=30)
            out[i] = fn()
        except Exception as e:  # noqa: BLE001
            out[i] = (0, {"ok": False, "message": "线程异常: %r" % (e,)})

    threads = [threading.Thread(target=worker, args=(i, fn)) for i, fn in enumerate(tasks)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=120)
    return out


# ---------------------------------------------------------------------------
# T1 并发预约同一车位
# ---------------------------------------------------------------------------
def test_concurrent_reserve(base, actors):
    sp = free_spaces(1)[0]
    sid, sno = int(sp["space_id"]), sp["space_no"]

    def task(a):
        return lambda: call(a.sess, "POST", base + "/api/reservations",
                            json={"space_id": sid, "vehicle_id": a.vehicle_id, "hold_minutes": 30})

    t0 = time.time()
    res = parallel_run([task(a) for a in actors])
    cost = (time.time() - t0) * 1000
    succ = [a for a, (st, b) in zip(actors, res) if b.get("ok")]
    fail = [(a.username, st, b.get("message")) for a, (st, b) in zip(actors, res) if not b.get("ok")]
    db_res = aquery("SELECT COUNT(*) AS c FROM reservation WHERE space_id=%s AND status='pending'", (sid,))[0]["c"]
    db_status = aquery("SELECT status FROM parking_space WHERE space_id=%s", (sid,))[0]["status"]
    deadlock_retry = sum(1 for _, st, _ in fail if st == 503)   # 存储过程捕获 1213 死锁并重试后仍失败，返回可重试提示
    ok = (len(succ) == 1 and db_res == 1 and db_status == "reserved"
          and all(st in (400, 409, 503) for _, st, _ in fail))
    detail = ("车位 %s(id=%d)，并发 %d 个请求，耗时 %.0f ms\n"
              "成功 %d 个：%s\n失败 %d 个（其中死锁自动回滚并提示重试 %d 个）：%s\n"
              "数据库校验：pending 预约数=%s，车位状态=%s"
              % (sno, sid, len(actors), cost, len(succ),
                 [a.username for a in succ],
                 len(fail), deadlock_retry,
                 ["%s(%s %s)" % x for x in fail[:4]] + (["..."] if len(fail) > 4 else []),
                 db_res, db_status))
    record("T1", "多用户并发预约同一车位，仅 1 人成功", ok, detail)
    return sid, (succ[0] if succ else None)


# ---------------------------------------------------------------------------
# T2 并发占用同一车位
# ---------------------------------------------------------------------------
def test_concurrent_occupy(base, actors):
    sp = free_spaces(1)[0]
    sid, sno = int(sp["space_id"]), sp["space_no"]

    def task(a):
        return lambda: call(a.sess, "POST", base + "/api/parking/occupy",
                            json={"space_id": sid, "vehicle_id": a.vehicle_id})

    t0 = time.time()
    res = parallel_run([task(a) for a in actors])
    cost = (time.time() - t0) * 1000
    succ = [a for a, (st, b) in zip(actors, res) if b.get("ok")]
    fail = [(a.username, st, b.get("message")) for a, (st, b) in zip(actors, res) if not b.get("ok")]
    db_rec = aquery("SELECT COUNT(*) AS c FROM parking_record WHERE space_id=%s AND status='parking'", (sid,))[0]["c"]
    db_status = aquery("SELECT status FROM parking_space WHERE space_id=%s", (sid,))[0]["status"]
    deadlock_retry = sum(1 for _, st, _ in fail if st == 503)
    ok = (len(succ) == 1 and db_rec == 1 and db_status == "occupied"
          and all(st in (400, 409, 503) for _, st, _ in fail))
    detail = ("车位 %s(id=%d)，并发 %d 个请求，耗时 %.0f ms\n"
              "成功 %d 个：%s\n失败 %d 个（其中死锁自动回滚并提示重试 %d 个）：%s\n"
              "数据库校验：在停记录数=%s，车位状态=%s"
              % (sno, sid, len(actors), cost, len(succ),
                 [a.username for a in succ],
                 len(fail), deadlock_retry,
                 ["%s(%s %s)" % x for x in fail[:4]] + (["..."] if len(fail) > 4 else []),
                 db_rec, db_status))
    record("T2", "多用户并发占用同一车位，仅 1 人成功", ok, detail)
    return sid, (succ[0] if succ else None)


# ---------------------------------------------------------------------------
# T3 同一车辆并发预约多个车位
# ---------------------------------------------------------------------------
def test_same_vehicle_multi_space(base, actor):
    spaces = free_spaces(4)
    sids = [int(s["space_id"]) for s in spaces]
    tasks = []
    n_threads = 8
    for i in range(n_threads):
        sid = sids[i % len(sids)]
        tasks.append(lambda sid=sid: call(actor.sess, "POST", base + "/api/reservations",
                                          json={"space_id": sid, "vehicle_id": actor.vehicle_id, "hold_minutes": 30}))
    res = parallel_run(tasks)
    succ = [b for st, b in res if b.get("ok")]
    msgs = sorted(set(b.get("message", "") for st, b in res if not b.get("ok")))
    db_cnt = aquery("SELECT COUNT(*) AS c FROM reservation WHERE vehicle_id=%s AND status='pending'",
                    (actor.vehicle_id,))[0]["c"]
    ok = len(succ) == 1 and db_cnt == 1
    detail = ("车辆 %s，%d 个线程轮询抢 %d 个空闲车位 %s\n"
              "成功 %d 个；数据库有效预约数=%s；失败原因集合：%s"
              % (actor.plate, n_threads, len(sids), [s["space_no"] for s in spaces],
                 len(succ), db_cnt, msgs[:4]))
    record("T3", "同一辆车并发预约多个车位，仅 1 条有效预约", ok, detail)


# ---------------------------------------------------------------------------
# T4 乐观锁：并发修改同一车位
# ---------------------------------------------------------------------------
def test_optimistic_lock(base):
    admin = login(base, "admin", "123456")
    sp = free_spaces(1)[0]
    sid = int(sp["space_id"])
    orig = aquery("SELECT space_id, zone_id, space_no, space_type, hourly_rate, status, version "
                  "FROM parking_space WHERE space_id=%s", (sid,))[0]
    ver = int(orig["version"])
    rates = [round(float(orig["hourly_rate"]) + 0.01 * (i + 1), 2) for i in range(6)]

    def task(rate):
        payload = {"zone_id": int(orig["zone_id"]), "space_no": orig["space_no"],
                   "space_type": orig["space_type"], "hourly_rate": rate,
                   "status": orig["status"], "version": ver}
        return lambda: call(admin, "PUT", base + "/api/admin/spaces/%d" % sid, json=payload)

    res = parallel_run([task(r) for r in rates])
    succ_idx = [i for i, (st, b) in enumerate(res) if b.get("ok")]
    conflicts = [st for st, b in res if st == 409]
    now = aquery("SELECT hourly_rate, version FROM parking_space WHERE space_id=%s", (sid,))[0]
    ok = (len(succ_idx) == 1 and len(conflicts) == len(rates) - 1
          and int(now["version"]) == ver + 1
          and abs(float(now["hourly_rate"]) - rates[succ_idx[0]]) < 1e-9) if succ_idx else False
    detail = ("车位 %s 初始版本 v%d、费率 %.2f；%d 个管理员并发提交修改（携带相同 version=v%d）\n"
              "HTTP 200 成功 %d 个，HTTP 409 乐观锁冲突 %d 个\n"
              "数据库最终：version=%s，hourly_rate=%s（成功者的值=%s）\n"
              "若没有 version 字段，6 次修改会互相覆盖（丢失更新）；乐观锁使后到者全部失败并提示刷新。"
              % (orig["space_no"], ver, float(orig["hourly_rate"]), len(rates), ver,
                 len(succ_idx), len(conflicts), now["version"], now["hourly_rate"],
                 rates[succ_idx[0]] if succ_idx else None))
    record("T4", "乐观锁 version 防丢失更新：并发修改仅 1 个生效，其余 409", ok, detail)

    # 还原原始费率，避免污染演示数据
    try:
        call(admin, "PUT", base + "/api/admin/spaces/%d" % sid, json={
            "zone_id": int(orig["zone_id"]), "space_no": orig["space_no"],
            "space_type": orig["space_type"], "hourly_rate": float(orig["hourly_rate"]),
            "status": orig["status"], "version": int(now["version"])})
    except Exception:  # noqa: BLE001
        pass


# ---------------------------------------------------------------------------
# T5 隔离级别对比
# ---------------------------------------------------------------------------
def _iso_conn(level):
    conn = get_admin_conn(dict_cursor=False)
    conn.autocommit(False)
    with conn.cursor() as cur:
        cur.execute("SET SESSION TRANSACTION ISOLATION LEVEL " + level)
    return conn


def _scalar(conn, sql, args=None):
    with conn.cursor() as cur:
        cur.execute(sql, args or ())
        row = cur.fetchone()
        return row[0] if row else None


def _exec(conn, sql, args=None):
    """执行不返回结果集的语句（START TRANSACTION / COMMIT 等）。"""
    with conn.cursor() as cur:
        cur.execute(sql, args or ())
        return cur.rowcount


def test_isolation_levels():
    marker = RUN_TAG + "_iso"
    a = _iso_conn("REPEATABLE READ")
    b = _iso_conn("READ COMMITTED")   # 写入方用 RC 自动提交效果一致
    lines = []
    ok = True
    try:
        # ---- REPEATABLE READ ----
        _scalar(a, "SELECT @@transaction_isolation")
        _exec(a, "START TRANSACTION")
        c1 = _scalar(a, "SELECT COUNT(*) FROM operation_log WHERE actor LIKE %s", (marker + "%",))
        # B 插入并提交（对 A 相当于一个“并发事务”）
        with b.cursor() as cur:
            cur.execute("INSERT INTO operation_log(user_id, actor, action_type, detail) VALUES (NULL,%s,'ISO_TEST','repeatable read 测试')",
                        (marker + "_rr",))
        b.commit()
        c2 = _scalar(a, "SELECT COUNT(*) FROM operation_log WHERE actor LIKE %s", (marker + "%",))
        c3 = _scalar(a, "SELECT COUNT(*) FROM operation_log WHERE actor LIKE %s", (marker + "%",))  # 同一事务内第三次读
        _exec(a, "COMMIT")
        _exec(a, "START TRANSACTION")
        c4 = _scalar(a, "SELECT COUNT(*) FROM operation_log WHERE actor LIKE %s", (marker + "%",))  # 新事务/新快照
        _exec(a, "COMMIT")
        rr_ok = (c1 == 0 and c2 == 0 and c3 == 0 and c4 == 1)
        ok = ok and rr_ok
        lines.append("REPEATABLE READ：事务A 第一次读=%d，B 插入并提交后 A 再读=%d、第三次读=%d（快照不变，可重复读）；"
                     "A 提交后新事务再读=%d（才看到 B 的提交）  -> %s"
                     % (c1, c2, c3, c4, "符合预期" if rr_ok else "异常"))

        # ---- READ COMMITTED ----
        _scalar(a, "SET SESSION TRANSACTION ISOLATION LEVEL READ COMMITTED")
        _exec(a, "START TRANSACTION")
        d1 = _scalar(a, "SELECT COUNT(*) FROM operation_log WHERE actor LIKE %s", (marker + "%",))
        with b.cursor() as cur:
            cur.execute("INSERT INTO operation_log(user_id, actor, action_type, detail) VALUES (NULL,%s,'ISO_TEST','read committed 测试')",
                        (marker + "_rc",))
        b.commit()
        d2 = _scalar(a, "SELECT COUNT(*) FROM operation_log WHERE actor LIKE %s", (marker + "%",))
        _exec(a, "COMMIT")
        rc_ok = (d1 == 1 and d2 == 2)
        ok = ok and rc_ok
        lines.append("READ COMMITTED ：事务A 第一次读=%d，B 插入并提交后 A 再读=%d（同一事务内看到新提交行，出现不可重复读）  -> %s"
                     % (d1, d2, "符合预期" if rc_ok else "异常"))

        # 恢复默认隔离级别（连接销毁即可），清理测试日志
        aexecute("DELETE FROM operation_log WHERE actor LIKE %s", (marker + "%",))
        lines.append("说明：普通业务连接使用 READ COMMITTED，概览多查询统计使用 REPEATABLE READ 只读一致性事务；预约/占用在存储过程内用 SELECT ... FOR UPDATE "
                     "当前读 + 行锁和锁后状态校验串行化冲突写入，防止车位超卖；"
                     "T4 的乐观锁则用于冲突概率低的管理端编辑。")
    finally:
        for conn in (a, b):
            try:
                conn.rollback()
                conn.close()
            except Exception:  # noqa: BLE001
                pass
    record("T5", "隔离级别对比：REPEATABLE READ 可重复读 vs READ COMMITTED 不可重复读", ok, "\n".join(lines))


# ---------------------------------------------------------------------------
# T6 死锁检测
# ---------------------------------------------------------------------------
def test_deadlock():
    rows = aquery("SELECT space_id, space_no FROM parking_space ORDER BY space_id LIMIT 2")
    x, y = int(rows[0]["space_id"]), int(rows[1]["space_id"])
    c1 = get_admin_conn(dict_cursor=False)
    c2 = get_admin_conn(dict_cursor=False)
    c1.autocommit(False)
    c2.autocommit(False)
    out = {"locked": 0, "deadlock": []}
    lk = threading.Lock()

    def txn(conn, first, second, name, delay):
        try:
            with conn.cursor() as cur:
                cur.execute("SELECT space_id FROM parking_space WHERE space_id=%s FOR UPDATE", (first,))
                cur.fetchone()
            with lk:
                out["locked"] += 1
            time.sleep(delay)
            with conn.cursor() as cur:
                cur.execute("SELECT space_id FROM parking_space WHERE space_id=%s FOR UPDATE", (second,))
                cur.fetchone()
            conn.rollback()
        except pymysql.MySQLError as e:
            code = e.args[0] if e.args else None
            with lk:
                out["deadlock"].append((name, code, str(e.args[1] if len(e.args) > 1 else e)))
            try:
                conn.rollback()
            except Exception:  # noqa: BLE001
                pass

    ta = threading.Thread(target=txn, args=(c1, x, y, "事务A(先锁%s再锁%s)" % (rows[0]["space_no"], rows[1]["space_no"]), 0.3))
    tb = threading.Thread(target=txn, args=(c2, y, x, "事务B(先锁%s再锁%s)" % (rows[1]["space_no"], rows[0]["space_no"]), 0.3))
    ta.start()
    time.sleep(0.05)  # 让 A 先拿到第一把锁
    tb.start()
    ta.join(timeout=60)
    tb.join(timeout=60)
    for c in (c1, c2):
        try:
            c.close()
        except Exception:  # noqa: BLE001
            pass
    dead = [d for d in out["deadlock"] if d[1] == 1213]
    ok = len(dead) == 1
    detail = ("事务A、B 以相反顺序对车位 %s 与 %s 执行 SELECT ... FOR UPDATE：\n"
              "被 InnoDB 死锁检测回滚的事务：%s\n"
              "结论：InnoDB 检测到循环等待后自动选择代价小的事务回滚（错误码 1213），另一事务可继续提交，不会永久卡死。"
              % (rows[0]["space_no"], rows[1]["space_no"],
                 "; ".join("%s -> error %s %s" % d for d in dead) if dead else "未触发（%r）" % (out["deadlock"],)))
    record("T6", "交叉加行锁触发 InnoDB 死锁自动检测与回滚（1213）", ok, detail)


# ---------------------------------------------------------------------------
# 清理测试数据（通过 API 先取消预约/离场，再删除测试账号及其车辆与记录）
# ---------------------------------------------------------------------------
def cleanup(base, actors, reserved_space_id, reserved_actor, occupied_space_id, occupied_actor):
    print("\n清理测试数据 ...")
    try:
        # 1) 让所有测试用户取消/离场自己名下未完成的业务（会触发存储过程与触发器更新车位状态）
        for s in CREATED_SESSIONS:
            st, body = call(s, "GET", base + "/api/reservations/my")
            if body.get("ok"):
                for r in body["data"]["list"]:
                    if r.get("status") == "pending":
                        call(s, "POST", base + "/api/reservations/%d/cancel" % int(r["res_id"]))
            st, body = call(s, "GET", base + "/api/parking/my")
            if body.get("ok"):
                for rec in body["data"]["active"] or []:
                    call(s, "POST", base + "/api/parking/%d/exit" % int(rec["record_id"]))
    except Exception as e:  # noqa: BLE001
        print("  [警告] 通过接口清理预约/停车时出错：%r" % (e,))
    # 2) 数据库层面删除测试产生的记录、预约、车辆、用户、日志
    if CREATED_USER_IDS:
        ph = ",".join(["%s"] * len(CREATED_USER_IDS))
        try:
            aexecute("DELETE FROM parking_record WHERE user_id IN (%s)" % ph, tuple(CREATED_USER_IDS))
            aexecute("DELETE FROM reservation  WHERE user_id IN (%s)" % ph, tuple(CREATED_USER_IDS))
            aexecute("DELETE FROM operation_log WHERE user_id IN (%s)" % ph, tuple(CREATED_USER_IDS))
            aexecute("DELETE FROM operation_log WHERE actor LIKE %s", (RUN_TAG + "%",))
            aexecute("DELETE FROM vehicle      WHERE user_id IN (%s)" % ph, tuple(CREATED_USER_IDS))
            aexecute("DELETE FROM sys_user     WHERE user_id IN (%s)" % ph, tuple(CREATED_USER_IDS))
            print("  已清理 %d 个测试用户及其车辆/预约/记录/日志。" % len(CREATED_USER_IDS))
        except Exception as e:  # noqa: BLE001
            print("  [警告] 数据库清理失败（请手动重置：python server/init_db.py）：%r" % (e,))


# ---------------------------------------------------------------------------
# 主流程
# ---------------------------------------------------------------------------
def main():
    global ADMIN
    ap = argparse.ArgumentParser(description="停车管理系统并发控制测试")
    default_port = os.environ.get("PARKGO_WEB_PORT", "5000")
    ap.add_argument("--base", default="http://127.0.0.1:%s" % default_port, help="后端地址")
    ap.add_argument("--threads", type=int, default=8, help="并发线程数（默认 8，至少 3）")
    ap.add_argument("--keep", action="store_true", help="保留测试数据不清理")
    ap.add_argument("--skip-deadlock", action="store_true", help="跳过死锁演示（T6）")
    args = ap.parse_args()
    base = args.base.rstrip("/")
    n = max(3, args.threads)

    print("=" * 78)
    print("智慧停车管理系统 · 并发控制测试")
    print("后端地址：%s   并发线程数：%d   测试批次标记：%s" % (base, n, RUN_TAG))
    print("=" * 78)

    # 环境检查
    try:
        st, body = call(requests.Session(), "GET", base + "/api/me")
        if st != 401:
            pass  # 401 说明后端在运行
    except Exception as e:  # noqa: BLE001
        print("[错误] 无法访问后端 %s：%r\n请先在另一个终端运行 python server/app.py" % (base, e))
        sys.exit(1)
    try:
        ADMIN = get_admin_conn()
        ADMIN.autocommit(True)
        aquery("SELECT 1")
    except Exception as e:  # noqa: BLE001
        print("[错误] 无法以管理员账号连接数据库：%r\n请检查 config.json 的 admin_mysql 或环境变量 PARKGO_ADMIN_*。" % (e,))
        sys.exit(1)

    free0 = aquery("SELECT COUNT(*) AS c FROM parking_space WHERE status='free'")[0]["c"]
    print("当前空闲车位：%d 个，开始创建 %d 个临时测试车主 ..." % (free0, n))
    used_plates = set()
    actors = [Actor(base, i + 1, used_plates) for i in range(n)]

    reserved_sid = reserved_actor = occupied_sid = occupied_actor = None
    try:
        print("\n[T1] 并发预约同一车位")
        reserved_sid, reserved_actor = test_concurrent_reserve(base, actors)

        print("\n[T2] 并发占用同一车位")
        occupied_sid, occupied_actor = test_concurrent_occupy(base, actors)

        print("\n[T3] 同一车辆并发预约多个车位")
        # 使用一个独立的新车主（T1/T2 的赢家此时可能已有待使用预约或正在停车）
        actor_t3 = Actor(base, n + 1, used_plates)
        test_same_vehicle_multi_space(base, actor_t3)

        print("\n[T4] 乐观锁 version 并发修改")
        test_optimistic_lock(base)

        print("\n[T5] 隔离级别对比（REPEATABLE READ / READ COMMITTED）")
        test_isolation_levels()

        if not args.skip_deadlock:
            print("\n[T6] 死锁检测演示")
            test_deadlock()
    except Exception:  # noqa: BLE001
        traceback.print_exc()
        record("ERR", "测试执行过程中出现异常", False, traceback.format_exc())
    finally:
        if not args.keep:
            try:
                cleanup(base, actors, reserved_sid, reserved_actor, occupied_sid, occupied_actor)
            except Exception as e:  # noqa: BLE001
                print("  [警告] 清理异常：%r" % (e,))
        if ADMIN:
            try:
                ADMIN.close()
            except Exception:  # noqa: BLE001
                pass

    print("\n" + "=" * 78)
    passed = sum(1 for r in RESULTS if r[2])
    print("测试汇总：%d / %d 通过" % (passed, len(RESULTS)))
    for code, title, ok, _ in RESULTS:
        print("  %s  %-3s %s" % ("✔" if ok else "✘", code, title))
    print("=" * 78)
    sys.exit(0 if passed == len(RESULTS) else 1)


if __name__ == "__main__":
    main()
