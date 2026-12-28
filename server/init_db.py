# -*- coding: utf-8 -*-
"""
智慧停车管理系统 · 数据库一键初始化脚本

用法（在项目根目录或任意目录执行均可）：
    python server/init_db.py                       # 使用 config.json 里的 root 账号，依次执行 01~05 脚本
    python server/init_db.py --no-demo             # 不导入演示数据（03_seed_data.sql）
    python server/init_db.py --password 你的root密码  # 临时指定 MySQL root 密码
    python server/init_db.py --host 127.0.0.1 --port 3306 --user root

脚本做的事：
    1. 自动寻找本机 mysql.exe 客户端；
    2. 以 root 身份依次执行：01 建库建表 -> 02 触发器/存储过程/事件 -> 03 演示数据 -> 04 用户授权 -> 05 SQL数据快照；
    3. 执行完成后打印各表行数、数据库对象数量和授权摘要。
"""
import argparse
import glob
import json
import os
import subprocess
import sys

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CONFIG_PATH = os.path.join(BASE_DIR, "config.json")
SQL_DIR = os.path.join(BASE_DIR, "database")


def load_config():
    if os.path.exists(CONFIG_PATH):
        with open(CONFIG_PATH, "r", encoding="utf-8") as f:
            return json.load(f)
    return {}


def find_mysql():
    """寻找 mysql.exe：优先 PATH，其次常见安装目录。"""
    import shutil
    exe = shutil.which("mysql")
    if exe:
        return exe
    patterns = [
        r"C:\Program Files\MySQL\MySQL Server *\bin\mysql.exe",
        r"C:\Program Files (x86)\MySQL\MySQL Server *\bin\mysql.exe",
        r"C:\Program Files\MySQL\MySQL Workbench *\mysql.exe",
        "/usr/bin/mysql",
        "/usr/local/mysql/bin/mysql",
        "/opt/homebrew/bin/mysql",
    ]
    for pat in patterns:
        hits = sorted(glob.glob(pat), reverse=True)
        if hits:
            return hits[0]
    return None


def run_sql_file(mysql_exe, host, port, user, password, path):
    """把 SQL 文件内容通过标准输入交给 mysql 客户端执行（支持 DELIMITER，且不受中文路径影响）。"""
    with open(path, "rb") as f:
        sql_bytes = f.read()
    cmd = [
        mysql_exe,
        "--host", str(host),
        "--port", str(port),
        "--user", user,
        "--default-character-set=utf8mb4",
        "--comments",
    ]
    env = os.environ.copy()
    if password:
        env["MYSQL_PWD"] = password
    proc = subprocess.run(cmd, input=sql_bytes, stdout=subprocess.PIPE,
                          stderr=subprocess.PIPE, env=env)
    out = proc.stdout.decode("utf-8", errors="replace").strip()
    err = proc.stderr.decode("utf-8", errors="replace").strip()
    return proc.returncode, out, err


def query(mysql_exe, host, port, user, password, sql, database=None):
    cmd = [
        mysql_exe, "--host", str(host), "--port", str(port),
        "--user", user, "--default-character-set=utf8mb4", "--batch", "--raw",
        "-e", sql,
    ]
    if database:
        cmd.append(database)
    env = os.environ.copy()
    if password:
        env["MYSQL_PWD"] = password
    proc = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env)
    return proc.returncode, proc.stdout.decode("utf-8", errors="replace").strip(), \
        proc.stderr.decode("utf-8", errors="replace").strip()


def main():
    cfg = load_config()
    admin = cfg.get("admin_mysql", {})

    ap = argparse.ArgumentParser(description="停车管理系统数据库初始化")
    ap.add_argument("--host", default=admin.get("host", "127.0.0.1"))
    ap.add_argument("--port", type=int, default=admin.get("port", 3306))
    ap.add_argument("--user", default=admin.get("user", "root"))
    ap.add_argument("--password", default=None, help="MySQL 管理员密码（默认读取 config.json 的 admin_mysql.password）")
    ap.add_argument("--no-demo", action="store_true", help="不导入演示数据")
    ap.add_argument("--mysql-exe", default=None)
    args = ap.parse_args()

    password = args.password if args.password is not None else admin.get("password", "")
    mysql_exe = args.mysql_exe or find_mysql()
    if not mysql_exe:
        print("[错误] 未找到 mysql.exe，请安装 MySQL 并将其 bin 目录加入 PATH，或用 --mysql-exe 指定完整路径。")
        sys.exit(1)

    print(f"MySQL 客户端：{mysql_exe}")
    print(f"连接目标    ：{args.user}@{args.host}:{args.port}")

    scripts = ["01_schema.sql", "02_procedures_triggers_events.sql"]
    if not args.no_demo:
        scripts.append("03_seed_data.sql")
    scripts.append("04_users_privileges.sql")
    scripts.append("05_data_snapshots.sql")

    for name in scripts:
        path = os.path.join(SQL_DIR, name)
        if not os.path.exists(path):
            print(f"[错误] 缺少脚本：{path}")
            sys.exit(1)
        print(f"\n>>> 执行 {name} ...")
        code, out, err = run_sql_file(mysql_exe, args.host, args.port, args.user, password, path)
        if out:
            print(out)
        if code != 0:
            print(f"[失败] {name} 执行出错：\n{err}")
            if "Access denied" in err:
                print("提示：请检查 MySQL 管理员账号/密码是否正确（可在 config.json 的 admin_mysql 中修改，"
                      "或运行时加 --password 参数）。")
            sys.exit(code)

    # ---------- 初始化结果自检 ----------
    print("\n================ 初始化结果自检 ================")
    checks = [
        ("表数量", "SELECT COUNT(*) FROM information_schema.tables WHERE table_schema='parking_db' AND table_type='BASE TABLE'"),
        ("视图数量", "SELECT COUNT(*) FROM information_schema.views WHERE table_schema='parking_db'"),
        ("存储过程数量", "SELECT COUNT(*) FROM information_schema.routines WHERE routine_schema='parking_db' AND routine_type='PROCEDURE'"),
        ("触发器数量", "SELECT COUNT(*) FROM information_schema.triggers WHERE trigger_schema='parking_db'"),
        ("事件数量", "SELECT COUNT(*) FROM information_schema.events WHERE event_schema='parking_db'"),
    ]
    for label, sql in checks:
        code, out, err = query(mysql_exe, args.host, args.port, args.user, password, sql)
        if code == 0:
            lines = out.splitlines()
            print(f"  {label}：{lines[1] if len(lines) > 1 else '?'}")
        else:
            print(f"  {label}：查询失败 {err}")

    code, out, err = query(mysql_exe, args.host, args.port, args.user, password,
                           "SELECT 'sys_user',COUNT(*) FROM sys_user UNION ALL SELECT 'parking_zone',COUNT(*) FROM parking_zone "
                           "UNION ALL SELECT 'parking_space',COUNT(*) FROM parking_space UNION ALL SELECT 'vehicle',COUNT(*) FROM vehicle "
                           "UNION ALL SELECT 'reservation',COUNT(*) FROM reservation UNION ALL SELECT 'parking_record',COUNT(*) FROM parking_record "
                           "UNION ALL SELECT 'operation_log',COUNT(*) FROM operation_log", database="parking_db")
    if code == 0:
        print("\n  各表数据量：")
        for line in out.splitlines()[1:]:
            k, v = line.split("\t")
            print(f"    - {k:<16}: {v}")

    code, out, err = query(mysql_exe, args.host, args.port, args.user, password,
                           "SHOW VARIABLES LIKE 'event_scheduler'")
    if code == 0 and out:
        print("\n  事件调度器：" + out.splitlines()[-1].replace("\t", " = "))

    print("\n[完成] 数据库初始化成功。")
    print("  应用账号：park_app / App@2026（仅 EXECUTE 存储过程 + 有限读写，见 04_users_privileges.sql）")
    print("  演示账号：admin / 123456（管理员），user1~user6 / 123456（车主）")
    print("  下一步：python server/app.py  然后浏览器访问 http://127.0.0.1:5000")


if __name__ == "__main__":
    main()
