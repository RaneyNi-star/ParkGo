# 智慧停车管理系统（ParkGo）· 数据库课程大作业

> 基于 **MySQL 9.3 + Flask + 原生 JavaScript 单页应用** 的停车管理系统：
> 车主可以实时查看剩余车位、预约车位、占用（入场）车位、离场结算；管理员可以管理区域/车位/用户，查看统计报表与数据库对象、执行备份；
> 数据库层面完整体现 **增删查改、视图、存储过程、触发器、事件、用户授权与回收、并发控制、备份与恢复**。

---

## 一、需求对照表（作业要求 → 实现位置）

| 作业要求 | 实现内容 | 主要位置 |
| --- | --- | --- |
| 查看剩余车位 | 车位总览页：统计卡（总车位/剩余/已预约/占用/维护）+ 40 个车位格子实时状态与筛选；`v_space_summary` 视图 + `sp_get_free_spaces` 存储过程 | `web/js/app.js`、`database/01_schema.sql`、`02_procedures_triggers_events.sql` |
| 预约车位 | 选择空闲车位 → 选择车辆 → 保留时长 → 生成预约单，车位变为“已预约”；支持取消、超时自动过期（事件每分钟扫描） | `sp_reserve_space`、`sp_cancel_reservation`、`sp_expire_reservations`、`ev_expire_reservations` |
| 占用车位 | 已预约车辆“立即入场”或空闲车位直接“占用”；写入停车记录，车位变为“占用”；离场时触发器自动计算时长与费用并释放车位 | `sp_occupy_space`、`sp_exit_parking`、`trg_record_before_update` |
| 增删查改 | 车辆、区域、车位、预约、停车记录、用户、日志的完整 CRUD（前端弹窗表单 + REST 接口 + 存储过程） | `server/app.py`、`web/js/app.js`、`02_*.sql` |
| 存储过程 | 16 个存储过程（注册、查空闲车位、预约、取消、占用、离场、过期处理、车辆/区域/车位 CRUD、统计） | `database/02_procedures_triggers_events.sql` |
| 触发器 | 12 个触发器（用户/车辆校验、预约前后、停车记录前后、车位状态机与状态审计） | 同上 |
| 数据库备份 | ① 网页“立即备份”按钮（`mysqldump`）；② 命令行脚本 `backup/backup.ps1` / `restore.ps1`（已实测“备份→篡改→恢复→校验”） | `server/app.py`、`backup/` |
| 用户授权与回收 | 3 个角色 + 5 类账号；`GRANT`/`REVOKE` 演示；应用账号最小权限，删车辆/日志等越权操作全部被 MySQL 1142 拒绝 | `database/04_users_privileges.sql` |
| 并发控制 | `SELECT ... FOR UPDATE` 行锁 + 状态二次校验、唯一约束、`version` 乐观锁、死锁捕获重试（1213）、隔离级别对比实验 | `02_*.sql`、`tests/concurrency_test.py` |
| 前端 | 原生 JS 单页应用：登录/注册、车主端 4 个页面、管理端 9 个页面、30 秒自动刷新、实时计费 ticker | `web/` |

---

## 二、技术栈与目录结构

- 数据库：MySQL 9.3（InnoDB、utf8mb4），全部 DDL/DML 使用标准 SQL，兼容 MySQL 8.0+
- 后端：Python 3.12 + Flask + PyMySQL（会话登录、REST API、统一错误码映射）
- 前端：原生 HTML/CSS/JavaScript（无框架、无构建步骤），深海军蓝 + 翡翠绿视觉风格
- 测试：`requests` 接口测试、`Playwright` 界面自动化、多线程真实并发测试

```
车辆管理系统2/
├── start.bat                  # 一键启动（检查依赖 → 检查数据库 → 启动后端 → 打开浏览器）；start.bat --init 先初始化
├── requirements.txt           # Python 依赖
├── config.json                # 数据库/后端/备份配置（首次使用请填自己的 MySQL root 密码）
├── README.md
├── database/                  # 数据库脚本（按编号顺序执行，init_db.py 会自动执行 01~04）
│   ├── 01_schema.sql                    # 建库、7 张表、7 个视图（含脱敏视图）、索引与约束
│   ├── 02_procedures_triggers_events.sql# 12 个触发器、16 个存储过程、1 个定时事件
│   ├── 03_seed_data.sql                 # 演示数据（4 区域 40 车位、7 用户 7 车、历史订单等）
│   ├── 04_users_privileges.sql          # 角色/账号、GRANT 与 REVOKE
│   └── 99_drop_all.sql                  # 一键清理数据库与账号
├── server/
│   ├── app.py                 # Flask 后端（30+ REST 接口，全部业务写操作调用存储过程）
│   ├── db.py                  # 连接配置、存储过程调用封装、异常信息提取
│   └── init_db.py             # 一键初始化脚本（通过标准输入喂给 mysql 客户端，支持中文路径）
├── web/
│   ├── index.html             # 登录/注册 + 应用框架
│   ├── css/style.css
│   └── js/app.js              # 单页应用全部逻辑
├── backup/
│   ├── backup.ps1             # mysqldump 逻辑备份脚本（含对象统计与 SHA256）
│   ├── restore.ps1            # 备份恢复脚本（字节流重放 + 恢复后自检）
│   └── backups/               # 备份产物 parking_db_YYYYmmdd_HHMMSS.sql
├── tests/
│   ├── api_test.py            # 后端接口冒烟测试（43 项断言）
│   ├── concurrency_test.py    # 并发控制自动化测试（T1~T6 六个场景）
│   └── ui_test.py             # 前端 Playwright 全流程测试（18 步 + 截图）
├── docs/
│   ├── screenshots/           # 21 张界面截图（均由 ui_test.py 自动生成）
│   ├── test_results_api.txt / test_results_concurrency.txt / test_results_ui.txt
│   └── 手工演示-并发控制与权限回收.sql   # 两个 MySQL 会话手工演示用的 SQL 脚本
└── (详见下文)
```

---

## 三、快速开始

### 已有数据库升级：分层车位网格

已有系统无需重新初始化数据库，执行 `python server/migrate_layout.py`，随后重启后端。
该脚本保留用户、车辆、预约和停车记录，在 `backup/layout_before_*.json` 保存修改前的存储过程、视图及车位版本信息；重复执行不会覆盖已设置的楼层。
本项目当前数据库已完成升级。全新安装仍按下方正常初始化步骤执行。

- 车位新增 `floor_level`：`0` 地面，`-1` 地下一层（B1），`-2` 地下二层（B2），正数为地上楼层；允许范围为 `-20` 到 `100`。
- 管理员新增、编辑车位时指定所属楼层；同一区域可以拥有多个楼层。区域管理会列出已使用的楼层，车位管理可按楼层筛选。
- 车主在车位总览切换楼层，再按区域、类型和状态查看；车位统一按区域分组，以网格展示。
- 网格按区域 ID 和实际车位生成，不依赖 A/B/C 等名称前缀。空区域先在地面层显示提示，添加首个车位后归入指定楼层；增加车位自动扩展排列，删除最后一个车位后恢复空区域提示。
- 每 30 秒刷新区域、车位与楼层。类型和状态筛选只展示符合条件的车位；排序按车位编号中的自然数字顺序进行。
- 已移除平面示意图，网格只表示车位清单，不代表实际空间位置。已知演示数据中的 C 区设为 B1，其余旧车位默认地面层，可由管理员逐一修改。

回归检查：`node tests/layout_test.js`、`python -m unittest discover -s tests -p layout_api_test.py`。
原有 `api_test.py` 和 `ui_test.py` 是会改写演示数据的独立脚本，需要按原说明准备测试库，不要将其作为 unittest 模块批量导入。

### 1. 环境要求
- Windows 10/11（脚本为 PowerShell / bat；Linux/macOS 可按同样命令手动执行）
- MySQL 8.0+（本项目在 9.3.0 上实测），已启动 MySQL 服务（默认 3306）
- Python 3.9+（实测 3.12），并安装依赖：

```powershell
cd 车辆管理系统2
pip install -r requirements.txt
```

### 2. 配置数据库连接

编辑 `config.json`，把 `admin_mysql.password` 改成你本机 MySQL 的 root 密码（默认为空字符串）：

```json
{
  "admin_mysql": {"host": "127.0.0.1", "port": 3306, "user": "root", "password": "你的root密码"},
  "app_mysql":   {"host": "127.0.0.1", "port": 3306, "user": "park_app", "password": "App@2026", "database": "parking_db"},
  "web":         {"host": "127.0.0.1", "port": 5000, "secret_key": "parkgo-demo-secret-change-me"},
  "backup":      {"mysqldump": "", "backup_dir": "backup/backups"}
}
```

> 也可以不改配置文件，用命令行参数/环境变量临时指定：
> `python server/init_db.py --password 你的root密码`
> 或 `$env:PARKGO_ADMIN_PASSWORD="你的root密码"`、`$env:PARKGO_DB_PORT="3306"` 等（见 `server/db.py` 顶部映射表）。

### 3. 初始化数据库（建库建表 → 触发器/存储过程/事件 → 演示数据 → 账号授权）

```powershell
python server/init_db.py                      # 使用 config.json 的 root 账号
# 或：python server/init_db.py --password 你的root密码
# 可选：--host 127.0.0.1 --port 3306 --user root --no-demo
```

成功后会打印自检信息：7 张表、7 个视图、16 个存储过程、12 个触发器、1 个事件，各表数据量，事件调度器状态。

### 4. 启动系统

```powershell
python server/app.py
# 或者直接双击 start.bat（首次可运行 start.bat --init 自动初始化）
```

浏览器访问 <http://127.0.0.1:5000>。

首页为角色入口选择，可在同一浏览器的两个普通标签页同时打开：

- 管理员端：<http://127.0.0.1:5000/admin/>，登录 `admin`。
- 车主端：<http://127.0.0.1:5000/owner/>，登录 `user1`～`user6` 或注册车主。

每个标签页使用独立登录凭证（保存在该标签页的 sessionStorage），网页接口不使用共享 Cookie。同一浏览器可以同时打开多个 `/owner/` 登录不同车主，也可以打开多个 `/admin/` 登录管理员；切换账号、退出均只影响当前标签页。刷新保留当前登录，复制标签页或恢复页面时由服务端签发独立会话，避免复制后的标签页互相退出。入口仍会校验账号角色。
会话凭证具有 8 小时有效期，可单独撤销；服务端仅保存其摘要，运行数据在 `server/.runtime/tab_sessions.sqlite3`，不应把该运行文件作为源码提交。原有 `/api/` 接口保留给命令行测试脚本，与网页标签页会话隔离。

会话隔离回归：`python -m unittest discover -s tests -p portal_session_test.py`、`node tests/session_test.js`。

### 5. 演示账号

| 角色 | 用户名 | 密码 | 说明 |
| --- | --- | --- | --- |
| 管理员 | `admin` | `123456` | 管理后台全部功能（统计、车位/区域/用户、日志、数据库对象、备份） |
| 车主 | `user1` | `123456` | 张伟：有 2 辆车，对 A05 有一条待使用预约 |
| 车主 | `user2` | `123456` | 李娜：有 1 辆车（鄂A88888），无进行中业务（适合演示预约/占用的完整流程） |
| 车主 | `user3` | `123456` | 王强：正在 B03 停车中（适合演示离场结算） |
| 车主 | `user4`~`user6` | `123456` | 普通车主，其中 user5 陈晨因预约超时信用分为 95 |

注册页可自行注册新车主账号（用户名 3~20 位字母数字下划线，密码 ≥ 6 位，手机号 11 位）。

### 6. 清理/重置

```powershell
python server/init_db.py        # 重新执行 01→04，恢复演示数据（会 DROP 并重建 parking_db）
mysql -h 127.0.0.1 -u root -p < database/99_drop_all.sql   # 彻底删除数据库与账号
```

---

## 四、功能界面

### 4.1 登录 / 注册
![登录页](docs/screenshots/01_login.png)
![注册页](docs/screenshots/21_register.png)

登录页左侧展示系统卖点与演示账号，右侧支持登录/注册切换，登录后按角色（owner/admin）进入不同菜单。

### 4.2 车主端

| 车位总览（剩余车位、筛选、预约/占用入口） | 预约车位弹窗（选车辆 + 保留时长） |
| --- | --- |
| ![车位总览](docs/screenshots/02_owner_spaces.png) | ![预约弹窗](docs/screenshots/03_reserve_modal.png) |

| 我的预约（倒计时、立即入场、取消） | 我的停车（实时时长与预估费用、离场结算） |
| --- | --- |
| ![我的预约](docs/screenshots/05_my_reservations.png) | ![我的停车](docs/screenshots/06_my_parking.png) |

| 离场结算确认弹窗 | 我的车辆（绑定/编辑/删除） |
| --- | --- |
| ![离场结算](docs/screenshots/07_exit_modal.png) | ![我的车辆](docs/screenshots/11_vehicles_after_add.png) |

- 车位总览每 30 秒自动刷新；我的预约倒计时、我的停车“已停车时长 / 计费时长 / 预估费用”每秒刷新（与服务器时间对齐）。
- 预约只能选择“空闲”车位；新能源车只能预约/占用“新能源车位”；每辆车最多一条有效预约，每个用户同时只能有一条待使用预约。
- 离场结算金额以数据库触发器计算结果为准（前端弹窗金额仅为预估）。

### 4.3 管理端

| 数据概览（统计卡、近 7 天营收柱状图、区域使用率、消费排行、在停车辆） | 车位管理（增删改、维护切换、乐观锁版本号） |
| --- | --- |
| ![数据概览](docs/screenshots/12_admin_dashboard.png) | ![车位管理](docs/screenshots/13_admin_spaces.png) |

| 编辑车位（带 version 乐观锁） | 区域管理 |
| --- | --- |
| ![编辑车位](docs/screenshots/14_admin_space_edit_modal.png) | ![区域管理](docs/screenshots/15_admin_zones.png) |

| 用户管理（角色、状态、信用分、重置密码） | 预约记录 |
| --- | --- |
| ![用户管理](docs/screenshots/16_admin_users.png) | ![预约记录](docs/screenshots/17_admin_reservations.png) |

| 停车记录 | 操作日志（审计） |
| --- | --- |
| ![停车记录](docs/screenshots/18_admin_records.png) | ![操作日志](docs/screenshots/19_admin_logs.png) |

“数据库对象与权限”页面把数据库层面成果可视化（运行环境、7 表/7 视图/16 存储过程/12 触发器/1 事件、各账号 `SHOW GRANTS`、手动处理过期预约、立即备份与备份列表）：

![数据库对象与权限](docs/screenshots/20_admin_db_objects.png)

---

## 五、数据库设计

### 5.1 E-R 关系

```mermaid
erDiagram
    parking_zone ||--o{ parking_space : "包含 (1:N)"
    sys_user ||--o{ vehicle : "拥有 (1:N)"
    sys_user ||--o{ reservation : "发起 (1:N)"
    sys_user ||--o{ parking_record : "产生 (1:N)"
    parking_space ||--o{ reservation : "被预约 (1:N)"
    vehicle ||--o{ reservation : "被预约 (1:N)"
    parking_space ||--o{ parking_record : "被占用 (1:N)"
    vehicle ||--o{ parking_record : "入场 (1:N)"
    reservation |o--o| parking_record : "核销 (1:0..1)"
    sys_user ||--o{ operation_log : "记录 (1:N, 可空)"

    sys_user {
        int user_id PK
        varchar username UK
        char password_hash "SHA2(salt+password,256)"
        varchar salt
        varchar real_name
        char phone
        enum role "owner / admin"
        int credit_score "默认 100，超时预约 -5"
        tinyint status "1 正常 / 0 禁用"
    }
    parking_zone {
        int zone_id PK
        varchar zone_name UK
        varchar location_desc
    }
    parking_space {
        int space_id PK
        int zone_id FK
        varchar space_no UK
        enum space_type "normal/new_energy/accessible/vip"
        enum status "free/reserved/occupied/maintenance"
        decimal hourly_rate
        int version "乐观锁版本号"
    }
    vehicle {
        int vehicle_id PK
        int user_id FK
        varchar plate_no UK
        enum vehicle_type "normal/new_energy"
        varchar brand
        varchar color
    }
    reservation {
        bigint res_id PK
        int user_id FK
        int space_id FK
        int vehicle_id FK
        varchar plate_no "冗余快照"
        datetime start_time
        datetime expire_time
        enum status "pending/used/cancelled/expired"
    }
    parking_record {
        bigint record_id PK
        int user_id FK
        int space_id FK
        int vehicle_id FK
        bigint res_id FK "可空，临时停车为空"
        varchar plate_no
        datetime entry_time
        datetime exit_time
        int duration_minutes "触发器计算"
        decimal fee "触发器计算"
        enum status "parking/finished"
        enum pay_status "unpaid/paid"
    }
    operation_log {
        bigint log_id PK
        int user_id FK "可空"
        varchar actor
        varchar action_type
        varchar detail
        datetime created_at
    }
```

### 5.2 表结构摘要（7 张表）

| 表 | 作用 | 关键约束/索引 |
| --- | --- | --- |
| `sys_user` | 用户（车主/管理员） | PK `user_id`；UK `username`；`role`、`status`；密码不存明文（随机盐 + SHA-256） |
| `parking_zone` | 停车区域 | PK `zone_id`；UK `zone_name` |
| `parking_space` | 车位 | PK `space_id`；UK `space_no`；FK `zone_id→parking_zone`；`status` 索引；`version` 乐观锁；`hourly_rate` 费率 |
| `vehicle` | 车辆 | PK `vehicle_id`；UK `plate_no`；FK `user_id→sys_user` |
| `reservation` | 预约单 | PK `res_id`；FK 三个（user/space/vehicle）；`status`、`expire_time` 索引；状态枚举 pending/used/cancelled/expired |
| `parking_record` | 停车（占用）记录 | PK `record_id`；FK 四个（user/space/vehicle/res）；`entry_time/exit_time/duration_minutes/fee/status/pay_status` |
| `operation_log` | 操作审计日志 | PK `log_id`；FK `user_id`；`action_type`、`created_at` 索引；由触发器和存储过程写入 |

### 5.3 视图（7 个）

| 视图 | 说明 | 使用位置 |
| --- | --- | --- |
| `v_space_status` | 车位 + 区域 + 当前预约人/停车人/脱敏车牌等完整状态 | 车位总览、车位管理列表 |
| `v_space_summary` | 按区域统计：总车位、空闲、已预约、占用、维护、空闲率 | 首页统计卡、管理员数据概览 |
| `v_active_parking` | 在停车辆 + 实时已停分钟数 + 预估费用（手机号/车牌脱敏） | 我的停车、实时在停车辆 |
| `v_daily_revenue` | 按天汇总已完成订单数与营收 | 近 7 天营收柱状图 |
| `v_user_masked` | 用户脱敏清单（手机号 `138****0001`） | 报表 / 只读账号 |
| `v_reservation_masked` | 预约脱敏清单（手机号 + 车牌 `鄂A****5`） | 报表 / 只读账号 |
| `v_parking_record_masked` | 停车记录脱敏清单（手机号 + 车牌） | 报表 / 只读账号 |

> **脱敏策略**：基础表保留明文用于本人编辑与管理员按需查看；共享视图与 `v_*_masked` 输出掩码值。
> 后端按角色返回脱敏字段（车主仅本人编辑页、管理员用户/车辆详情可按需取明文）；前端展示层再做一次掩码兜底；`park_readonly` 只读账号仅能查询脱敏视图，无法读取基础明文明细表。

### 5.4 核心业务规则

1. **计费规则**（写在 `trg_record_before_update`，离场时自动计算）：
   - 停车 ≤ 15 分钟（含）免费：`fee = 0.00`；
   - 超过 15 分钟：`fee = hourly_rate × CEIL((duration_minutes − 15) / 60)`，即超出部分按小时向上取整；
   - `duration_minutes = TIMESTAMPDIFF(MINUTE, entry_time, exit_time)`，`pay_status` 由未支付改为已支付。
2. **车位状态机**（`trg_space_before_update` 强校验，非法流转直接 SIGNAL 报错）：

```
free ──预约──▶ reserved ──入场──▶ occupied ──离场──▶ free
  │                │
  ├──预约取消/超时──┘（reserved → free）
  ├──直接入场占用──▶ occupied
  └──设置维护──▶ maintenance ──下架维护──▶ free
```

3. **预约规则**（`trg_reservation_before_insert` + `sp_reserve_space`）：
   - 预约截止时间必须晚于当前时间（默认保留 30~60 分钟）；
   - 车辆必须属于当前用户、车辆类型与车位类型匹配（新能源车位仅限新能源车）；
   - 每辆车最多一条 `pending` 预约；每个用户同时只能有一条 `pending` 预约；用户存在正在停车的记录时不能再预约；
   - 预约成功，车位自动变为 `reserved`（`trg_reservation_after_insert`）；
   - 取消/过期自动释放车位；**超时未入场扣 5 分信用分**（`trg_reservation_after_update`），由事件 `ev_expire_reservations` 每分钟扫描一次。
4. **占用/离场规则**（`trg_record_before_insert`、`sp_occupy_space`、`sp_exit_parking`）：
   - 有预约单时只能占用自己预约的那个车位（并核销预约为 `used`）；无预约时只能占用 `free` 车位（临时停车）；
   - 同一辆车不能同时在两条在停记录中；
   - 离场时自动写回 `exit_time`，触发器计算费用，车位释放为 `free`。
5. **审计**：用户注册、预约/取消/过期、入场/离场结算、车位/区域/车辆/用户变更、车位状态每次变化都会写入 `operation_log`。

### 5.5 触发器清单（12 个）

| 触发器 | 时机/表 | 作用 |
| --- | --- | --- |
| `trg_user_before_insert` | BEFORE INSERT `sys_user` | 规整用户名、校验手机号格式、默认信用分 100 |
| `trg_vehicle_before_insert` | BEFORE INSERT `vehicle` | 车牌转大写并用正则校验（如 鄂A12345 / 鄂AD12345） |
| `trg_vehicle_before_update` | BEFORE UPDATE `vehicle` | 同上，防止改成非法车牌 |
| `trg_reservation_before_insert` | BEFORE INSERT `reservation` | 预约业务规则总校验（用户状态、车位空闲、类型匹配、归属、待使用预约数等） |
| `trg_reservation_after_insert` | AFTER INSERT `reservation` | 车位 `free → reserved`，写操作日志 |
| `trg_reservation_after_update` | AFTER UPDATE `reservation` | 取消/过期释放车位；`expired` 扣 5 信用分；写日志 |
| `trg_record_before_insert` | BEFORE INSERT `parking_record` | 入场校验（车位状态、人车归属、类型匹配、预约单核销合法性） |
| `trg_record_after_insert` | AFTER INSERT `parking_record` | 车位 `→ occupied`，写入场日志 |
| `trg_record_before_update` | BEFORE UPDATE `parking_record` | **核心计费**：离场时计算时长、费用与支付状态 |
| `trg_record_after_update` | AFTER UPDATE `parking_record` | 离场后释放车位 `occupied → free`，写结算日志 |
| `trg_space_before_update` | BEFORE UPDATE `parking_space` | 车位状态机保护：只允许合法状态流转 |
| `trg_space_after_update` | AFTER UPDATE `parking_space` | 车位状态变化审计（写入 `operation_log`） |

### 5.6 存储过程清单（16 个）

| 存储过程 | 参数/输出 | 说明 |
| --- | --- | --- |
| `sp_register_user` | IN 用户名/密码/姓名/手机号，OUT `user_id, code, msg` | 注册：校验 + 随机盐 + SHA-256，不存明文密码 |
| `sp_get_free_spaces` | IN `zone_id, space_type` | 查询空闲车位列表（前端“只看空闲”/筛选调用） |
| `sp_reserve_space` | IN `user_id, space_id, vehicle_id, hold_minutes`，OUT `res_id, code, msg` | **并发控制核心**：事务内 `SELECT ... FOR UPDATE` 锁车位，校验状态后插预约；捕获 1213 死锁重试，冲突返回“手慢了” |
| `sp_cancel_reservation` | IN `res_id, user_id`，OUT `code, msg` | 取消预约（本人或管理员），释放车位 |
| `sp_occupy_space` | IN `user_id, space_id, vehicle_id`，OUT `record_id, res_id, code, msg` | 入场占用：有预约核销预约，无预约直接占用；行锁防并发重复占用 |
| `sp_exit_parking` | IN `record_id, user_id`，OUT `fee, minutes, code, msg` | 离场结算：更新 `exit_time` 触发计费并释放车位 |
| `sp_expire_reservations` | OUT `count` | 批量把超时 `pending` 预约置为 `expired`（扣分+释放车位由触发器完成） |
| `sp_delete_vehicle` | IN `vehicle_id, user_id`，OUT `code, msg` | 删除车辆（应用账号无 DELETE 权限，通过定义者权限存储过程完成） |
| `sp_create_zone` / `sp_update_zone` / `sp_delete_zone` | OUT `zone_id/code/msg` | 区域增改删（有车位时禁止删除） |
| `sp_create_space` | OUT `space_id, code, msg` | 新增车位（区域必须存在、编号唯一、费率 > 0） |
| `sp_update_space` | IN …, `version`，OUT `new_version, code, msg` | 修改车位：`WHERE version = p_version`，影响 0 行则 `code=2`（接口返回 HTTP 409 冲突） |
| `sp_delete_space` | OUT `code, msg` | 删除车位（有预约/停车记录或非空闲时禁止删除） |
| `sp_daily_revenue` | IN `days`，结果集 | 近 N 天每日订单数与营收 |
| `sp_user_spending` | IN `limit`，结果集 | 用户消费排行（订单数、总时长、总消费、信用分） |

### 5.7 事件（1 个）

`ev_expire_reservations`：`EVERY 1 MINUTE` 调用 `sp_expire_reservations` 处理超时预约（脚本开头已 `SET GLOBAL event_scheduler = ON`；管理端“手动处理过期预约”按钮也可触发同一个存储过程）。

---

## 六、并发控制设计（重点）

### 6.1 四种手段

| 手段 | 位置 | 解决的问题 |
| --- | --- | --- |
| **悲观锁（行锁）+ 当前读** | `sp_reserve_space` / `sp_occupy_space`：`START TRANSACTION` → `SELECT ... FOR UPDATE` 锁住目标车位行 → 判断状态 → 写入 → `COMMIT` | 防止两个用户同时抢到同一车位（超卖/双预约）。后到的事务会阻塞等待，拿到锁后读到最新状态（当前读），发现已被占用即返回“手慢了，该车位刚刚被预约或占用” |
| **唯一约束 + 触发器业务校验** | `parking_space.space_no`、`vehicle.plate_no` 唯一键；`trg_reservation_before_insert` 校验“每车最多一条有效预约、每用户最多一条待使用预约” | 并发下同一辆车同时预约多个不同车位时，只有一个成功 |
| **乐观锁（version 字段）** | `parking_space.version`；`sp_update_space` 用 `UPDATE ... WHERE space_id=? AND version=?`，影响行数为 0 返回 `code=2`（HTTP 409） | 管理员并发编辑同一车位时避免“丢失更新”；接口把冲突提示给前端并刷新列表 |
| **死锁处理** | 存储过程的 `EXIT HANDLER FOR 1213`：回滚并重试（最多 3 次），仍失败返回 `code=-3`（HTTP 503 可重试提示） | 并发事务之间若产生循环等待，InnoDB 选择牺牲一个事务，应用不会报 500，用户收到“请重试” |

### 6.2 自动化并发测试结果（`tests/concurrency_test.py`）

实测环境：MySQL 9.3.0（InnoDB，默认隔离级别 REPEATABLE READ）+ Flask，8 个并发线程，完整输出见 `docs/test_results_concurrency.txt`。

| 编号 | 场景 | 结果 |
| --- | --- | --- |
| T1 | 8 个不同用户并发预约同一个空闲车位 | 恰好 1 个成功，其余 7 个被拒绝（“手慢了…”或死锁自动回滚后提示重试）；数据库仅 1 条 pending 预约，车位状态 `reserved` |
| T2 | 8 个不同用户并发直接占用同一个空闲车位 | 恰好 1 个成功，其余 7 个返回“该车位当前不可用”；数据库仅 1 条在停记录，车位状态 `occupied` |
| T3 | 同一辆车 8 个线程轮询抢 4 个空闲车位 | 仅 1 条成功；其余失败原因：“您已有待使用的预约，请先取消或完成入场” |
| T4 | 6 个管理员携带相同 `version` 并发修改同一车位 | 1 个 HTTP 200，其余 5 个 HTTP 409 乐观锁冲突；版本号只 +1，费率等于成功者的值，无丢失更新 |
| T5 | 隔离级别对比实验 | REPEATABLE READ：事务 A 两次读取结果不变（可重复读），提交后新事务才看到 B 的提交；READ COMMITTED：同一事务内第二次读能看到 B 新提交的行（不可重复读） |
| T6 | 两个事务以相反顺序 `SELECT ... FOR UPDATE` 交叉加锁 | InnoDB 立即检测到死锁（错误 1213）并回滚其中一个事务，另一个正常继续 |

> 说明：T1 中偶发出现 1 个请求收到 503“系统繁忙（检测到死锁），事务已回滚，请重试”，这是存储过程捕获 1213 死锁后重试耗尽的结果；最终数据库状态仍然保持“恰好 1 条预约”，不变量成立。

运行方式（需先启动后端）：

```powershell
python tests/concurrency_test.py --threads 8
# 可选：--base http://127.0.0.1:5000  --keep  --skip-deadlock
```

### 6.3 手工演示（两个 MySQL 会话）

见 `docs/手工演示-并发控制与权限回收.sql`：
- 会话 A：`START TRANSACTION; SELECT * FROM parking_space WHERE space_id=1 FOR UPDATE;` 持有行锁；会话 B 执行同样的 `FOR UPDATE` 会**阻塞等待**，A 提交后 B 读到的是最新状态；
- `SET SESSION TRANSACTION ISOLATION LEVEL READ COMMITTED` 切换到读已提交后重复 T5 实验可观察“不可重复读”；
- 授权回收演示：用 `park_ops` 登录尝试 `DELETE FROM operation_log` → `ERROR 1142`；`park_app` 尝试 `UPDATE parking_space SET status='free'` → `ERROR 1142`（因为应用只有 `EXECUTE` 存储过程权限）。

---

## 七、用户授权与回收（`database/04_users_privileges.sql`）

### 7.1 角色与账号

| 角色/账号 | 权限 | 用途 |
| --- | --- | --- |
| 角色 `role_app` | `SELECT` 全部表/视图；`INSERT, UPDATE` 车辆；`UPDATE` 用户；`EXECUTE` 全部存储过程 | 应用（Flask）连接账号 `park_app@localhost` / `park_app@127.0.0.1`，密码 `App@2026` |
| 角色 `role_readonly` | 仅 `SELECT` 脱敏视图（禁止读明文基础表） | `park_readonly@localhost` / `Read@2026`，报表只读、脱敏展示 |
| 角色 `role_auditor` | 仅 `SELECT operation_log` | `park_auditor@localhost` / `Audit@2026`，审计只看日志 |
| `park_ops@localhost` | `SELECT` 全部；车辆 `INSERT, UPDATE`；区域与日志读写 | `Ops@2026`，演示：先 `GRANT DELETE ON operation_log / vehicle`，再 `REVOKE` 删除日志与车辆增删改，最后只补授车辆 `INSERT, UPDATE` |
| `park_dba@localhost` | `ALL PRIVILEGES ON parking_db.* WITH GRANT OPTION` | `Dba@2026`，备份与 DDL 维护 |

### 7.2 关键点：应用账号“不能直接改核心业务表”

`park_app` 对 `parking_space`、`reservation`、`parking_record`、`operation_log` 只有 `SELECT`，
所有写操作都必须 `CALL` 存储过程（存储过程以 `DEFINER=root@localhost` 的权限执行），这带来：
- 业务规则集中在数据库层，任何绕过应用的写入都会被 1142 拒绝；
- 删车辆（无 DELETE 权限 → `sp_delete_vehicle`）、写日志、改车位状态都走受控入口。

实测越权示例（接口层统一返回 403）：

```sql
-- 以 park_app 登录执行：
UPDATE parking_space SET status='free' WHERE space_id=1;
-- ERROR 1142 (42000): UPDATE command denied to user 'park_app'@'localhost' for table 'parking_space'

-- 以 park_ops 登录执行：
DELETE FROM operation_log WHERE log_id=1;
-- ERROR 1142 (42000): DELETE command denied to user 'park_ops'@'localhost' for table 'operation_log'
```

验证授权：

```sql
SHOW GRANTS FOR 'park_app'@'localhost';
SHOW GRANTS FOR 'park_ops'@'localhost';
SELECT * FROM mysql.role_edges;   -- 角色与账号的绑定关系
```

---

## 八、备份与恢复

### 8.1 三种方式

| 方式 | 命令/入口 | 特点 |
| --- | --- | --- |
| 网页一键备份 | 管理员 → 数据库对象与权限 → “立即备份数据库” | 调用 `mysqldump --single-transaction --routines --triggers --events --databases parking_db`，生成 `backup/backups/parking_db_YYYYmmdd_HHMMSS.sql`，页面显示备份列表 |
| 命令行备份脚本 | `cd backup` → `.\backup.ps1`（可加 `-Port 3306 -User root -Password "" -Tag before_demo`） | 同样参数导出；自动统计备份中 表/存储过程/触发器/事件 数量并计算 SHA-256；密码经 `MYSQL_PWD` 子进程环境变量传递，不出现在命令行 |
| 命令行恢复脚本 | `.\restore.ps1`（默认恢复 backups 下最新文件）或 `.\restore.ps1 -File .\backups\parking_db_xxx.sql` | 以字节流重放 `.sql`（不会破坏中文），完成后自动查询 `information_schema` 输出对象数量自检 |

> 应用侧默认从 `config.json` 的 `admin_mysql` 读取 root 账号；通过 `-Port`/`-Password` 可连接其他实例（例如自建的测试实例 3307）。
> 还原会覆盖当前库中同名对象（备份含 `DROP TABLE IF EXISTS`），恢复前建议先做一次当前数据备份。

### 8.2 实测记录（备份 → 篡改 → 恢复 → 校验）

```
1) .\backup.ps1 -Port 3307 -Tag ru
   [成功] 备份完成  文件大小 107,372 字节
   包含对象 : 表 7 张 / 存储过程 16 个 / 触发器 12 个 / 事件 1 个
2) 模拟误操作：向 operation_log 插入 1 条垃圾记录（53 → 54 行）
3) .\restore.ps1 -File .\backups\parking_db_20261225_102521_ru.sql -Port 3307 -Password ""
   [成功] 恢复完成  自检结果 : 表 7 张 / 存储过程 16 个 / 触发器 12 个 / 事件 1 个
4) 校验：operation_log 恢复为 53 行，垃圾记录 0 条；reservation 5 行、vehicle 9 行与备份时刻完全一致
```

（项目内 `backup/backups/` 保留了一份网页端备份产物作为示例；其余测试备份文件已清理，可随时重新生成。）

---

## 九、测试与验证

| 测试 | 文件 | 结果 |
| --- | --- | --- |
| 后端接口冒烟测试（43 项：未登录 401、错误密码、预约/重复预约、占用/离场/重复离场、车辆 CRUD、非法车牌触发器拒绝、越权 403、注册、管理员统计/CRUD/乐观锁 409/日志/过期处理/数据库对象/网页备份等） | `tests/api_test.py` | **43 / 43 通过**（`docs/test_results_api.txt`） |
| 并发控制自动化测试（T1~T6） | `tests/concurrency_test.py` | **6 / 6 通过**，连续两次运行均通过（`docs/test_results_concurrency.txt`） |
| 前端 UI 自动化测试（Playwright，18 个步骤：登录→预约→入场→结算→新增车辆→管理员各页面→注册页） | `tests/ui_test.py` | 18 步全通过，生成 21 张截图（`docs/test_results_ui.txt`）；控制台仅有首屏 `/api/me` 未登录的预期 401 |
| 备份/恢复脚本 | `backup/backup.ps1`、`restore.ps1` | 备份→篡改→恢复→校验通过（见 8.2） |

> 测试前请先 `python server/init_db.py` 重置演示数据并启动后端；`ui_test.py` 需要 `playwright` 与本机 Chrome。

---

## 十、常见问题

1. **`init_db.py` 报 Access denied**：`config.json` 里 `admin_mysql.password` 没填对；或运行时加 `--password 你的root密码`。
2. **启动后页面 500 / 无法连接数据库**：确认已执行 `python server/init_db.py`，并且 `config.json` 的 `app_mysql` 与初始化时使用的实例一致（3306）。
3. **Windows 下 `mysql -h127.0.0.1` 报错**：PowerShell 会把 `-h127.0.0.1` 错误拆分，请写成 `-h 127.0.0.1 -P 3306 -u root -p`。
4. **事件调度器未开启**：`02_*.sql` 开头已执行 `SET GLOBAL event_scheduler = ON`（需要 SUPER/SYSTEM_VARIABLES_ADMIN 权限）；也可在管理端“数据库对象与权限”页手动“手动处理过期预约”。
5. **想用独立测试实例而不动本机 3306**：可以另装/初始化一个 MySQL 实例（如端口 3307），用 `python server/init_db.py --port 3307 --password ""` 初始化，然后设置环境变量 `PARKGO_DB_PORT=3307`、`PARKGO_ADMIN_PORT=3307` 启动 `python server/app.py`；备份脚本加 `-Port 3307 -Password ""`。
6. **`backup.ps1` / `restore.ps1` 被 PowerShell 执行策略拦截**：用 `pwsh -File .\backup.ps1` 或在当前会话执行 `Set-ExecutionPolicy -Scope Process RemoteSigned`。
7. **重置数据**：`python server/init_db.py`（会重建 `parking_db`，清空所有业务数据并恢复到演示状态）。

---

## 十一、可扩展方向（课程之外）

- 在线支付模拟（支付流水表 + 对账视图）、优惠券/月卡计费规则；
- 基于 MySQL 分区表归档历史 `parking_record`、按日汇总表 + 事件刷新；
- 读写分离/主从复制与备份策略（全量 + binlog 增量恢复）；
- 前端接入 WebSocket 实时推送车位状态，替代 30 秒轮询。
