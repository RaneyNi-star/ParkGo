# -*- coding: utf-8 -*-
"""读取 config.json 并输出启动摘要 / Web 地址，供 start.bat 调用。"""
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
with open(os.path.join(ROOT, "config.json"), "r", encoding="utf-8") as f:
    cfg = json.load(f)

mode = sys.argv[1] if len(sys.argv) > 1 else "info"
admin = cfg.get("admin_mysql", {})
app = cfg.get("app_mysql", {})
web = cfg.get("web", {})

if mode == "info":
    pwd = str(admin.get("password", ""))
    print("[配置] 管理账号 %s@%s:%s (密码长度 %d)" % (
        admin.get("user"), admin.get("host"), admin.get("port"), len(pwd)))
    print("[配置] 应用账号 %s / %s" % (app.get("user"), app.get("database")))
elif mode == "url":
    print("http://%s:%s" % (web.get("host", "127.0.0.1"), web.get("port", 5000)))
