# -*- coding: utf-8 -*-
"""
智慧停车管理系统（ParkGo）· Flask 后端入口

启动：python server/app.py        浏览器访问 http://127.0.0.1:5000

接口约定：统一返回 {"ok": true, "data": ...} 或 {"ok": false, "message": "..."}
业务写操作全部调用 database/02 中的存储过程，应用账号 park_app 只有最小权限。
"""
import datetime
import glob
import hashlib
import hmac
import os
import json
import re
import secrets
import shutil
import subprocess
import sys
import urllib.error
import urllib.request

import pymysql
from flask import Flask, g, jsonify, redirect, request, send_from_directory, session
from flask.sessions import SecureCookieSession, SecureCookieSessionInterface

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from db import (BACKUP_DIR, CONFIG, DB, WEB_DIR, get_admin_conn,  # noqa: E402
                mysql_error_message, to_jsonable)
from tab_sessions import TabSessionStore  # noqa: E402

app = Flask(__name__, static_folder=WEB_DIR, static_url_path="")
app.config["JSON_AS_ASCII"] = False
app.secret_key = CONFIG["web"].get("secret_key") or "parkgo-demo-secret"
app.permanent_session_lifetime = datetime.timedelta(hours=8)
app.json.ensure_ascii = False
TAB_SESSIONS = TabSessionStore(os.path.join(os.path.dirname(__file__), '.runtime', 'tab_sessions.sqlite3'))


def request_portal():
    """Session scope is determined by the URL, never by a client-supplied role."""
    segment = request.path.split("/", 2)[1]
    return segment if segment in ("admin", "owner") else None


class TabSession(SecureCookieSession):
    def __init__(self, data=None, token=None, expires_at=None):
        super().__init__(data)
        self.token = token
        self.expires_at = expires_at


class PortalSessionInterface(SecureCookieSessionInterface):
    def open_session(self, app, req):
        portal = request_portal()
        if not portal:
            return super().open_session(app, req)
        # Portal requests deliberately ignore all cookies, including old portal cookies.
        auth = req.headers.get('Authorization', '')
        token = auth[7:] if auth.startswith('Bearer ') else None
        stored = TAB_SESSIONS.lookup(token, portal) if token else None
        if stored:
            return TabSession({'uid': stored['user_id']}, token, stored['expires_at'])
        return TabSession()

    def save_session(self, app, sess, response):
        if isinstance(sess, TabSession):
            if not sess.get('uid'):
                TAB_SESSIONS.revoke(sess.token)
            return
        return super().save_session(app, sess, response)


app.session_interface = PortalSessionInterface()
app.config["SESSION_COOKIE_SAMESITE"] = "Lax"


def is_api_request():
    path = request.path
    portal = request_portal()
    if portal:
        path = path[len(portal) + 1:]
    return path.startswith("/api/")


@app.after_request
def prevent_stale_ui_and_private_cache(response):
    if request.path in ("/", "/admin/", "/owner/", "/js/app.js", "/css/style.css"):
        response.headers["Cache-Control"] = "no-cache"
    elif is_api_request():
        response.headers["Cache-Control"] = "no-store"
    return response


# =====================================================================
# 通用工具
# =====================================================================
def ok(data=None, message="操作成功"):
    return jsonify({"ok": True, "message": message, "data": to_jsonable(data)})


def fail(message, status=400, **extra):
    body = {"ok": False, "message": message}
    body.update(extra)
    return jsonify(body), status


def now_str():
    return datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def parse_floor(value):
    if isinstance(value, bool) or not re.fullmatch(r"-?\d+", str(value)):
        raise ValueError("楼层必须为整数")
    floor = int(value)
    if not -20 <= floor <= 100:
        raise ValueError("楼层必须在 -20 到 100 之间（0 表示地面）")
    return floor


# ---------------------------- 鉴湖校区示意地图配置 ----------------------------
# 底图 web/assets/jianhu-campus.svg（viewBox 0 0 1200 900），经纬度采用 GCJ-02 近似值，
# 与底图四至线性对应：x = (lng-WEST)/(EAST-WEST)*W，y = (NORTH-lat)/(NORTH-SOUTH)*H。
CAMPUS_MAP = {
    "file": "/assets/jianhu-campus.svg",
    "width": 1200,
    "height": 900,
    "west": 114.3398,
    "east": 114.3479,
    "north": 30.5165,
    "south": 30.5112,
    "name": "武汉理工大学·鉴湖校区",
    "sub": "南湖校区北院 · 停车场分布示意底图",
    "disclaimer": "示意底图，非精确测绘；坐标为校区近似位置",
}


def parse_coord(value, label, low, high):
    """校验经纬度输入：空值返回 None（表示清除坐标），其余必须是范围内的数值。"""
    if value is None:
        return None
    if isinstance(value, bool):
        raise ValueError(f"{label}必须为数字")
    text = str(value).strip()
    if text == "":
        return None
    try:
        num = float(text)
    except ValueError:
        raise ValueError(f"{label}必须为数字")
    if num != num or num in (float("inf"), float("-inf")):
        raise ValueError(f"{label}必须为有限数字")
    if not low <= num <= high:
        raise ValueError(f"{label}必须在 {low} 到 {high} 之间")
    return round(num, 7)


def map_pixel(lng, lat, cfg=None):
    """经纬度 -> 底图像素坐标（保留 1 位小数）；坐标为空返回 (None, None)。"""
    cfg = cfg or CAMPUS_MAP
    if lng is None or lat is None:
        return None, None
    x = (float(lng) - cfg["west"]) / (cfg["east"] - cfg["west"]) * cfg["width"]
    y = (cfg["north"] - float(lat)) / (cfg["north"] - cfg["south"]) * cfg["height"]
    return round(x, 1), round(y, 1)


# ---------------------------- 敏感信息脱敏 ----------------------------
def mask_phone(value):
    """11 位大陆手机号 -> 138****0001（非标准值原样返回，避免破坏编辑表单）。"""
    s = str(value or "").strip()
    if re.fullmatch(r"1[3-9]\d{9}", s):
        return s[:3] + "****" + s[-4:]
    return s


def mask_plate(value):
    """车牌 -> 鄂A****5（保留前 2 位与最后 1 位，与数据库脱敏视图一致）。"""
    s = str(value or "").strip()
    if len(s) >= 4:
        return s[:2] + "****" + s[-1:]
    return s


def mask_fields(rows, fields=("phone", "plate_no", "park_plate_no")):
    """对列表/单条字典中的敏感字段做掩码，返回新对象，不修改原始行。"""
    def one(row):
        out = dict(row)
        for key in fields:
            if key in out:
                out[key] = mask_phone(out[key]) if key == "phone" else mask_plate(out[key])
        return out
    if isinstance(rows, list):
        return [one(r) for r in rows]
    return one(rows) if rows else rows


def current_user():
    """每次请求从数据库读取用户最新状态（被禁用立即失效；角色变更即时生效）。"""
    uid = session.get("uid")
    if not uid:
        return None
    with DB() as db:
        row = db.query_one(
            "SELECT user_id, username, real_name, phone, role, credit_score, status, created_at "
            "FROM sys_user WHERE user_id = %s", (uid,))
    if not row or int(row["status"]) != 1:
        session.clear()
        return None
    if request_portal() and row["role"] != request_portal():
        session.clear()
        return None
    return row


def login_required(fn):
    from functools import wraps

    @wraps(fn)
    def wrapper(*args, **kwargs):
        user = current_user()
        if not user:
            return fail("请先登录（或账号已被禁用）", 401)
        g.user = user
        return fn(*args, **kwargs)

    return wrapper


def admin_required(fn):
    from functools import wraps

    @wraps(fn)
    def wrapper(*args, **kwargs):
        user = current_user()
        if not user:
            return fail("请先登录", 401)
        if user["role"] != "admin":
            return fail("无权限：该操作仅管理员可用", 403)
        g.user = user
        return fn(*args, **kwargs)

    return wrapper


def proc_result(outs, msg_key="msg", code_key="code"):
    """把存储过程的 (code, msg) 统一转换为 HTTP 响应。code: 0 成功 / 1 业务失败 / -3 死锁 / -1 其他。"""
    code = int(outs.get(code_key) if outs.get(code_key) is not None else -1)
    msg = outs.get(msg_key) or ""
    if code == 0:
        return None, msg
    if code == -3:
        return fail(msg, 503), msg
    return fail(msg, 400), msg


# ---------------------------- 全局异常处理 ----------------------------
@app.errorhandler(pymysql.MySQLError)
def handle_mysql_error(e):
    code = e.args[0] if e.args else None
    msg = mysql_error_message(e)
    if code in (1142, 1044, 1143, 1227, 1370):
        return fail(f"数据库权限不足，操作已被最小权限账号拦截（{msg}）", 403)
    if code == 1062:
        return fail(f"数据重复，唯一约束冲突（{msg}）", 400)
    if code in (1451, 1452):
        return fail(f"存在关联数据，外键约束阻止了本次操作（{msg}）", 400)
    if code == 1644:  # 触发器 / 存储过程 SIGNAL
        return fail(msg, 400)
    if code in (2003, 2005, 1045, 1049):
        return fail(f"无法连接数据库，请检查 MySQL 服务与 config.json 配置（{msg}）", 503)
    return fail(f"数据库错误：{msg}", 500)


@app.errorhandler(404)
def handle_404(e):
    if is_api_request():
        return fail("接口不存在", 404)
    return send_from_directory(WEB_DIR, "index.html")


@app.errorhandler(Exception)
def handle_exception(e):
    from werkzeug.exceptions import HTTPException
    if isinstance(e, HTTPException):
        if is_api_request():
            return fail(e.description or str(e), e.code)
        return e
    app.logger.exception("未处理异常")
    return fail(f"服务器内部错误：{e}", 500)


# =====================================================================
# 静态页面
# =====================================================================
@app.route("/")
def index_page():
    return send_from_directory(WEB_DIR, "entry.html")


@app.route("/index.html")
def legacy_page_redirect():
    return redirect("/")


@app.route("/admin/")
@app.route("/owner/")
def portal_page():
    return send_from_directory(WEB_DIR, "index.html")


# =====================================================================
# 认证：注册 / 登录 / 登出 / 当前用户
# =====================================================================
@app.route("/api/register", methods=["POST"])
def api_register():
    if request_portal() == "admin":
        return fail("管理员入口不提供注册，请从车主入口注册", 403)
    data = request.get_json(silent=True) or {}
    username = (data.get("username") or "").strip()
    password = data.get("password") or ""
    real_name = (data.get("real_name") or "").strip()
    phone = (data.get("phone") or "").strip()
    with DB() as db:
        outs, _ = db.call("sp_register_user", (username, password, real_name, phone),
                          ["user_id", "code", "msg"])
    resp, msg = proc_result(outs)
    if resp:
        return resp
    return ok({"user_id": outs["user_id"]}, "注册成功，请登录")


@app.route("/api/login", methods=["POST"])
def api_login():
    data = request.get_json(silent=True) or {}
    username = (data.get("username") or "").strip()
    password = data.get("password") or ""
    if not username or not password:
        return fail("请输入用户名和密码")
    with DB() as db:
        row = db.query_one(
            "SELECT user_id, username, password_hash, salt, real_name, phone, role, credit_score, status "
            "FROM sys_user WHERE username = %s", (username,))
    if not row:
        return fail("用户名或密码错误", 401)
    calc = hashlib.sha256((row["salt"] + password).encode("utf-8")).hexdigest()
    if not hmac.compare_digest(calc, row["password_hash"]):
        return fail("用户名或密码错误", 401)
    if int(row["status"]) != 1:
        return fail("该账号已被禁用，请联系管理员", 403)

    portal = request_portal()
    if portal and row["role"] != portal:
        target = "管理员" if row["role"] == "admin" else "车主"
        return fail("账号角色与当前入口不符，请使用" + target + "入口登录", 403)

    session.clear()
    session.permanent = True
    session["uid"] = int(row["user_id"])
    user = {k: row[k] for k in ("user_id", "username", "real_name", "phone", "role", "credit_score")}
    user["phone"] = mask_phone(user["phone"])
    result = {"user": user}
    if portal:
        TAB_SESSIONS.revoke(session.token)
        token, expires_at = TAB_SESSIONS.issue(int(row['user_id']), portal)
        session.token = token
        session.expires_at = expires_at
        result['session_token'] = token
    return ok(result, "登录成功")


@app.route('/api/session/fork', methods=['POST'])
@login_required
def api_fork_tab_session():
    """A new document (including a duplicated tab) gets its own revocable session."""
    if not request_portal() or not isinstance(session._get_current_object(), TabSession):
        return fail('此接口仅用于标签页独立登录', 400)
    token, _ = TAB_SESSIONS.issue(g.user['user_id'], request_portal(), session.expires_at)
    return ok({'user': mask_fields(g.user, ('phone',)), 'session_token': token})


@app.route("/api/logout", methods=["POST"])
def api_logout():
    session.clear()
    return ok(None, "已退出登录")


@app.route("/api/me", methods=["GET"])
@login_required
def api_me():
    return ok({"user": mask_fields(g.user, ("phone",)), "server_time": now_str()})


@app.route("/api/me/private", methods=["GET"])
@login_required
def api_me_private():
    """仅本人可见的明文手机号（用于个人资料编辑表单），管理员查看他人明文走 /api/admin/users/<uid>/private。"""
    with DB() as db:
        row = db.query_one("SELECT phone FROM sys_user WHERE user_id = %s", (g.user["user_id"],))
    return ok({"phone": (row or {}).get("phone", "")})


@app.route("/api/me/profile", methods=["PUT"])
@login_required
def api_update_profile():
    """车主/管理员自助修改真实姓名、手机号，可选修改登录密码（需验证原密码）。"""
    data = request.get_json(silent=True) or {}
    real_name = (data.get("real_name") or "").strip()
    phone = (data.get("phone") or "").strip()
    old_pwd = data.get("old_password") or ""
    new_pwd = data.get("new_password") or ""
    if not real_name or len(real_name) > 30:
        return fail("请填写真实姓名（不超过 30 字）")
    phone = re.sub(r"[^0-9]", "", phone)
    if not re.fullmatch(r"1[3-9][0-9]{9}", phone):
        return fail("手机号格式不正确（应为 11 位大陆手机号）")
    if new_pwd or old_pwd:
        if len(new_pwd) < 6:
            return fail("新密码不少于 6 位")
        if not old_pwd:
            return fail("请填写原密码")
        with DB() as db:
            row = db.query_one("SELECT password_hash, salt FROM sys_user WHERE user_id=%s",
                               (g.user["user_id"],))
        if not row or not hmac.compare_digest(
                hashlib.sha256((row["salt"] + old_pwd).encode("utf-8")).hexdigest(),
                row["password_hash"]):
            return fail("原密码不正确", 401)
        salt = secrets.token_hex(4)
        new_hash = hashlib.sha256((salt + new_pwd).encode("utf-8")).hexdigest()
        with DB() as db:
            db.execute("UPDATE sys_user SET real_name=%s, phone=%s, salt=%s, password_hash=%s WHERE user_id=%s",
                       (real_name, phone, salt, new_hash, g.user["user_id"]))
        msg = "个人资料与密码已更新"
    else:
        with DB() as db:
            db.execute("UPDATE sys_user SET real_name=%s, phone=%s WHERE user_id=%s",
                       (real_name, phone, g.user["user_id"]))
        msg = "个人资料已更新"
    with DB() as db:
        user = db.query_one(
            "SELECT user_id, username, real_name, phone, role, credit_score, status, created_at "
            "FROM sys_user WHERE user_id = %s", (g.user["user_id"],))
    return ok({"user": mask_fields(user, ("phone",))}, msg)


# =====================================================================
# 车位查询（所有登录用户可见）
# =====================================================================
@app.route("/api/zones", methods=["GET"])
@login_required
def api_zones():
    with DB() as db:
        rows = db.query("SELECT z.zone_id,z.zone_code,z.zone_name,z.location_desc,z.floor_level, (SELECT COALESCE(MAX(CAST(SUBSTRING(s.space_no,CHAR_LENGTH(z.zone_code)+1) AS UNSIGNED)),0)+1 FROM parking_space s WHERE s.zone_id=z.zone_id) AS next_sequence FROM parking_zone z ORDER BY z.zone_id")
    return ok({"list": rows})


@app.route("/api/summary", methods=["GET"])
@login_required
def api_summary():
    with DB() as db:
        zones = db.query("SELECT * FROM v_space_summary ORDER BY zone_id")
        active_orders = db.query_one("SELECT COUNT(*) AS cnt FROM parking_record WHERE status='parking'")["cnt"]
        pending_res = db.query_one("SELECT COUNT(*) AS cnt FROM reservation WHERE status='pending'")["cnt"]
    total = {"total_cnt": 0, "free_cnt": 0, "reserved_cnt": 0, "occupied_cnt": 0, "maintenance_cnt": 0}
    for z in zones:
        for k in total:
            total[k] += int(z[k] or 0)
    total["free_rate"] = round(total["free_cnt"] / total["total_cnt"] * 100, 1) if total["total_cnt"] else 0.0
    return ok({"total": total, "zones": zones, "active_orders": active_orders,
               "pending_reservations": pending_res, "server_time": now_str()})


@app.route("/api/map/zones", methods=["GET"])
@login_required
def api_map_zones():
    """校区地图数据：底图配置 + 各区域实时车位统计 + 由经纬度换算的图上像素坐标。

    新增停车场只要在管理员端填写 lng/lat（或用点选落点），即自动出现在地图上；
    未填写坐标的区域 lng/lat/x/y 为 null，由前端提示「未定位」。
    """
    with DB() as db:
        rows = db.query(
            "SELECT z.zone_id, z.zone_code, z.zone_name, z.location_desc, z.floor_level, z.lng, z.lat, "
            "COALESCE(v.total_cnt,0) AS total_cnt, COALESCE(v.free_cnt,0) AS free_cnt, "
            "COALESCE(v.reserved_cnt,0) AS reserved_cnt, COALESCE(v.occupied_cnt,0) AS occupied_cnt, "
            "COALESCE(v.maintenance_cnt,0) AS maintenance_cnt, COALESCE(v.free_rate,0) AS free_rate, "
            "(SELECT MIN(s.hourly_rate) FROM parking_space s WHERE s.zone_id = z.zone_id) AS min_rate, "
            "(SELECT MAX(s.hourly_rate) FROM parking_space s WHERE s.zone_id = z.zone_id) AS max_rate "
            "FROM parking_zone z LEFT JOIN v_space_summary v ON v.zone_id = z.zone_id ORDER BY z.zone_id")
    cfg = CAMPUS_MAP
    zones = []
    for r in rows:
        z = dict(r)
        lng = float(z["lng"]) if z.get("lng") is not None else None
        lat = float(z["lat"]) if z.get("lat") is not None else None
        x, y = map_pixel(lng, lat, cfg)
        z["lng"], z["lat"], z["x"], z["y"] = lng, lat, x, y
        z["in_range"] = bool(x is not None and 0 <= x <= cfg["width"] and 0 <= y <= cfg["height"])
        zones.append(z)
    return ok({"map": cfg, "zones": zones, "server_time": now_str()})


@app.route("/api/spaces", methods=["GET"])
@login_required
def api_spaces():
    zone_id = request.args.get("zone_id", type=int)
    try:
        floor = parse_floor(request.args["floor_level"]) if "floor_level" in request.args else None
    except ValueError as exc:
        return fail(str(exc))
    space_type = request.args.get("type") or ""
    status = request.args.get("status") or ""
    keyword = (request.args.get("keyword") or "").strip()
    only_free = request.args.get("only_free") == "1"
    reveal = g.user["role"] == "admin" and request.args.get("reveal") == "1"

    sql = ("SELECT v.*, ru.username AS res_username, pu.username AS park_username "
           "FROM v_space_status v "
           "LEFT JOIN sys_user ru ON ru.user_id = v.res_user_id "
           "LEFT JOIN sys_user pu ON pu.user_id = v.park_user_id WHERE 1=1")
    args = []
    if zone_id:
        sql += " AND v.zone_id = %s"
        args.append(zone_id)
    if floor is not None:
        sql += " AND v.floor_level = %s"
        args.append(floor)
    if space_type:
        sql += " AND v.space_type = %s"
        args.append(space_type)
    if status:
        sql += " AND v.status = %s"
        args.append(status)
    if only_free:
        sql += " AND v.status = 'free'"
    if keyword:
        sql += " AND v.space_no LIKE %s"
        args.append(f"%{keyword}%")
    sql += " ORDER BY v.zone_id, v.space_no"
    with DB() as db:
        rows = db.query(sql, args)
    if not reveal:
        rows = mask_fields(rows, ("park_plate_no",))
    return ok({"list": rows, "server_time": now_str()})


@app.route("/api/reservations/<int:rid>/plate", methods=["GET"])
@login_required
def api_my_reservation_plate(rid):
    with DB() as db:
        row = db.query_one("SELECT res_id, user_id, plate_no FROM reservation WHERE res_id = %s", (rid,))
    if not row:
        return fail("预约记录不存在", 404)
    if int(row["user_id"]) != int(g.user["user_id"]) and g.user["role"] != "admin":
        return fail("只能查看本人的车牌信息", 403)
    return ok({"res_id": row["res_id"], "plate_no": row["plate_no"]})


@app.route("/api/parking/<int:record_id>/plate", methods=["GET"])
@login_required
def api_my_parking_plate(record_id):
    with DB() as db:
        row = db.query_one("SELECT record_id, user_id, plate_no FROM parking_record WHERE record_id = %s", (record_id,))
    if not row:
        return fail("停车记录不存在", 404)
    if int(row["user_id"]) != int(g.user["user_id"]) and g.user["role"] != "admin":
        return fail("只能查看本人的车牌信息", 403)
    return ok({"record_id": row["record_id"], "plate_no": row["plate_no"]})


@app.route("/api/spaces/free", methods=["GET"])
@login_required
def api_free_spaces():
    """调用存储过程 sp_get_free_spaces 查询空闲车位（演示 EXECUTE 权限）。"""
    zone_id = request.args.get("zone_id", type=int)
    space_type = request.args.get("type") or ""
    with DB() as db:
        _, rows = db.call("sp_get_free_spaces", (zone_id, space_type), [], fetch_result=True)
    return ok({"list": rows or [], "server_time": now_str()})


# =====================================================================
# 车辆管理（普通 CRUD：直接读写 vehicle 表，车牌校验由触发器完成）
# =====================================================================
@app.route("/api/vehicles", methods=["GET"])
@login_required
def api_vehicles():
    reveal = request.args.get("reveal") == "1"
    with DB() as db:
        if g.user["role"] == "admin" and request.args.get("all") == "1":
            rows = db.query(
                "SELECT v.*, u.username, u.real_name FROM vehicle v JOIN sys_user u ON u.user_id=v.user_id "
                "ORDER BY v.vehicle_id DESC")
            if not reveal:
                rows = mask_fields(rows, ("plate_no",))
        else:
            rows = db.query(
                "SELECT vehicle_id, user_id, plate_no, vehicle_type, brand, color, created_at "
                "FROM vehicle WHERE user_id = %s ORDER BY vehicle_id", (g.user["user_id"],))
            if not reveal:
                rows = mask_fields(rows, ("plate_no",))
    return ok({"list": rows})


@app.route("/api/vehicles/<int:vid>/private", methods=["GET"])
@login_required
def api_vehicle_private(vid):
    """返还单条本人车辆的明文车牌（供编辑表单回填），管理员可查看任意车辆。"""
    with DB() as db:
        row = db.query_one("SELECT vehicle_id, user_id, plate_no FROM vehicle WHERE vehicle_id = %s", (vid,))
    if not row:
        return fail("车辆不存在", 404)
    if int(row["user_id"]) != int(g.user["user_id"]) and g.user["role"] != "admin":
        return fail("只能查看本人名下车辆", 403)
    return ok({"vehicle_id": row["vehicle_id"], "plate_no": row["plate_no"]})


@app.route("/api/vehicles", methods=["POST"])
@login_required
def api_add_vehicle():
    data = request.get_json(silent=True) or {}
    plate_no = (data.get("plate_no") or "").strip()
    vehicle_type = data.get("vehicle_type") or "normal"
    brand = (data.get("brand") or "").strip()[:30]
    color = (data.get("color") or "").strip()[:20]
    if not plate_no:
        return fail("请输入车牌号")
    if vehicle_type not in ("normal", "new_energy"):
        return fail("车辆类型不合法")
    with DB() as db:
        cnt = db.query_one("SELECT COUNT(*) AS c FROM vehicle WHERE user_id = %s", (g.user["user_id"],))["c"]
        if cnt >= 5:
            return fail("每个账号最多绑定 5 辆车")
        _, vid = db.execute(
            "INSERT INTO vehicle (user_id, plate_no, vehicle_type, brand, color) VALUES (%s, %s, %s, %s, %s)",
            (g.user["user_id"], plate_no, vehicle_type, brand, color))
    return ok({"vehicle_id": vid}, "车辆绑定成功")


@app.route("/api/vehicles/<int:vid>", methods=["PUT"])
@login_required
def api_update_vehicle(vid):
    data = request.get_json(silent=True) or {}
    plate_no = (data.get("plate_no") or "").strip()
    vehicle_type = data.get("vehicle_type") or "normal"
    brand = (data.get("brand") or "").strip()[:30]
    color = (data.get("color") or "").strip()[:20]
    if vehicle_type not in ("normal", "new_energy"):
        return fail("车辆类型不合法")
    with DB() as db:
        row = db.query_one("SELECT user_id FROM vehicle WHERE vehicle_id = %s", (vid,))
        if not row:
            return fail("车辆不存在", 404)
        if int(row["user_id"]) != int(g.user["user_id"]) and g.user["role"] != "admin":
            return fail("只能修改本人名下的车辆", 403)
        db.execute("UPDATE vehicle SET plate_no=%s, vehicle_type=%s, brand=%s, color=%s WHERE vehicle_id=%s",
                   (plate_no, vehicle_type, brand, color, vid))
    return ok(None, "车辆信息已更新")


@app.route("/api/vehicles/<int:vid>", methods=["DELETE"])
@login_required
def api_delete_vehicle(vid):
    """应用账号没有 DELETE 权限，删除车辆通过存储过程 sp_delete_vehicle 完成。"""
    with DB() as db:
        outs, _ = db.call("sp_delete_vehicle", (vid, g.user["user_id"]), ["code", "msg"])
    resp, msg = proc_result(outs)
    if resp:
        return resp
    return ok(None, msg)


# =====================================================================
# 智能推荐：车主无需翻找车位，直接按条件推荐并一键预约
#   评分满分 100 = 车型/设施匹配 40 + 历史偏好 20 + 余位充足度 25 + 价格 15
#   仅对真实空闲车位计算；不使用/不推荐无障碍与 VIP 车位（除非普通车位全部占满）
# =====================================================================
REC_WEIGHTS = {"fit": 40, "history": 20, "availability": 25, "price": 15}
REC_HISTORY_DAYS = 180
REC_HOLD_MINUTES = 60


class RecInputError(Exception):
    """推荐接口的输入错误（带 HTTP 状态码）。"""

    def __init__(self, message, status=400):
        super().__init__(message)
        self.status = status


def _rec_space_types(vehicle_type, fallback=False):
    """当前车型可停的车位类型（按优先级）；燃油车不可停新能源专用位（数据库触发器同规则）。"""
    if fallback == "vip":
        return ("vip",)
    if fallback == "accessible":
        return ("accessible",)
    if vehicle_type == "new_energy":
        return ("new_energy", "normal")
    return ("normal",)


def _space_no_key(space_no):
    return [int(part) if part.isdigit() else part.lower() for part in re.split(r"(\d+)", str(space_no or ""))]


def _rec_fit(space_type, vehicle_type, zone_has_ne, fallback_used):
    """车型与设施匹配度（0~40）。"""
    if fallback_used == "vip":
        return 6.0
    if fallback_used == "accessible":
        return 3.0
    if vehicle_type == "new_energy":
        if space_type == "new_energy":
            return 40.0
        return 30.0 if zone_has_ne else 15.0
    return 40.0  # 燃油车/未绑定车辆停在普通车位


def _rec_reasons(zone, space, vehicle, total, breakdown, history_cnt, history_total,
                 min_rate, zone_has_ne, fallback_used):
    vtype = vehicle["vehicle_type"] if vehicle else None
    plate = mask_plate(vehicle["plate_no"]) if vehicle else ""
    rate = float(space["hourly_rate"])
    free_cnt, total_cnt, free_rate = zone["free_cnt"], zone["total_cnt"], float(zone["free_rate"])
    zname, zcode = zone["zone_name"], zone["zone_code"]
    reasons = []

    # 1) 车型与设施匹配
    if fallback_used == "vip":
        fit_title, fit_detail = "仅剩 VIP 车位", f"{zcode} 普通车位已满，推荐 VIP 车位（¥{rate:.2f}/小时）"
    elif fallback_used == "accessible":
        fit_title, fit_detail = "仅剩无障碍车位", f"{zcode} 普通车位已满，仅剩无障碍车位（¥{rate:.2f}/小时，请礼让有需要人士）"
    elif vehicle is None:
        fit_title, fit_detail = "普通车位", "尚未绑定车辆，暂按普通家用车推荐；绑定车辆后可按燃油/新能源精准匹配"
    elif vtype == "new_energy":
        if space["space_type"] == "new_energy":
            fit_title, fit_detail = "新能源车匹配充电位", f"新能源车 {plate} 可停充电车位，{zname}配充电设施"
        elif zone_has_ne:
            fit_title, fit_detail = "新能源车可停普通位", f"新能源车 {plate} 可停普通车位（{zcode} 充电位当前无空闲）"
        else:
            fit_title, fit_detail = "新能源车可停", f"新能源车 {plate} 可停该区普通车位（该区无充电桩）"
    else:
        fit_title, fit_detail = "燃油车匹配", f"燃油车 {plate} 可停普通车位"
    reasons.append({"key": "fit", "title": fit_title, "detail": fit_detail})

    # 2) 历史偏好
    if history_cnt > 0 and history_total > 0:
        reasons.append({"key": "history", "title": "历史偏好",
                        "detail": f"近 {REC_HISTORY_DAYS} 天 {history_total} 次预约/停车中有 {history_cnt} 次在 {zcode} 区"})

    # 3) 余位充足度
    av_title = "余位充足" if free_cnt >= 3 and free_rate >= 70 else "余位可用"
    rate_text = f"{free_rate:.1f}".rstrip("0").rstrip(".")
    reasons.append({"key": "availability", "title": av_title,
                    "detail": f"当前空闲 {free_cnt}/{total_cnt} 个，空闲率 {rate_text}%"})

    # 4) 价格
    is_min = abs(rate - min_rate) < 1e-9
    reasons.append({"key": "price", "title": "价格实惠" if is_min else "价格适中",
                    "detail": f"¥{rate:.2f}/小时" + ("，为候选车场最低价" if is_min else f"，候选最低 ¥{min_rate:.2f}/小时")})
    return reasons


def _rec_match_level(score):
    if score >= 85:
        return "强烈推荐"
    if score >= 70:
        return "推荐"
    return "备选"


def _rec_rank_zones(zones, spaces_by_zone, zone_has_ne, history_counts, history_total,
                    vehicle_type, fallback_used=None):
    """对某一种车型（或未绑定状态）给各区域打分并选出一个具体空闲车位，返回按得分降序的候选列表。"""
    pass_order = [fallback_used] if fallback_used else [None]
    if fallback_used is None:
        pass_order = [None, "vip", "accessible"]
    for mode in pass_order:
        allowed = _rec_space_types(vehicle_type, mode or False)
        raw = []
        for zone in zones:
            if zone["free_cnt"] <= 0 or zone["total_cnt"] <= 0:
                continue
            zid = int(zone["zone_id"])
            spaces = spaces_by_zone.get(zid, [])
            picked = None
            for stype in allowed:
                same = [s for s in spaces if s["space_type"] == stype]
                if same:
                    picked = min(same, key=lambda s: _space_no_key(s["space_no"]))
                    break
            if not picked:
                continue
            rate = float(picked["hourly_rate"])
            raw.append((zone, picked, rate, mode))
        if not raw:
            continue
        min_rate = min(r[2] for r in raw)
        ranked = []
        for zone, picked, rate, used_mode in raw:
            zid = int(zone["zone_id"])
            free_cnt, total_cnt, free_rate = int(zone["free_cnt"]), int(zone["total_cnt"]), float(zone["free_rate"])
            hcnt = int(history_counts.get(zid, 0))
            fit = _rec_fit(picked["space_type"], vehicle_type, zone_has_ne.get(zid, False), used_mode)
            hist = round(REC_WEIGHTS["history"] * hcnt / history_total, 1) if history_total else 0.0
            avail_pct = 0.6 * min(max(free_rate, 0.0), 100.0) + 0.4 * min(free_cnt / 5.0, 1.0) * 100.0
            avail = round(REC_WEIGHTS["availability"] * avail_pct / 100.0, 1)
            price = round(REC_WEIGHTS["price"] * min_rate / rate, 1) if rate > 0 else 0.0
            score = round(fit + hist + avail + price, 1)
            ranked.append({
                "_zone": zone, "_space": picked, "_rate": rate, "_min_rate": min_rate,
                "_mode": used_mode, "_hcnt": hcnt,
                "score": score,
                "breakdown": {"fit": fit, "history": hist, "availability": avail, "price": price},
            })
        ranked.sort(key=lambda r: (-r["score"], -r["breakdown"]["fit"], int(r["_zone"]["zone_id"])))
        return ranked
    return []


def build_recommendations(db, user, vehicle_id=None, now=None):
    """读取实时数据并生成智能推荐结果（只读，不修改数据库）。"""
    uid = int(user["user_id"])
    vehicles = db.query(
        "SELECT vehicle_id, user_id, plate_no, vehicle_type, brand FROM vehicle WHERE user_id = %s ORDER BY vehicle_id",
        (uid,))
    if vehicle_id is not None:
        vehicles = [v for v in vehicles if int(v["vehicle_id"]) == int(vehicle_id)]
        if not vehicles:
            raise RecInputError("只能按本人名下车辆进行推荐", 403)

    zones = db.query(
        "SELECT z.zone_id, z.zone_code, z.zone_name, z.location_desc, z.floor_level, "
        "       COALESCE(v.total_cnt,0) AS total_cnt, COALESCE(v.free_cnt,0) AS free_cnt, "
        "       COALESCE(v.free_rate,0) AS free_rate "
        "FROM parking_zone z LEFT JOIN v_space_summary v ON v.zone_id = z.zone_id ORDER BY z.zone_id")
    all_spaces = db.query(
        "SELECT s.space_id, s.space_no, s.space_type, s.hourly_rate, s.zone_id, s.status "
        "FROM parking_space s JOIN parking_zone z ON z.zone_id = s.zone_id "
        "ORDER BY s.zone_id, s.space_no")
    history_rows = db.query(
        "SELECT zone_id, COUNT(*) AS cnt FROM ("
        "  SELECT s.zone_id AS zone_id FROM reservation r JOIN parking_space s ON s.space_id = r.space_id "
        "   WHERE r.user_id = %s AND r.status <> 'pending' AND r.created_at >= DATE_SUB(NOW(), INTERVAL %s DAY) "
        "  UNION ALL "
        "  SELECT s.zone_id AS zone_id FROM parking_record p JOIN parking_space s ON s.space_id = p.space_id "
        "   WHERE p.user_id = %s AND p.entry_time >= DATE_SUB(NOW(), INTERVAL %s DAY)"
        ") t GROUP BY zone_id", (uid, REC_HISTORY_DAYS, uid, REC_HISTORY_DAYS))
    pending_rows = db.query(
        "SELECT r.res_id, r.space_id, r.vehicle_id, r.plate_no, r.start_time, r.expire_time, "
        "       s.space_no, s.space_type, s.floor_level, z.zone_id, z.zone_code, z.zone_name, "
        "       v.brand, v.vehicle_type, TIMESTAMPDIFF(SECOND, NOW(), r.expire_time) AS remain_seconds "
        "FROM reservation r JOIN parking_space s ON s.space_id = r.space_id "
        "JOIN parking_zone z ON z.zone_id = s.zone_id JOIN vehicle v ON v.vehicle_id = r.vehicle_id "
        "WHERE r.user_id = %s AND r.status = 'pending' AND r.expire_time > NOW() "
        "ORDER BY r.res_id DESC LIMIT 1", (uid,))
    active_rows = db.query(
        "SELECT record_id, plate_no, entry_time, res_id, space_id, space_no, space_type, hourly_rate, "
        "       zone_name, parked_minutes, estimated_fee "
        "FROM v_active_parking WHERE user_id = %s ORDER BY record_id DESC", (uid,))

    pending = None
    if pending_rows:
        pending = mask_fields(pending_rows[0], ("plate_no",))
        pending["remain_seconds"] = max(0, int(pending.get("remain_seconds") or 0))
    active = [mask_fields(r, ("plate_no",)) for r in active_rows]

    history_counts, history_total = {}, 0
    for row in history_rows:
        cnt = int(row["cnt"] or 0)
        if cnt > 0:
            history_counts[int(row["zone_id"])] = cnt
            history_total += cnt
    zone_names = {int(z["zone_id"]): z["zone_name"] for z in zones}
    top_zone_id, top_cnt = (None, 0)
    if history_counts:
        top_zone_id, top_cnt = max(history_counts.items(), key=lambda kv: (kv[1], -kv[0]))

    zone_has_ne, spaces_by_zone = {}, {}
    for sp in all_spaces:
        zid = int(sp["zone_id"])
        if sp["space_type"] == "new_energy":
            zone_has_ne[zid] = True
        if sp["status"] == "free":
            spaces_by_zone.setdefault(zid, []).append(sp)

    targets = list(vehicles) if vehicles else [None]
    evaluated = []
    for v in targets:
        vtype = v["vehicle_type"] if v else None
        ranked = _rec_rank_zones(zones, spaces_by_zone, zone_has_ne, history_counts, history_total, vtype)
        if ranked:
            evaluated.append((v, ranked))

    def _to_rec(item, vehicle):
        zone, space = item["_zone"], item["_space"]
        total = item["score"]
        rec = {
            "zone_id": int(zone["zone_id"]), "zone_code": zone["zone_code"], "zone_name": zone["zone_name"],
            "location_desc": zone.get("location_desc") or "", "floor_level": int(zone.get("floor_level") or 0),
            "space_id": int(space["space_id"]), "space_no": space["space_no"], "space_type": space["space_type"],
            "hourly_rate": item["_rate"],
            "vehicle_id": int(vehicle["vehicle_id"]) if vehicle else None,
            "vehicle_type": vehicle["vehicle_type"] if vehicle else None,
            "plate_no": mask_plate(vehicle["plate_no"]) if vehicle else None,
            "brand": (vehicle.get("brand") or "") if vehicle else "",
            "score": total, "match_level": _rec_match_level(total),
            "breakdown": item["breakdown"],
            "reasons": _rec_reasons(zone, space, vehicle, total, item["breakdown"], item["_hcnt"],
                                    history_total, item["_min_rate"],
                                    zone_has_ne.get(int(zone["zone_id"]), False), item["_mode"]),
            "free_cnt": int(zone["free_cnt"]), "total_cnt": int(zone["total_cnt"]),
            "free_rate": round(float(zone["free_rate"]), 1),
            "hold_minutes": REC_HOLD_MINUTES,
        }
        return rec

    recommendation, alternatives, no_space_reason = None, [], ""
    if evaluated:
        best_vehicle, best_ranked = max(
            evaluated,
            key=lambda pair: (pair[1][0]["score"], pair[1][0]["breakdown"]["fit"],
                              -(int(pair[0]["vehicle_id"]) if pair[0] else 0)))
        recommendation = _to_rec(best_ranked[0], best_vehicle)
        alternatives = [_to_rec(item, best_vehicle) for item in best_ranked[1:4]]
    elif vehicles:
        no_space_reason = "当前没有适合您名下车辆的空闲车位（新能源专用车位仅限新能源车辆预约），可查看详细车位或稍后再试"
    else:
        no_space_reason = "当前暂无可推荐的普通空闲车位，绑定车辆后可获得更精准的推荐"

    can_reserve = bool(recommendation and recommendation["vehicle_id"] is not None and not pending and not active)
    if pending:
        block_reason = "pending"
    elif active:
        block_reason = "parking"
    elif not vehicles:
        block_reason = "no_vehicle"
    elif not recommendation:
        block_reason = "no_space"
    else:
        block_reason = ""

    masked_vehicles = mask_fields(vehicles, ("plate_no",)) if vehicles else []
    return {
        "server_time": now_str(),
        "profile": {
            "credit_score": int(user.get("credit_score") or 0),
            "vehicles": masked_vehicles,
            "selected_vehicle_id": recommendation["vehicle_id"] if recommendation else None,
            "needs_vehicle": len(masked_vehicles) == 0,
            "history": {
                "days": REC_HISTORY_DAYS, "total": history_total,
                "top_zone_id": top_zone_id, "top_zone_name": zone_names.get(top_zone_id) if top_zone_id else None,
                "top_cnt": top_cnt,
            },
        },
        "pending": pending,
        "active": active,
        "can_reserve": can_reserve,
        "block_reason": block_reason,
        "recommendation": recommendation,
        "alternatives": alternatives,
        "no_space_reason": no_space_reason,
        "weights": REC_WEIGHTS,
    }


@app.route("/api/recommendations", methods=["GET"])
@login_required
def api_recommendations():
    """车主智能推荐：返回最佳推荐车位、备选方案、待使用预约与在停状态。

    可选 query 参数 vehicle_id：按本人名下指定车辆推荐；不传则自动在本人车辆中选综合最优组合。
    """
    raw_vid = request.args.get("vehicle_id")
    vid = None
    if raw_vid not in (None, ""):
        if not re.fullmatch(r"\d+", str(raw_vid).strip()) or int(str(raw_vid).strip()) <= 0:
            return fail("车辆编号必须为正整数")
        vid = int(str(raw_vid).strip())
    try:
        with DB() as db:
            data = build_recommendations(db, g.user, vid)
    except RecInputError as exc:
        return fail(str(exc), exc.status)
    return ok(data)


# =====================================================================
# 预约：查看 / 创建 / 取消
# =====================================================================
@app.route("/api/reservations/my", methods=["GET"])
@login_required
def api_my_reservations():
    with DB() as db:
        rows = db.query(
            "SELECT r.res_id, r.user_id, r.space_id, r.vehicle_id, r.plate_no, r.start_time, r.expire_time, "
            "       r.status, r.created_at, s.space_no, s.space_type, s.hourly_rate, z.zone_name, "
            "       v.brand, v.vehicle_type, "
            "       TIMESTAMPDIFF(SECOND, NOW(), r.expire_time) AS remain_seconds "
            "FROM reservation r "
            "JOIN parking_space s ON s.space_id = r.space_id "
            "JOIN parking_zone  z ON z.zone_id = s.zone_id "
            "JOIN vehicle       v ON v.vehicle_id = r.vehicle_id "
            "WHERE r.user_id = %s ORDER BY r.res_id DESC LIMIT 100", (g.user["user_id"],))
    if request.args.get("reveal") != "1":
        rows = mask_fields(rows, ("plate_no",))
    return ok({"list": rows, "server_time": now_str()})


@app.route("/api/reservations", methods=["POST"])
@login_required
def api_reserve():
    data = request.get_json(silent=True) or {}
    space_id = data.get("space_id")
    vehicle_id = data.get("vehicle_id")
    hold_minutes = data.get("hold_minutes") or 60
    if not space_id or not vehicle_id:
        return fail("请选择车位和车辆")
    try:
        hold_minutes = int(hold_minutes)
    except (TypeError, ValueError):
        return fail("保留时长必须为整数分钟")
    with DB() as db:
        outs, _ = db.call("sp_reserve_space",
                          (g.user["user_id"], int(space_id), int(vehicle_id), hold_minutes),
                          ["res_id", "code", "msg"])
    resp, msg = proc_result(outs)
    if resp:
        return resp
    return ok({"res_id": outs["res_id"]}, msg)


@app.route("/api/reservations/<int:rid>/cancel", methods=["POST"])
@login_required
def api_cancel_reservation(rid):
    with DB() as db:
        outs, _ = db.call("sp_cancel_reservation", (rid, g.user["user_id"]), ["code", "msg"])
    resp, msg = proc_result(outs)
    if resp:
        return resp
    return ok(None, msg)


# =====================================================================
# 占用 / 停车：入场、离场结算、我的停车
# =====================================================================
@app.route("/api/parking/occupy", methods=["POST"])
@login_required
def api_occupy():
    data = request.get_json(silent=True) or {}
    space_id = data.get("space_id")
    vehicle_id = data.get("vehicle_id")
    if not space_id or not vehicle_id:
        return fail("请选择车位和车辆")
    with DB() as db:
        outs, _ = db.call("sp_occupy_space",
                          (g.user["user_id"], int(space_id), int(vehicle_id)),
                          ["record_id", "res_id", "code", "msg"])
    resp, msg = proc_result(outs)
    if resp:
        return resp
    return ok({"record_id": outs["record_id"], "res_id": outs["res_id"]}, msg)


@app.route("/api/parking/<int:record_id>/exit", methods=["POST"])
@login_required
def api_exit(record_id):
    with DB() as db:
        outs, _ = db.call("sp_exit_parking", (record_id, g.user["user_id"]),
                          ["fee", "minutes", "code", "msg"])
    resp, msg = proc_result(outs)
    if resp:
        return resp
    return ok({"fee": outs["fee"], "minutes": outs["minutes"], "msg": msg}, msg)


@app.route("/api/parking/my", methods=["GET"])
@login_required
def api_my_parking():
    with DB() as db:
        active = db.query("SELECT * FROM v_active_parking WHERE user_id = %s", (g.user["user_id"],))
        history = db.query(
            "SELECT p.record_id, p.space_id, p.res_id, p.plate_no, p.entry_time, p.exit_time, "
            "       p.duration_minutes, p.fee, p.status, p.pay_status, s.space_no, s.hourly_rate, z.zone_name "
            "FROM parking_record p "
            "JOIN parking_space s ON s.space_id = p.space_id "
            "JOIN parking_zone  z ON z.zone_id = s.zone_id "
            "WHERE p.user_id = %s ORDER BY p.record_id DESC LIMIT 100", (g.user["user_id"],))
    reveal = request.args.get("reveal") == "1"
    if not reveal:
        active = mask_fields(active, ("plate_no",))
        history = mask_fields(history, ("plate_no",))
    return ok({"active": active, "history": history, "server_time": now_str()})


# =====================================================================
# 管理员：数据概览与统计
# =====================================================================
@app.route("/api/admin/overview", methods=["GET"])
@admin_required
def api_admin_overview():
    with DB() as db:
        zones = db.query("SELECT * FROM v_space_summary ORDER BY zone_id")
        total = {"total_cnt": 0, "free_cnt": 0, "reserved_cnt": 0, "occupied_cnt": 0, "maintenance_cnt": 0}
        for z in zones:
            for k in total:
                total[k] += int(z[k] or 0)
        total["free_rate"] = round(total["free_cnt"] / total["total_cnt"] * 100, 1) if total["total_cnt"] else 0.0
        today = db.query_one(
            "SELECT COUNT(*) AS order_cnt, IFNULL(SUM(fee), 0) AS fee "
            "FROM parking_record WHERE status='finished' AND DATE(exit_time) = CURDATE()")
        all_rev = db.query_one(
            "SELECT COUNT(*) AS order_cnt, IFNULL(SUM(fee), 0) AS total_fee "
            "FROM parking_record WHERE status='finished'")
        users = db.query_one(
            "SELECT COUNT(*) AS total, SUM(role='owner') AS owners, SUM(status=0) AS disabled FROM sys_user")
        pending = db.query_one("SELECT COUNT(*) AS c FROM reservation WHERE status='pending'")["c"]
        active_parking = db.query("SELECT * FROM v_active_parking ORDER BY entry_time DESC")
        if request.args.get("reveal") == "1" and active_parking:
            # 视图已对手机号脱敏；管理员按需查看明文时，单独补足当前在停车主手机号
            uids = tuple(sorted({int(r["user_id"]) for r in active_parking}))
            with DB() as db2:
                ph = db2.query("SELECT user_id, phone FROM sys_user WHERE user_id IN (%s)" % ",".join(["%s"] * len(uids)), uids)
            phone_map = {int(r["user_id"]): r["phone"] for r in ph}
            for r in active_parking:
                r["phone"] = phone_map.get(int(r["user_id"]), r["phone"])
    return ok({"total": total, "zones": zones, "today": today, "revenue": all_rev, "users": users,
               "pending_reservations": pending,
               "active_parking": active_parking if request.args.get("reveal") == "1" else mask_fields(active_parking, ("phone", "plate_no")),
               "server_time": now_str()})


@app.route("/api/admin/stats/revenue", methods=["GET"])
@admin_required
def api_admin_revenue():
    days = request.args.get("days", default=7, type=int)
    with DB() as db:
        _, rows = db.call("sp_daily_revenue", (days,), [], fetch_result=True)
    return ok({"list": rows or [], "days": days})


@app.route("/api/admin/stats/spending", methods=["GET"])
@admin_required
def api_admin_spending():
    limit = request.args.get("limit", default=10, type=int)
    with DB() as db:
        _, rows = db.call("sp_user_spending", (limit,), [], fetch_result=True)
    return ok({"list": rows or []})


# =====================================================================
# 管理员：车位管理（增删改：全部通过存储过程，乐观锁字段 version）
# =====================================================================
@app.route("/api/admin/spaces", methods=["POST"])
@admin_required
def api_admin_create_space():
    data = request.get_json(silent=True) or {}
    try:
        zone_id = int(data.get("zone_id"))
        rate = float(data.get("hourly_rate"))
    except (TypeError, ValueError):
        return fail("所属区域和费率必须填写")
    with DB() as db:
        zone = db.query_one("SELECT floor_level FROM parking_zone WHERE zone_id=%s", (zone_id,))
        if not zone:
            return fail("所属区域不存在", 404)
        floor = zone["floor_level"]
        outs, _ = db.call("sp_create_space",
                          (zone_id, str(data.get("space_sequence", data.get("space_no")) or ""), data.get("space_type") or "normal", rate, floor),
                          ["space_id", "code", "msg"])
    resp, msg = proc_result(outs)
    if resp:
        return resp
    return ok({"space_id": outs["space_id"]}, msg)


@app.route("/api/admin/spaces/<int:space_id>", methods=["PUT"])
@admin_required
def api_admin_update_space(space_id):
    data = request.get_json(silent=True) or {}
    try:
        zone_id = int(data.get("zone_id"))
        rate = float(data.get("hourly_rate"))
        version = max(0, int(data.get("version")))
    except (TypeError, ValueError):
        return fail("参数不完整（区域、费率、版本号）")
    with DB() as db:
        zone = db.query_one("SELECT floor_level FROM parking_zone WHERE zone_id=%s", (zone_id,))
        if not zone:
            return fail("所属区域不存在", 404)
        floor = zone["floor_level"]
        outs, _ = db.call("sp_update_space",
                          (space_id, zone_id, str(data.get("space_sequence", data.get("space_no")) or ""), data.get("space_type") or "normal",
                           rate, data.get("status") or "free", version, floor),
                          ["new_version", "code", "msg"])
    code = int(outs.get("code") if outs.get("code") is not None else -1)
    if code == 2:  # 乐观锁冲突
        return fail(outs.get("msg"), 409, conflict=True)
    resp, msg = proc_result(outs)
    if resp:
        return resp
    return ok({"new_version": outs.get("new_version")}, msg)


@app.route("/api/admin/spaces/<int:space_id>", methods=["DELETE"])
@admin_required
def api_admin_delete_space(space_id):
    with DB() as db:
        outs, _ = db.call("sp_delete_space", (space_id,), ["code", "msg"])
    resp, msg = proc_result(outs)
    if resp:
        return resp
    return ok(None, msg)


@app.route("/api/admin/zones", methods=["POST"])
@admin_required
def api_admin_create_zone():
    data = request.get_json(silent=True) or {}
    try:
        floor = parse_floor(data.get('floor_level', 0))
    except ValueError as exc:
        return fail(str(exc))
    with DB() as db:
        outs, _ = db.call("sp_create_zone", (data.get("zone_name") or "", data.get("location_desc") or "", floor),
                          ["zone_id", "code", "msg"])
    resp, msg = proc_result(outs)
    if resp:
        return resp
    return ok({"zone_id": outs["zone_id"]}, msg)


@app.route("/api/admin/zones/<int:zone_id>", methods=["PUT"])
@admin_required
def api_admin_update_zone(zone_id):
    data = request.get_json(silent=True) or {}
    try:
        floor = parse_floor(data['floor_level']) if 'floor_level' in data else None
    except ValueError as exc:
        return fail(str(exc))
    with DB() as db:
        if floor is None:
            current=db.query_one('SELECT floor_level FROM parking_zone WHERE zone_id=%s',(zone_id,))
            if not current: return fail('区域不存在',404)
            floor=current['floor_level']
        outs, _ = db.call("sp_update_zone", (zone_id, data.get("zone_name") or "", data.get("location_desc") or "", floor),
                          ["code", "msg"])
    resp, msg = proc_result(outs)
    if resp:
        return resp
    return ok(None, msg)


@app.route("/api/admin/zones/<int:zone_id>", methods=["DELETE"])
@admin_required
def api_admin_delete_zone(zone_id):
    with DB() as db:
        outs, _ = db.call("sp_delete_zone", (zone_id,), ["code", "msg"])
    resp, msg = proc_result(outs)
    if resp:
        return resp
    return ok(None, msg)


@app.route("/api/admin/zones/<int:zone_id>/coords", methods=["PUT"])
@admin_required
def api_admin_set_zone_coords(zone_id):
    """设置或清除区域地图坐标（经由 DEFINER 存储过程写入，应用账号无需表 UPDATE 权限）。

    请求体：{"lng": 114.3458, "lat": 30.5132}；两者均为空（null 或 ""）表示清除坐标。
    """
    data = request.get_json(silent=True) or {}
    try:
        lng = parse_coord(data.get("lng"), "经度", -180, 180)
        lat = parse_coord(data.get("lat"), "纬度", -90, 90)
    except ValueError as exc:
        return fail(str(exc))
    if (lng is None) != (lat is None):
        return fail("经度和纬度必须同时填写或同时清空")
    with DB() as db:
        outs, _ = db.call("sp_set_zone_coords", (zone_id, lng, lat), ["code", "msg"])
    resp, msg = proc_result(outs)
    if resp:
        return resp
    x, y = map_pixel(lng, lat)
    return ok({"zone_id": zone_id, "lng": lng, "lat": lat, "x": x, "y": y}, msg)


# =====================================================================
# 管理员：用户管理（直接 UPDATE sys_user，角色权限由数据库授权表控制）
# =====================================================================
@app.route("/api/admin/users", methods=["GET"])
@admin_required
def api_admin_users():
    with DB() as db:
        rows = db.query(
            "SELECT u.user_id, u.username, u.real_name, u.phone, u.role, u.credit_score, u.status, u.created_at, "
            "       (SELECT COUNT(*) FROM vehicle v WHERE v.user_id = u.user_id) AS vehicle_cnt, "
            "       (SELECT COUNT(*) FROM reservation r WHERE r.user_id = u.user_id) AS res_cnt, "
            "       (SELECT COUNT(*) FROM parking_record p WHERE p.user_id = u.user_id) AS rec_cnt "
            "FROM sys_user u ORDER BY u.user_id")
    return ok({"list": rows if request.args.get("reveal") == "1" else mask_fields(rows, ("phone",))})


@app.route("/api/admin/users/<int:uid>/private", methods=["GET"])
@admin_required
def api_admin_user_private(uid):
    """管理员按需查看单个用户的明文手机号（独立授权接口，前端默认不调用）。"""
    with DB() as db:
        row = db.query_one("SELECT user_id, username, real_name, phone FROM sys_user WHERE user_id = %s", (uid,))
    if not row:
        return fail("用户不存在", 404)
    return ok(row)


@app.route("/api/admin/users/<int:uid>", methods=["PUT"])
@admin_required
def api_admin_update_user(uid):
    data = request.get_json(silent=True) or {}
    role = data.get("role") or "owner"
    status = 1 if int(data.get("status", 1)) == 1 else 0
    try:
        credit = max(0, min(150, int(data.get("credit_score", 100))))
    except (TypeError, ValueError):
        return fail("信用分必须为整数")
    if role not in ("owner", "admin"):
        return fail("角色不合法")
    if uid == int(g.user["user_id"]) and (role != "admin" or status != 1):
        return fail("不能禁用自己或取消自己的管理员角色")
    with DB() as db:
        row = db.query_one("SELECT user_id FROM sys_user WHERE user_id = %s", (uid,))
        if not row:
            return fail("用户不存在", 404)
        db.execute("UPDATE sys_user SET role=%s, status=%s, credit_score=%s WHERE user_id=%s",
                   (role, status, credit, uid))
    return ok(None, "用户信息已更新")


@app.route("/api/admin/users/<int:uid>/reset-password", methods=["POST"])
@admin_required
def api_admin_reset_password(uid):
    salt = secrets.token_hex(4)
    new_hash = hashlib.sha256((salt + "123456").encode("utf-8")).hexdigest()
    with DB() as db:
        row = db.query_one("SELECT user_id FROM sys_user WHERE user_id = %s", (uid,))
        if not row:
            return fail("用户不存在", 404)
        db.execute("UPDATE sys_user SET salt=%s, password_hash=%s WHERE user_id=%s", (salt, new_hash, uid))
    return ok(None, "密码已重置为 123456")


# =====================================================================
# 管理员：预约记录 / 停车记录 / 操作日志
# =====================================================================
@app.route("/api/admin/reservations", methods=["GET"])
@admin_required
def api_admin_reservations():
    status = request.args.get("status") or ""
    sql = ("SELECT r.res_id, r.user_id, u.username, u.real_name, r.space_id, s.space_no, z.zone_name, "
           "       r.plate_no, r.start_time, r.expire_time, r.status, r.created_at, "
           "       TIMESTAMPDIFF(SECOND, NOW(), r.expire_time) AS remain_seconds "
           "FROM reservation r JOIN sys_user u ON u.user_id = r.user_id "
           "JOIN parking_space s ON s.space_id = r.space_id JOIN parking_zone z ON z.zone_id = s.zone_id "
           "WHERE 1=1")
    args = []
    if status:
        sql += " AND r.status = %s"
        args.append(status)
    sql += " ORDER BY r.res_id DESC LIMIT 200"
    with DB() as db:
        rows = db.query(sql, args)
    if request.args.get("reveal") != "1":
        rows = mask_fields(rows, ("plate_no",))
    return ok({"list": rows, "server_time": now_str()})


@app.route("/api/admin/reservations/<int:rid>/plate", methods=["GET"])
@admin_required
def api_admin_reservation_plate(rid):
    """管理员按需查看单条预约记录的完整车牌。"""
    with DB() as db:
        row = db.query_one("SELECT res_id, plate_no FROM reservation WHERE res_id = %s", (rid,))
    if not row:
        return fail("预约记录不存在", 404)
    return ok(row)


@app.route("/api/admin/records", methods=["GET"])
@admin_required
def api_admin_records():
    status = request.args.get("status") or ""
    sql = ("SELECT p.record_id, p.user_id, u.username, u.real_name, p.space_id, s.space_no, z.zone_name, "
           "       p.plate_no, p.res_id, p.entry_time, p.exit_time, p.duration_minutes, p.fee, p.status, p.pay_status "
           "FROM parking_record p JOIN sys_user u ON u.user_id = p.user_id "
           "JOIN parking_space s ON s.space_id = p.space_id JOIN parking_zone z ON z.zone_id = s.zone_id "
           "WHERE 1=1")
    args = []
    if status:
        sql += " AND p.status = %s"
        args.append(status)
    sql += " ORDER BY p.record_id DESC LIMIT 200"
    with DB() as db:
        rows = db.query(sql, args)
    if request.args.get("reveal") != "1":
        rows = mask_fields(rows, ("plate_no",))
    return ok({"list": rows})


@app.route("/api/admin/records/<int:record_id>/plate", methods=["GET"])
@admin_required
def api_admin_record_plate(record_id):
    """管理员按需查看单条停车记录的完整车牌。"""
    with DB() as db:
        row = db.query_one("SELECT record_id, plate_no FROM parking_record WHERE record_id = %s", (record_id,))
    if not row:
        return fail("停车记录不存在", 404)
    return ok(row)


@app.route("/api/admin/logs", methods=["GET"])
@admin_required
def api_admin_logs():
    action = request.args.get("action") or ""
    limit = min(request.args.get("limit", default=100, type=int) or 100, 500)
    sql = ("SELECT l.log_id, l.user_id, u.username, l.actor, l.action_type, l.detail, l.created_at "
           "FROM operation_log l LEFT JOIN sys_user u ON u.user_id = l.user_id WHERE 1=1")
    args = []
    if action:
        sql += " AND l.action_type = %s"
        args.append(action)
    sql += " ORDER BY l.log_id DESC LIMIT %s"
    args.append(limit)
    with DB() as db:
        rows = db.query(sql, args)
        actions = db.query("SELECT action_type, COUNT(*) AS cnt FROM operation_log GROUP BY action_type ORDER BY cnt DESC")
    return ok({"list": rows, "actions": actions})


# =====================================================================
# 管理员：数据库对象、权限信息、过期处理、备份
# =====================================================================
@app.route("/api/admin/db-objects", methods=["GET"])
@admin_required
def api_admin_db_objects():
    # 优先用管理员账号读取完整对象信息；若未配置则退回应用账号
    try:
        conn = get_admin_conn()
        using = "admin_mysql"
    except pymysql.MySQLError:
        conn = None
    if conn is None:
        return fail("读取数据库对象需要管理员账号，请在 config.json 的 admin_mysql 中填写正确的账号密码", 503)
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT CURRENT_USER() AS cur_user, DATABASE() AS db, "
                        "@@transaction_isolation AS iso, @@event_scheduler AS ev_scheduler, VERSION() AS ver")
            runtime = cur.fetchone()
            cur.execute("SHOW GRANTS")
            grants = [list(r.values())[0] for r in cur.fetchall()]

            # information_schema 返回的列名为大写，这里统一用别名再映射成小写字段返回给前端
            cur.execute("SELECT table_name AS tname, table_comment AS tcomment FROM information_schema.tables "
                        "WHERE table_schema='parking_db' AND table_type='BASE TABLE' ORDER BY table_name")
            raw_tables = cur.fetchall()
            cur.execute("SELECT table_name AS tname, definer AS definer FROM information_schema.views "
                        "WHERE table_schema='parking_db' ORDER BY table_name")
            views = [{"table_name": r["tname"], "definer": r["definer"]} for r in cur.fetchall()]
            cur.execute("SELECT routine_name AS pname, security_type AS psec, definer AS pdef, created AS pcreated "
                        "FROM information_schema.routines WHERE routine_schema='parking_db' AND routine_type='PROCEDURE' "
                        "ORDER BY routine_name")
            procs = [{"routine_name": r["pname"], "security_type": r["psec"], "definer": r["pdef"],
                      "created": r["pcreated"]} for r in cur.fetchall()]
            cur.execute("SELECT trigger_name AS trg_name, action_timing AS trg_timing, event_manipulation AS trg_event, "
                        "event_object_table AS trg_table, created AS trg_created FROM information_schema.triggers "
                        "WHERE trigger_schema='parking_db' ORDER BY trigger_name")
            triggers = [{"trigger_name": r["trg_name"], "action_timing": r["trg_timing"],
                         "event_manipulation": r["trg_event"], "event_object_table": r["trg_table"],
                         "created": r["trg_created"]} for r in cur.fetchall()]
            cur.execute("SELECT event_name AS ev_name, interval_value AS ev_val, interval_field AS ev_field, "
                        "status AS ev_status, last_executed AS ev_last, definer AS ev_definer, "
                        "event_comment AS ev_comment FROM information_schema.events WHERE event_schema='parking_db'")
            events = [{"event_name": r["ev_name"], "interval_value": r["ev_val"], "interval_field": r["ev_field"],
                       "status": r["ev_status"], "last_executed": r["ev_last"], "definer": r["ev_definer"],
                       "event_comment": r["ev_comment"]} for r in cur.fetchall()]
            cur.execute("SELECT user, host FROM mysql.user WHERE user LIKE 'park\\_%' OR user LIKE 'role\\_%' "
                        "ORDER BY user, host")
            db_users = cur.fetchall()
            # 逐个账号读取授权明细（SHOW GRANTS 对角色和用户均适用）
            account_grants = []
            for u in db_users:
                cur.execute("SHOW GRANTS FOR '%s'@'%s'" % (u["user"].replace("'", ""), u["host"].replace("'", "")))
                g_rows = cur.fetchall()
                account_grants.append({"account": "%s@%s" % (u["user"], u["host"]),
                                       "grants": [list(r.values())[0] for r in g_rows]})
            cur.execute("SELECT grantee AS g_grantee, table_name AS g_table, privilege_type AS g_priv "
                        "FROM information_schema.role_table_grants WHERE table_schema='parking_db' "
                        "ORDER BY grantee, table_name, privilege_type")
            role_grants = cur.fetchall()
            # 每个表的精确行数
            tables = []
            for t in raw_tables:
                cur.execute("SELECT COUNT(*) AS c FROM parking_db.`%s`" % t["tname"])
                tables.append({"table_name": t["tname"], "rows": cur.fetchone()["c"],
                               "table_comment": t["tcomment"]})
    finally:
        conn.close()
    return ok({
        "runtime": runtime, "grants": grants, "tables": tables, "views": views,
        "procedures": procs, "triggers": triggers, "events": events,
        "db_users": db_users, "account_grants": account_grants, "role_grants": role_grants,
        "used_account": using,
    })


@app.route("/api/admin/expire-now", methods=["POST"])
@admin_required
def api_admin_expire_now():
    with DB() as db:
        outs, _ = db.call("sp_expire_reservations", (), ["count"])
    return ok({"expired": outs.get("count")}, f"已处理超时预约 {outs.get('count')} 条")


def find_mysqldump():
    configured = (CONFIG.get("backup") or {}).get("mysqldump") or ""
    if configured and os.path.exists(configured):
        return configured
    exe = shutil.which("mysqldump")
    if exe:
        return exe
    patterns = [
        r"C:\Program Files\MySQL\MySQL Server *\bin\mysqldump.exe",
        r"C:\Program Files (x86)\MySQL\MySQL Server *\bin\mysqldump.exe",
        r"C:\Program Files\MySQL\MySQL Workbench *\mysqldump.exe",
        "/usr/bin/mysqldump", "/usr/local/mysql/bin/mysqldump",
    ]
    for pat in patterns:
        hits = sorted(glob.glob(pat), reverse=True)
        if hits:
            return hits[0]
    return None


def run_backup():
    dump = find_mysqldump()
    if not dump:
        raise RuntimeError("未找到 mysqldump.exe，请在 config.json 的 backup.mysqldump 中指定路径")
    admin = CONFIG["admin_mysql"]
    dbname = CONFIG["app_mysql"].get("database", "parking_db")
    cmd = [dump, "--host", str(admin["host"]), "--port", str(admin["port"]), "--user", admin["user"],
           "--default-character-set=utf8mb4", "--single-transaction", "--routines", "--triggers",
           "--events", "--databases", dbname]
    env = os.environ.copy()
    if admin.get("password"):
        env["MYSQL_PWD"] = str(admin["password"])
    proc = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env, timeout=120)
    if proc.returncode != 0:
        err = proc.stderr.decode("utf-8", errors="replace").strip()
        raise RuntimeError(f"mysqldump 执行失败：{err}")
    os.makedirs(BACKUP_DIR, exist_ok=True)
    fname = "parking_db_%s.sql" % datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
    fpath = os.path.join(BACKUP_DIR, fname)
    with open(fpath, "wb") as f:
        f.write(proc.stdout)
    return {"file": fname, "size": os.path.getsize(fpath),
            "time": datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")}


@app.route("/api/admin/backup", methods=["POST"])
@admin_required
def api_admin_backup():
    try:
        info = run_backup()
    except Exception as e:  # noqa: BLE001
        return fail(str(e), 500)
    return ok(info, f"备份成功：{info['file']}（{info['size']} 字节）")


@app.route("/api/admin/backups", methods=["GET"])
@admin_required
def api_admin_backups():
    os.makedirs(BACKUP_DIR, exist_ok=True)
    files = []
    for name in sorted(os.listdir(BACKUP_DIR), reverse=True):
        if not name.endswith(".sql"):
            continue
        p = os.path.join(BACKUP_DIR, name)
        st = os.stat(p)
        files.append({"file": name, "size": st.st_size,
                      "time": datetime.datetime.fromtimestamp(st.st_mtime).strftime("%Y-%m-%d %H:%M:%S")})
    return ok({"list": files, "dir": "backup/backups"})


# =====================================================================
# AI 智能助手：DeepSeek API（密钥仅在服务端，前端不接触）
# =====================================================================
DEEPSEEK_SYSTEM_PROMPT = """你是 ParkGo 智慧停车管理系统的内置 AI 助手“小泊”，用简洁、友好的中文回答用户问题。

【系统事实】
- 区域数量和车位数量以实时数据库为准，不应固定为演示初始数量；状态分：空闲(free)、已预约(reserved)、占用中(occupied)、维护中(maintenance)。
- 计费规则：15 分钟内免费，超出部分按小时向上取整，具体费率按车位所属区域/类型设置，以离场时数据库触发器计算结果为准。
- 智能推荐：车主端默认首页为“智能推荐”，系统按综合评分（车型与设施匹配 40 + 历史偏好 20 + 余位充足度 25 + 价格 15）直接给出最佳推荐车位和备选方案，可一键预约；只有想自己挑选时才进入“车位总览/校区地图”查看详细车位。待使用预约或正在停车时不能新建预约。
- 预约：先绑定车辆（最多 5 辆）→ 在“智能推荐”直接一键预约，或到“车位总览”选空闲车位预约并选择保留时长 → 在“我的预约”凭同一辆车、同一车位入场；超时未入场由事件自动过期并扣 5 分信用分（初始 100，范围 0~150）。
- 临时停车：空闲车位可直接点“占用”；离场在“我的停车”点“离场结算”，触发器自动计算时长与费用并释放车位。
- 演示账号：admin / 123456（管理员），user1 ~ user6 / 123456（车主），密码均为 123456。
- 管理员端：数据概览、区域/车位/用户管理、预约记录、停车记录、操作日志、数据库对象与权限、一键备份。
- 个人资料可修改本人姓名、手机号与密码；密码采用随机盐 + SHA-256 摘要，数据库不存明文。
- 隐私脱敏：列表与展示中的手机号（138****0001）、车牌（鄂A****5）默认脱敏；
  车主可以在个人资料、我的车辆、我的预约及我的停车中点击眼睛查看或隐藏本人的完整信息，管理员按权限查看；操作提示为居中确认弹窗。
- 新增区域时设置楼层，车位自动继承；选择区域后只填数字序号，完整编号自动拼接，序号框按区域最大序号加一提示。
- /admin/ 和 /owner/ 是角色入口；每个标签页独立会话，多个同角色用户也能同时登录，退出互不影响。
- 不要向用户输出完整手机号或完整车牌，也不要编造脱敏以外的敏感信息。

【回答要求】
- 优先使用下方提供的“实时系统数据”作答，不要编造车位、车牌、费用或记录。
- 涉及本人/实时数据时只依据给定数据回答，不泄露其他用户的手机号、姓名或车牌等个人信息。
- 不要输出 Markdown 标题或过长列表；可用简短分段与要点，语气自然。
- 若问题与停车系统无关，礼貌说明你只负责 ParkGo 系统相关解答。
"""


def ai_system_context(user):
    """把当前用户与实时车位概要注入系统提示（不暴露他人敏感信息）。"""
    parts = [DEEPSEEK_SYSTEM_PROMPT]
    if user:
        parts.append("当前登录用户：%s（%s，角色：%s，信用分：%s，手机号：%s）。" % (
            user.get("real_name"), user.get("username"),
            "管理员" if user.get("role") == "admin" else "车主", user.get("credit_score"),
            mask_phone(user.get("phone"))))
    try:
        with DB() as db:
            zones = db.query("SELECT zone_name, total_cnt, free_cnt, reserved_cnt, occupied_cnt, maintenance_cnt FROM v_space_summary ORDER BY zone_id")
            parts.append("实时车位统计：" + "；".join(
                "%s 空闲%s/共%s（预约%s、占用%s、维护%s）" % (
                    z["zone_name"], z["free_cnt"], z["total_cnt"], z["reserved_cnt"], z["occupied_cnt"], z["maintenance_cnt"])
                for z in zones))
    except Exception:  # noqa: BLE001
        pass
    return "\n".join(parts)


def call_deepseek(messages):
    cfg = (CONFIG.get("deepseek") or {})
    api_key = os.environ.get("DEEPSEEK_API_KEY") or cfg.get("api_key") or ""
    if not api_key or api_key.startswith("你的"):
        raise RuntimeError("未配置 DeepSeek API Key，请在 config.json 的 deepseek.api_key 中填写，或设置 DEEPSEEK_API_KEY 环境变量")
    base_url = (os.environ.get("DEEPSEEK_BASE_URL") or cfg.get("base_url") or "https://api.deepseek.com").rstrip("/")
    model = os.environ.get("DEEPSEEK_MODEL") or cfg.get("model") or "deepseek-chat"
    timeout = int(cfg.get("timeout") or 30)
    url = base_url + "/chat/completions"
    body = json.dumps({
        "model": model,
        "messages": messages,
        "temperature": 0.4,
        "max_tokens": 600,
        "stream": False,
    }).encode("utf-8")
    req = urllib.request.Request(url, data=body, method="POST", headers={
        "Content-Type": "application/json",
        "Authorization": "Bearer " + api_key,
    })
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        detail = e.read().decode("utf-8", errors="replace").strip()
        try:
            detail = json.loads(detail).get("error", {}).get("message", detail)
        except Exception:  # noqa: BLE001
            pass
        raise RuntimeError("DeepSeek 接口错误（HTTP %s）：%s" % (e.code, detail[:300]))
    except urllib.error.URLError as e:
        raise RuntimeError("无法连接 DeepSeek 服务：%s" % e.reason)
    choices = data.get("choices") or []
    if not choices:
        raise RuntimeError("DeepSeek 返回内容为空")
    return (choices[0].get("message") or {}).get("content") or ""


@app.route("/api/ai/chat", methods=["POST"])
@login_required
def api_ai_chat():
    data = request.get_json(silent=True) or {}
    question = str(data.get("message") or "").strip()
    if not question:
        return fail("请输入问题")
    if len(question) > 500:
        return fail("问题内容过长，请控制在 500 字以内")
    history = data.get("history") or []
    msgs = [{"role": "system", "content": ai_system_context(g.user)}]
    if isinstance(history, list):
        for item in history[-8:]:
            if not isinstance(item, dict):
                continue
            role = item.get("role")
            content = str(item.get("content") or "").strip()
            if role in ("user", "assistant") and content:
                msgs.append({"role": role, "content": content[:500]})
    msgs.append({"role": "user", "content": question})
    try:
        reply = call_deepseek(msgs)
    except Exception as e:  # noqa: BLE001
        return fail(str(e), 502)
    return ok({"reply": reply})


def register_portal_routes():
    """Reuse business handlers with independent URL-scoped sessions.

    /api remains available for existing CLI tests; it does not share the portal cookies.
    """
    routes = [rule for rule in app.url_map.iter_rules() if rule.rule.startswith("/api/")]
    for portal in ("admin", "owner"):
        for rule in routes:
            app.add_url_rule(
                "/" + portal + rule.rule,
                endpoint=portal + "_" + rule.endpoint,
                view_func=app.view_functions[rule.endpoint],
                methods=rule.methods - {"HEAD", "OPTIONS"},
            )


register_portal_routes()


# =====================================================================
# 启动入口
# =====================================================================
if __name__ == "__main__":
    os.makedirs(BACKUP_DIR, exist_ok=True)
    host = CONFIG["web"].get("host", "127.0.0.1")
    port = int(CONFIG["web"].get("port", 5000))
    print("=" * 60)
    print("  智慧停车管理系统 ParkGo 已启动")
    print(f"  访问地址：http://{host}:{port}")
    print(f"  管理员端：http://{host}:{port}/admin/")
    print(f"  车主端  ：http://{host}:{port}/owner/")
    print(f"  数据库  ：{CONFIG['app_mysql']['user']}@{CONFIG['app_mysql']['host']}:{CONFIG['app_mysql']['port']}/{CONFIG['app_mysql']['database']}")
    print("  演示账号：admin / 123456（管理员），user1 ~ user6 / 123456（车主）")
    print("=" * 60)
    app.run(host=host, port=port, debug=False, threaded=True)
