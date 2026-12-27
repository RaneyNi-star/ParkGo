# -*- coding: utf-8 -*-
"""
数据库访问辅助模块：读取 config.json、创建连接、调用存储过程、结果序列化。
应用使用最小权限账号 park_app 连接数据库（只读全部 + 有限写 + EXECUTE 存储过程），
所有业务写操作都通过存储过程完成（见 database/02_procedures_triggers_events.sql）。
"""
import datetime
import decimal
import json
import os

import pymysql
from pymysql.cursors import DictCursor

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CONFIG_PATH = os.path.join(BASE_DIR, "config.json")
WEB_DIR = os.path.join(BASE_DIR, "web")
BACKUP_DIR = os.path.join(BASE_DIR, "backup", "backups")

_DEFAULT_CONFIG = {
    "admin_mysql": {"host": "127.0.0.1", "port": 3306, "user": "root", "password": ""},
    "app_mysql": {"host": "127.0.0.1", "port": 3306, "user": "park_app",
                  "password": "App@2026", "database": "parking_db"},
    "web": {"host": "127.0.0.1", "port": 5000, "secret_key": "parkgo-demo-secret"},
    "backup": {"mysqldump": "", "backup_dir": "backup/backups"},
    "deepseek": {"api_key": "", "base_url": "https://api.deepseek.com", "model": "deepseek-chat", "timeout": 30},
}


def load_config():
    cfg = json.loads(json.dumps(_DEFAULT_CONFIG))
    if os.path.exists(CONFIG_PATH):
        with open(CONFIG_PATH, "r", encoding="utf-8") as f:
            user_cfg = json.load(f)
        for section, values in user_cfg.items():
            if isinstance(values, dict) and isinstance(cfg.get(section), dict):
                cfg[section].update(values)
            else:
                cfg[section] = values
    # 环境变量可覆盖（方便不改配置文件临时切换端口，如 PARKGO_DB_PORT=3307）
    env_map = {
        "PARKGO_DB_HOST": ("app_mysql", "host"),
        "PARKGO_DB_PORT": ("app_mysql", "port"),
        "PARKGO_DB_USER": ("app_mysql", "user"),
        "PARKGO_DB_PASSWORD": ("app_mysql", "password"),
        "PARKGO_DB_NAME": ("app_mysql", "database"),
        "PARKGO_ADMIN_HOST": ("admin_mysql", "host"),
        "PARKGO_ADMIN_PORT": ("admin_mysql", "port"),
        "PARKGO_ADMIN_USER": ("admin_mysql", "user"),
        "PARKGO_ADMIN_PASSWORD": ("admin_mysql", "password"),
        "PARKGO_WEB_PORT": ("web", "port"),
        "DEEPSEEK_API_KEY": ("deepseek", "api_key"),
        "DEEPSEEK_BASE_URL": ("deepseek", "base_url"),
        "DEEPSEEK_MODEL": ("deepseek", "model"),
    }
    for env, (sec, key) in env_map.items():
        if os.environ.get(env) is not None:
            val = os.environ[env]
            cfg[sec][key] = int(val) if key == "port" else val
    return cfg


CONFIG = load_config()


def get_conn(database=None):
    """新建一个数据库连接（autocommit=True：事务由存储过程内部显式控制）。"""
    app = CONFIG["app_mysql"]
    return pymysql.connect(
        host=app["host"],
        port=int(app["port"]),
        user=app["user"],
        password=app["password"],
        database=database or app["database"],
        charset="utf8mb4",
        autocommit=True,
        cursorclass=DictCursor,
        connect_timeout=5,
    )


def get_admin_conn(database=None, dict_cursor=True):
    """用 config.json 中的管理员账号连接（仅用于读取权限对象、备份等管理操作）。"""
    admin = CONFIG["admin_mysql"]
    return pymysql.connect(
        host=admin["host"],
        port=int(admin["port"]),
        user=admin["user"],
        password=admin["password"],
        database=database or CONFIG["app_mysql"]["database"],
        charset="utf8mb4",
        autocommit=True,
        cursorclass=DictCursor if dict_cursor else pymysql.cursors.Cursor,
        connect_timeout=5,
    )


class DB:
    """with DB() as db: db.query(...) / db.call(...)  简化连接生命周期管理。"""

    def __enter__(self):
        self.conn = get_conn()
        return self

    def __exit__(self, exc_type, exc, tb):
        try:
            self.conn.close()
        except Exception:
            pass
        return False

    # ---------- 查询 ----------
    def query(self, sql, args=None):
        with self.conn.cursor() as cur:
            cur.execute(sql, args or ())
            return cur.fetchall()

    def query_one(self, sql, args=None):
        with self.conn.cursor() as cur:
            cur.execute(sql, args or ())
            return cur.fetchone()

    def execute(self, sql, args=None):
        with self.conn.cursor() as cur:
            cur.execute(sql, args or ())
            return cur.rowcount, cur.lastrowid

    # ---------- 调用存储过程 ----------
    def call(self, proc_name, in_args, out_names, fetch_result=False):
        """
        调用带 OUT 参数的存储过程，返回 (OUT 参数字典, 结果集列表或None)
        例：db.call('sp_reserve_space', (uid, space_id, vehicle_id, 60),
                     ['res_id', 'code', 'msg'])
        """
        placeholders = ", ".join(["%s"] * len(in_args) + ["@" + n for n in out_names])
        with self.conn.cursor() as cur:
            cur.execute("CALL %s(%s)" % (proc_name, placeholders), tuple(in_args))
            result_rows = None
            if fetch_result:
                result_rows = cur.fetchall()
            while cur.nextset():
                pass
            outs = {}
            if out_names:
                cur.execute("SELECT " + ", ".join("@%s AS %s" % (n, n) for n in out_names))
                outs = cur.fetchone() or {}
        return outs, result_rows


def to_jsonable(obj):
    """把 Decimal / datetime / timedelta 等类型转成 JSON 可序列化的值。"""
    if isinstance(obj, decimal.Decimal):
        return float(obj)
    if isinstance(obj, datetime.datetime):
        return obj.strftime("%Y-%m-%d %H:%M:%S")
    if isinstance(obj, datetime.timedelta):
        return int(obj.total_seconds())
    if isinstance(obj, datetime.date):
        return obj.strftime("%Y-%m-%d")
    if isinstance(obj, dict):
        return {k: to_jsonable(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [to_jsonable(v) for v in obj]
    return obj


def mysql_error_message(exc):
    """提取 MySQL 报错的中文提示文本（触发器/存储过程 SIGNAL 的 MESSAGE_TEXT 在 args[1]）。"""
    if len(exc.args) >= 2:
        msg = str(exc.args[1])
        # 部分驱动会带上 "1644 (45000): " 前缀
        if ") " in msg and msg.split(") ", 1)[0].replace("(", "").isdigit():
            msg = msg.split(") ", 1)[1]
        return msg
    return str(exc)