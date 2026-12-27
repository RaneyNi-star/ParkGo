# -*- coding: utf-8 -*-
"""
智慧停车管理系统 · 前端 UI 自动化回归测试（Playwright + 系统 Chrome，无头模式）

流程：登录页 -> 车主 user4 登录 -> 车位总览 -> 预约弹窗 -> 确认预约 -> 我的预约
      -> 立即入场 -> 我的停车（实时计费）-> 离场结算 -> 我的车辆 -> 绑定新车
      -> 退出 -> 管理员 admin 登录 -> 数据概览 -> 车位管理/编辑弹窗 -> 区域管理
      -> 用户管理 -> 预约记录 -> 停车记录 -> 操作日志 -> 数据库对象与权限 -> 注册页
每一步截图保存到 docs/screenshots/，可直接用于实验报告。

前置条件：
  1. 已重置为演示数据：python server/init_db.py
  2. 已启动后端：python server/app.py
  3. pip install playwright （并已安装 Chrome 浏览器）

用法：python tests/ui_test.py
"""
import os
import sys
import time

from playwright.sync_api import sync_playwright

BASE = os.environ.get("PARKGO_BASE", "http://127.0.0.1:5000")
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SHOTS = os.path.join(ROOT, "docs", "screenshots")
CHROME_CANDIDATES = [
    r"C:\Program Files\Google\Chrome\Application\chrome.exe",
    r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
]
os.makedirs(SHOTS, exist_ok=True)

errors = []
steps = []


def dismiss_notices(page):
    for _ in range(10):
        notice = page.locator('dialog.notice-dialog[open]').last
        if not notice.count():
            return
        print('   操作提示:', notice.locator('p').inner_text())
        notice.get_by_role('button', name='确定', exact=True).click()
    raise AssertionError('提示弹窗过多，检查是否重复报错')


def shot(page, name):
    dismiss_notices(page)
    path = os.path.join(SHOTS, name)
    page.screenshot(path=path, full_page=False)
    print("   screenshot:", name)


def step(msg):
    dismiss_notices(page)
    steps.append(msg)
    print("[STEP]", msg)


with sync_playwright() as p:
    chrome = next((c for c in CHROME_CANDIDATES if os.path.exists(c)), None)
    if chrome:
        browser = p.chromium.launch(executable_path=chrome, headless=True)
    else:
        browser = p.chromium.launch(headless=True)
    ctx = browser.new_context(viewport={"width": 1440, "height": 900}, device_scale_factor=1, locale="zh-CN")
    page = ctx.new_page()
    page.on("console", lambda m: errors.append("console." + m.type + ": " + m.text) if m.type == "error" else None)
    page.on("pageerror", lambda e: errors.append("pageerror: " + str(e)))

    # ---------- 1. 登录页 ----------
    step("打开登录页")
    page.goto(BASE.rstrip('/') + '/owner/', wait_until="networkidle")
    page.wait_for_timeout(500)
    shot(page, "01_login.png")

    # ---------- 2. 车主 user4 登录（默认进入智能推荐，再看详细车位走完整流程） ----------
    step("车主 user4 登录（默认智能推荐）")
    page.fill("#loginUsername", "user4")
    page.fill("#loginPassword", "123456")
    page.click("#loginForm button[type=submit]")
    page.wait_for_selector(".rec-hero, .rec-pending, .rec-empty", timeout=8000)
    page.wait_for_timeout(700)
    shot(page, "02_owner_recommend.png")
    step("切换到“车位总览”查看详细车位")
    page.locator('.nav-item[data-tab="spaces"]').click()
    page.wait_for_selector(".space-grid .space", timeout=8000)
    page.wait_for_timeout(600)
    tile_count = page.locator(".space-grid .space").count()
    print("   车位格子数量:", tile_count)
    shot(page, "02_owner_spaces.png")

    # ---------- 3. 点击“预约”打开弹窗 ----------
    step("点击空闲车位的“预约”按钮")
    page.locator('.space.free [data-act="open-reserve"]').first.click()
    page.wait_for_selector("#modalRoot .modal", timeout=5000)
    page.wait_for_timeout(400)
    shot(page, "03_reserve_modal.png")
    step("确认预约")
    page.locator('#modalRoot button[type=submit]').click()
    page.wait_for_timeout(900)
    notice_text = ""
    try:
        notice_text = page.locator("dialog.notice-dialog[open] p").last.inner_text(timeout=2000)
    except Exception:
        pass
    print("   预约提示:", notice_text)
    shot(page, "04_after_reserve.png")

    # ---------- 4. 我的预约 ----------
    step("进入“我的预约”")
    page.locator('.nav-item[data-tab="reservations"]').click()
    page.wait_for_selector(".tbl tbody tr", timeout=6000)
    page.wait_for_timeout(500)
    shot(page, "05_my_reservations.png")
    step("点击“立即入场占用”并确认")
    page.locator('[data-act="enter-reserved"]').first.click()
    page.wait_for_selector("#modalRoot .modal", timeout=5000)
    page.wait_for_timeout(300)
    page.locator('#modalRoot button[type=submit]').click()
    page.wait_for_timeout(1600)
    print("   当前页面标题:", page.locator("#pageTitle").inner_text())
    page.wait_for_timeout(600)
    shot(page, "06_my_parking.png")

    # ---------- 5. 离场结算 ----------
    step("点击“离场结算”并确认")
    page.locator('[data-act="exit-park"]').first.click()
    page.wait_for_selector("#modalRoot .modal", timeout=5000)
    page.wait_for_timeout(400)
    shot(page, "07_exit_modal.png")
    page.locator('#modalRoot button[type=submit]').click()
    page.wait_for_timeout(1200)
    try:
        print("   结算提示:", page.locator("dialog.notice-dialog[open] p").last.inner_text(timeout=2000))
    except Exception:
        pass
    shot(page, "08_after_exit.png")

    # ---------- 6. 我的车辆 ----------
    step("进入“我的车辆”并打开绑定车辆弹窗")
    page.locator('.nav-item[data-tab="vehicles"]').click()
    page.wait_for_selector(".vehicle-grid", timeout=6000)
    page.wait_for_timeout(400)
    shot(page, "09_vehicles.png")
    page.locator('[data-act="add-vehicle"]').first.click()
    page.wait_for_selector("#modalRoot .modal", timeout=4000)
    page.fill("#vfPlate", "鄂AD98765")
    page.select_option("#vfType", "new_energy")
    page.fill("#vfBrand", "蔚来 ET5")
    page.fill("#vfColor", "星灰")
    page.wait_for_timeout(200)
    shot(page, "10_vehicle_modal.png")
    page.locator('#modalRoot button[type=submit]').click()
    page.wait_for_timeout(1600)
    print("   车辆卡片数:", page.locator(".vehicle:not(.add)").count())
    shot(page, "11_vehicles_after_add.png")

    # ---------- 7. 退出，管理员登录 ----------
    step("退出并以 admin 登录")
    page.click("#logoutBtn")
    page.wait_for_selector("#loginView:not([hidden])", timeout=5000)
    page.goto(BASE.rstrip('/') + '/admin/', wait_until="networkidle")
    page.wait_for_timeout(300)
    page.fill("#loginUsername", "admin")
    page.fill("#loginPassword", "123456")
    page.click("#loginForm button[type=submit]")
    page.wait_for_selector(".chart", timeout=8000)
    page.wait_for_timeout(700)
    shot(page, "12_admin_dashboard.png")

    step("管理员：车位管理")
    page.locator('.nav-item[data-tab="admin-spaces"]').click()
    page.wait_for_selector(".tbl tbody tr", timeout=6000)
    page.wait_for_timeout(500)
    shot(page, "13_admin_spaces.png")
    step("管理员：打开编辑车位弹窗")
    page.locator('[data-act="edit-space"]:not([disabled])').first.click()
    page.wait_for_selector("#modalRoot .modal", timeout=4000)
    page.wait_for_timeout(300)
    shot(page, "14_admin_space_edit_modal.png")
    page.click('#modalRoot [data-act="close-modal"]')

    step("管理员：区域管理")
    page.locator('.nav-item[data-tab="admin-zones"]').click()
    page.wait_for_selector(".tbl tbody tr", timeout=6000)
    page.wait_for_timeout(400)
    shot(page, "15_admin_zones.png")

    step("管理员：用户管理")
    page.locator('.nav-item[data-tab="admin-users"]').click()
    page.wait_for_selector(".tbl tbody tr", timeout=6000)
    page.wait_for_timeout(400)
    shot(page, "16_admin_users.png")

    step("管理员：预约记录")
    page.locator('.nav-item[data-tab="admin-res"]').click()
    page.wait_for_selector(".tbl tbody tr", timeout=6000)
    page.wait_for_timeout(400)
    shot(page, "17_admin_reservations.png")

    step("管理员：停车记录")
    page.locator('.nav-item[data-tab="admin-rec"]').click()
    page.wait_for_selector(".tbl tbody tr", timeout=6000)
    page.wait_for_timeout(400)
    shot(page, "18_admin_records.png")

    step("管理员：操作日志")
    page.locator('.nav-item[data-tab="admin-logs"]').click()
    page.wait_for_selector(".tbl tbody tr", timeout=6000)
    page.wait_for_timeout(400)
    shot(page, "19_admin_logs.png")

    step("管理员：数据库对象与权限")
    page.locator('.nav-item[data-tab="admin-db"]').click()
    page.wait_for_selector(".kv-grid .kv", timeout=8000)
    page.wait_for_timeout(700)
    shot(page, "20_admin_db_objects.png")
    # 整页长截图
    page.screenshot(path=os.path.join(SHOTS, "20_admin_db_objects_full.png"), full_page=True)

    # ---------- 8. 注册页 ----------
    step("退出并查看注册表单")
    page.click("#logoutBtn")
    page.wait_for_selector("#loginView:not([hidden])", timeout=5000)
    page.goto(BASE.rstrip('/') + '/owner/', wait_until="networkidle")
    page.locator('.auth-tab[data-authtab="register"]').click()
    page.wait_for_timeout(400)
    shot(page, "21_register.png")

    browser.close()

print("\n===== 控制台错误 / 页面异常 =====")
if errors:
    for e in errors:
        print("  ", e)
else:
    print("   无")
print("完成步骤数:", len(steps))
