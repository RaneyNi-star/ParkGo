# ParkGo 智慧停车管理系统

基于 MySQL、Flask 和原生 JavaScript 的数据库课程设计项目，提供车主与管理员两个使用入口，覆盖车位预约、入场停车、离场结算和后台管理。

## 核心功能

- **车主端**：默认进入「智能推荐」直接一键预约（见下文），也可到「车位总览」按区域、楼层查看详细车位；支持绑定车辆、预约、取消预约、入场与离场结算；在校区地图上按位置查找停车场并一键预约。
- **管理端**：区域与车位管理、用户管理、预约及停车记录、营收统计、操作日志和数据库对象查看；校区地图支持维护区域经纬度。
- **智能推荐**：车主端默认首页，按车型与设施匹配、历史偏好、余位充足度、价格四项综合评分，直接给出最佳车位与备选方案，一键预约；只有想自己挑选时才进入「车位总览」或「校区地图」查看详细车位。
- **校区地图**：自绘武汉理工大学鉴湖校区示意底图（高德浅色矢量风格），现有 A–D 区按经纬度落点并实时显示空闲率，新增停车场只需填写经纬度（或在地图上点选）即可自动出现。
- **AI 助手**：接入 DeepSeek，提供停车业务问答及操作指引，支持本地应答。
- **数据保护**：密码加盐 SHA-256 哈希存储、敏感字段脱敏、角色授权、数据库备份与恢复。
- **并发控制**：事务、行锁、版本号乐观锁、死锁处理；普通业务采用读已提交（RC），多次统计查询采用可重复读（RR）一致性事务，并提供隔离级别对比实验。

### 按操作场景配置事务读取策略（答辩定位）

`server/db.py` 的 `SCENARIO_ISOLATION` 定义 `business → READ COMMITTED`、`consistent_read → REPEATABLE READ`。`get_conn()` 通过 PyMySQL 的 `init_command` 在连接初始化时执行 `SET SESSION TRANSACTION ISOLATION LEVEL ...`。场景由服务端业务代码指定，与角色无关，不从请求参数读取。

普通查询、身份核验、预约、入场、管理端编辑等使用默认 `DB()`（RC），业务写事务仍由存储过程管理。数据概览 `api_admin_overview()` 使用 `DB(scenario="consistent_read")`：以 RR 开启 `START TRANSACTION WITH CONSISTENT SNAPSHOT, READ ONLY`，同一连接查询车位、营收、用户和在停数据（含按需补充的手机号），成功提交，异常回滚，最后关闭连接。单条营收/消费统计继续使用默认 RC。SQL数据快照过程自行设置 RR 和一致性事务；数据库管理连接也显式使用 RR。

RC 允许同一事务内后续普通查询看到其他事务新提交的数据；RR 的普通快照查询在同一事务中保持一致视图。自动提交的独立查询不共享快照，因此多查询概览显式开启事务。权限仍由角色校验负责，隔离级别不赋予执行优先权。预约、入场继续使用事务和行锁，车位编辑继续校验版本号。重启后端即可生效，无需迁移数据库。回归检查：`python -m unittest tests.scenario_isolation_test`。

## 技术栈

MySQL 8.0+（InnoDB） · Python 3.12 · Flask · PyMySQL · HTML / CSS / JavaScript

## 系统预览

| 车主端 | 管理端 |
| --- | --- |
| ![车位总览](docs/screenshots/02_owner_spaces.png) | ![管理面板](docs/screenshots/12_admin_dashboard.png) |
| ![车主端智能推荐](docs/screenshots/45_owner_recommend.png) | ![推荐后待使用预约](docs/screenshots/47_owner_recommend_pending.png) |
| ![车主端校区地图](docs/screenshots/40_owner_campus_map.png) | ![管理端校区地图](docs/screenshots/42_admin_campus_map.png) |

以上为项目演示截图。

## 数据库设计

| 数据库对象 | 数量 |
| --- | ---: |
| 业务表 | 7 |
| 视图 | 7 |
| 存储过程 | 17 |
| 触发器 | 12 |
| 定时事件 | 1 |

数据库通过主外键、联合索引及约束保持数据一致性，使用存储过程和触发器实现车位状态流转、停车计费及操作审计，定时事件处理超时预约。

## 本地运行

安装 Python 及 MySQL，并确保 mysql 客户端可用。

首次拉取后，在项目根目录复制配置模板（已有 `config.json` 时跳过，避免覆盖本地配置）：

```powershell
Copy-Item config.example.json config.json
```

编辑 `config.json`：`admin_mysql.password` 填写本机 MySQL 管理员密码，`deepseek.api_key` 填写自己的 DeepSeek API Key（不使用 AI 助手可留空），`web.secret_key` 替换为自己的随机字符串。`app_mysql.password` 中的 `App@2026` 是 `database/04_users_privileges.sql` 创建的课程演示账号密码，已有数据库请按实际账号配置。其他地址和端口按需修改。

`config.example.json` 只提供公开模板；真实的 `config.json` 已被 Git 忽略。环境变量（例如 `DEEPSEEK_API_KEY`、`PARKGO_ADMIN_PASSWORD`）优先于配置文件；修改后重启后端。

首次初始化新数据库：

```powershell
pip install -r requirements.txt
python server/init_db.py
python server/app.py
```

初始化会重建 parking_db，请在独立开发或演示环境执行。

已有数据库只需配置后运行 `python server/app.py`；安装 SQL 定时快照请使用下文的 `python server/install_data_snapshots.py`。

访问 http://127.0.0.1:5000。AI 助手可选配置 DEEPSEEK_API_KEY 环境变量。本地配置和真实密钥请勿提交到仓库。

## 手动完整备份

管理员在网页中点击“立即备份”，或手动执行 `backup/backup.ps1`，通过 mysqldump 导出数据库结构、数据、视图、存储过程、触发器和事件。SQL文件保存在 `backup/backups`，恢复使用 `backup/restore.ps1`。完整文件备份仅手动触发；自动备份使用下面的SQL数据快照。

## SQL 定时数据快照（课程演示）

`database/05_data_snapshots.sql` 提供纯 SQL 的自动数据快照：MySQL 事件 `parking_backup.ev_daily_data_snapshot` 每天01:00调用 `parking_backup.sp_create_data_snapshot`，在独立的 `parking_backup` 库保存七张业务表的数据。时间以事件安装连接的 MySQL 时区为准，首次计划从下一天开始；MySQL需运行且 `event_scheduler=ON`。MySQL事件不保证补跑停机期间错过的任务。已有数据库只需执行以下命令，无需重新初始化或重启后端：

```powershell
python server/install_data_snapshots.py
```

新初始化也会自动执行05脚本。重复安装会更新过程和事件，但保留快照历史和业务数据。SQL脚本不向 `park_app` 或只读角色授予快照库权限；使用安装时的管理账号演示以下SQL：

```sql
-- 手动生成一批快照（独立连接、无外层事务）
CALL parking_backup.sp_create_data_snapshot(@snapshot_id);
SELECT @snapshot_id;

-- 查看历史批次、各表行数，不读取敏感字段
SELECT * FROM parking_backup.snapshot_batch ORDER BY snapshot_id DESC;
SELECT table_name, row_count
FROM parking_backup.snapshot_table
WHERE snapshot_id = @snapshot_id;

-- 将一批车位JSON数据展开为普通查询结果
SELECT t.*
FROM parking_backup.snapshot_table s,
JSON_TABLE(s.rows_json, '$[*]' COLUMNS (
    space_id INT PATH '$.space_id',
    space_no VARCHAR(10) PATH '$.space_no',
    status VARCHAR(20) PATH '$.status',
    hourly_rate DECIMAL(6,2) PATH '$.hourly_rate'
)) AS t
WHERE s.snapshot_id = @snapshot_id AND s.table_name = 'parking_space';

-- 查看事件状态、最近执行时间及时区
SELECT EVENT_NAME, STATUS, STARTS, LAST_EXECUTED, TIME_ZONE
FROM information_schema.EVENTS
WHERE EVENT_SCHEMA = 'parking_backup';
-- 停用/重新启用SQL快照，不影响手动完整备份
ALTER EVENT parking_backup.ev_daily_data_snapshot DISABLE;
ALTER EVENT parking_backup.ev_daily_data_snapshot ENABLE;
```

快照过程使用RR一致性读取和事务，七张表全成功才提交，失败回滚并抛错；命名锁防止同时生成多批。每批保存七个JSON数组（含空表），原主键、全部当前字段和NULL均保留。`completed_at` 非空代表批次已完成；事件失败详情需查MySQL错误日志，`LAST_EXECUTED`只表示触发时间。业务表新增字段时应同步更新过程；每表整体聚合JSON，适用于本课程小规模数据，不用于大规模备份。可执行 `python -m unittest tests.data_snapshot_test`，在临时独立数据库验证完整性、空表、回滚和并发互斥。

SQL快照只保存数据，不含原表DDL、视图、触发器等定义；与源库位于同一实例，不防整机或实例故障。当前不自动清理历史快照，也不直接覆盖业务数据；展示和对照可通过 `JSON_TABLE` 查询，完整恢复继续使用 `.sql` 文件和 `restore.ps1`。现有 mysqldump 仍仅导出 `parking_db`，不包含 `parking_backup` 历史；重装实例后可重新执行05脚本安装快照功能。

## 项目结构

| 目录 | 说明 |
| --- | --- |
| database/ | 建表、视图、存储过程、触发器、事件与授权脚本 |
| server/ | Flask 后端与数据库连接 |
| web/ | 前端页面、样式及交互 |
| backup/ | 数据库备份与恢复脚本 |
| tests/ | 接口、并发、权限与界面测试 |
| docs/ | 项目截图及演示说明 |


### 区域与车位数字序号

管理员选择区域后只填写数字序号，系统按固定区域标识拼接完整编号，例如 A 区填写 2 自动生成 A02，E 区填写 2 自动生成 E02。切换所属区域时保留数字序号，重新生成前缀。后端及存储过程拒绝与区域不匹配的完整编号，并继续校验补零后的重复编号。

区域使用固定 `zone_code`，显示名称修改不改变已有车位前缀。标准 A区/B区等名称在新建时采用对应字母作为标识；自定义名称会生成独立标识，在车位表单的区域选项中显示。

已有数据库升级执行 `python server/migrate_zone_codes.py` 后重启后端。脚本先备份区域和相关存储过程，保留车位 ID 与历史业务；当前本地数据库已经完成升级。

### 区域楼层与建议序号

新增或编辑区域时设置楼层，车位自动继承所属区域楼层，无需重复填写。区域存在已预约或占用车位时不能修改楼层；其他情况下修改会同步更新区域内车位，并增加其版本号。

新增车位的数字序号输入框，按该区现有最大序号加一显示动态占位提示，例如 A15 对应建议 16，B10 对应建议 11；空区域建议 1。提示不会覆盖手工输入，重复提交仍由数据库约束拦截。

已有数据库执行 `python server/migrate_zone_floors.py` 后重启后端。迁移保留现有楼层；如旧区域跨多个楼层，脚本会停止并要求先拆分区域，不会擅自合并数据。当前本地数据库已完成迁移。

新增表单检查：`node tests/space_form_test.js`。

### 校区地图与区域坐标

车主端与管理端侧栏的「校区地图」使用自绘底图 `web/assets/jianhu-campus.svg`（`viewBox 0 0 1200 900`，高德浅色矢量风格，示意底图、非精确测绘）。底图四至与 `server/app.py` 中 `CAMPUS_MAP` 一致：经度 114.3398 ~ 114.3479、纬度 30.5112 ~ 30.5165（GCJ-02 近似值），经纬度按线性公式换算为图像像素：

```
x = (lng - 114.3398) / 0.0081 * 1200      y = (30.5165 - lat) / 0.0053 * 900
```

- **数据**：`parking_zone` 增加可空列 `lng`、`lat`（为空表示未定位）。A/B/C/D 四区已回填坐标与位置描述，C 区为地下车库（`floor_level < 0`），在地图上显示 `B1` 徽标与虚线圈。
- **新增停车场**：先在「区域管理」建区域，再在管理端「校区地图」点「地图点选」直接在图上点击落点，或「手动输入」经纬度；「清除」可移除地图位置。也可调用 `PUT /api/admin/zones/<zone_id>/coords`（`{"lng": 114.346, "lat": 30.512}`，两者同时为空则清除）。坐标写入由 `DEFINER` 存储过程 `sp_set_zone_coords` 完成，`park_app` 无需 `parking_zone` 的 `UPDATE` 权限。
- **查询**：`GET /api/map/zones`（`/admin/api/*`、`/owner/api/*` 自动镜像）返回底图配置、各区实时车位统计（来自 `v_space_summary`、费率区间）及换算后的像素坐标 `x/y`、`in_range`。
- **颜色规则**：空闲率 ≥50% 绿（充足）、20%–50% 黄（较少）、<20% 橙（紧张）、空闲为 0 红（已满）、无车位灰；点击标记可查看空闲车位号并直接预约，或跳到该区车位列表。
- **迁移**：已有数据库执行 `python server/migrate_zone_coords.py`（先备份 `backup/zone_coords_before_<时间>.json`，补列、创建存储过程、仅在区域尚无坐标且描述仍为旧默认文案时回填，不覆盖管理员手工调整过的坐标）；当前本地数据库已完成迁移。接口单测：`python -m unittest tests.map_api_test`。

### 智能推荐与一键预约

车主端 `/owner/` 登录后默认进入「智能推荐」页，不需要先翻找详细车位；系统按实时数据直接给出最佳推荐车位和最多 3 个备选方案，点「一键预约」确认车辆即可完成预约（所有新预约统一保留 30 分钟，不提供保留时长选项），待使用预约会以倒计时卡片展示（可立即入场或取消，取消后自动重新推荐）。只有想自己挑选时，才点「查看详细车位」进入按区域/楼层/类型筛选的「车位总览」，或到「校区地图」点选车位。

- **评分模型**（满分 100，只读计算、不改数据库）：`车型与设施匹配 40 + 历史偏好 20 + 余位充足度 25 + 价格 15`。
  - 车型匹配：新能源车停在充电位得 40 分；新能源车停在普通位得 15 分（该区有充电桩但当前无空闲充电位时 30 分）；燃油车停普通车位 40 分。燃油车不会推荐新能源专用位（与数据库触发器规则一致）。
  - 历史偏好：近 180 天本人预约（非待使用）与停车记录按区域占比计分。
  - 余位充足度：`0.6 × 空闲率 + 0.4 × min(空闲数/5, 1)` 折算为 25 分。
  - 价格：按候选区域中最低价做比例折算（`15 × 最低价 / 本区价`）。
  - 无障碍/VIP 车位不优先推荐；仅当普通空闲车位不足时按 VIP → 无障碍兜底，并在推荐理由中注明。
- **入口与状态**：`GET /api/recommendations`（`/admin/api/*`、`/owner/api/*` 自动镜像，需登录）。可选 `?vehicle_id=` 按本人名下指定车辆推荐，多车用户可在页面「按车辆推荐」下拉切换。返回 `recommendation`、`alternatives`、`profile`（车辆脱敏、历史摘要）、`pending`（待使用预约）、`active`（在停车辆）、`can_reserve` 与 `block_reason`（`pending` / `parking` / `no_vehicle` / `no_space`）。
- **业务约束**：同一用户已有待使用预约或正在停车时，页面展示锁定提示且不提供预约按钮；未绑定车辆时展示推荐预览并引导先绑定车辆；无合适空闲车位时给出空状态与进入详细车位的入口。真实预约仍走原有 `POST /api/reservations`（统一保留 30 分钟，`sp_reserve_space` 行锁 + 触发器校验），推荐接口本身不写库。
- **测试**：接口单测 `python -m unittest tests.recommendation_api_test`；界面端到端流程已覆盖默认推荐页、一键预约、待使用倒计时、进入详细车位、取消后恢复推荐、无车辆预览及正在停车锁定态。

### 当前界面与会话约定

- 管理员从 `/admin/` 登录，车主从 `/owner/` 登录；同一浏览器的每个标签页有独立会话，多个同角色账号也能同时在线。
- 车主登录后默认「智能推荐」直接选好车位；想自己挑选时再进入「车位总览」（按区域分组、按楼层筛选的网格）。登录页的车位示例不是实时业务统计，实际数量以登录后的数据为准。
- 所有操作提示使用居中确认弹窗；手机号和车牌通过眼睛按钮按权限显示或隐藏。
- 车位新增和编辑只提交数字序号及所属区域；楼层由区域统一确定，后端和存储过程均不接受车位独立覆盖楼层。
- 保留 `/api/` 和完整 `space_no` 参数仅用于旧命令行测试兼容，网页使用独立标签页凭证及 `space_sequence`。

历史数据库升级应按结构顺序运行 `migrate_layout.py`、`migrate_zone_codes.py`、`migrate_zone_floors.py`、`migrate_zone_coords.py`、`migrate_reservation_hold.py`，旧编号需规范化时再运行 `migrate_space_numbers.py`；先备份，按每个脚本的冲突提示处理。全新安装使用 `init_db.py`，不要用初始化覆盖正在使用的数据库。

### 预约入场时限

所有新预约统一保留30分钟，预约时只选择车辆，页面提示30分钟内入场。接口忽略旧的 `hold_minutes` 参数，数据库过程也固定使用30分钟；已存在预约的截止时间不追溯更改。已有数据库运行 `python server/migrate_reservation_hold.py` 后重启后端。
