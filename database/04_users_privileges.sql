-- =====================================================================
-- 智慧停车管理系统（ParkGo）· 04 数据库用户、角色、授权与回收
-- 设计原则：最小权限 + 角色复用
--   · park_app      应用后台连接账号：只读全部表 + 只写 vehicle/sys_user + EXECUTE 存储过程
--                   （不能直接改车位/预约/停车记录/日志，所有业务写操作必须经存储过程）
--   · park_ops      运营账号：可维护车辆/区域/日志（授权后再回收“删除日志”权限作演示）
--   · park_readonly 报表只读账号：仅能查询脱敏视图，看不到明细表中的明文手机号与车牌
--   · park_auditor  审计账号：只能查看 operation_log
--   · park_dba      数据库管理员账号：用于备份、DDL 维护（带 GRANT OPTION）
-- 脱敏策略：明细表保留原始手机号/车牌用于本人编辑与业务写入；
--           v_active_parking / v_space_status 等共享视图与 v_*_masked 视图输出掩码值。
-- 演示密码仅用于课程作业，生产环境请使用强密码并妥善保管
-- =====================================================================

USE parking_db;

-- ---------- 0. 清理旧账号与角色（可重复执行） ----------
DROP USER IF EXISTS
    'park_app'@'localhost', 'park_app'@'127.0.0.1',
    'park_ops'@'localhost',
    'park_readonly'@'localhost',
    'park_auditor'@'localhost',
    'park_dba'@'localhost';
DROP ROLE IF EXISTS 'role_app', 'role_readonly', 'role_auditor';

-- ---------- 1. 创建角色并授权 ----------
CREATE ROLE 'role_app', 'role_readonly', 'role_auditor';

-- 角色 role_app：应用读写角色（最小权限）
GRANT SELECT ON parking_db.* TO 'role_app';                       -- 查询全部表、视图
GRANT INSERT, UPDATE ON parking_db.vehicle TO 'role_app';          -- 车辆：新增 / 修改（删除走存储过程）
GRANT UPDATE ON parking_db.sys_user TO 'role_app';                 -- 用户：管理员改状态/角色/信用分/重置密码
GRANT EXECUTE ON parking_db.* TO 'role_app';                       -- 执行全部存储过程（业务写操作入口）

-- 角色 role_readonly：只读角色（可给报表工具、老师检查使用；仅脱敏视图，禁止读明文明细）
GRANT SELECT ON parking_db.v_space_summary TO 'role_readonly';
GRANT SELECT ON parking_db.v_daily_revenue TO 'role_readonly';
GRANT SELECT ON parking_db.v_active_parking TO 'role_readonly';
GRANT SELECT ON parking_db.v_space_status TO 'role_readonly';
GRANT SELECT ON parking_db.v_user_masked TO 'role_readonly';
GRANT SELECT ON parking_db.v_reservation_masked TO 'role_readonly';
GRANT SELECT ON parking_db.v_parking_record_masked TO 'role_readonly';

-- 角色 role_auditor：审计角色（只能看操作日志表）
GRANT SELECT ON parking_db.operation_log TO 'role_auditor';

-- ---------- 2. 创建用户并分配角色 ----------
CREATE USER 'park_app'@'localhost' IDENTIFIED BY 'App@2026';
CREATE USER 'park_app'@'127.0.0.1' IDENTIFIED BY 'App@2026';
CREATE USER 'park_ops'@'localhost' IDENTIFIED BY 'Ops@2026';
CREATE USER 'park_readonly'@'localhost' IDENTIFIED BY 'Read@2026';
CREATE USER 'park_auditor'@'localhost' IDENTIFIED BY 'Audit@2026';
CREATE USER 'park_dba'@'localhost' IDENTIFIED BY 'Dba@2026';

GRANT 'role_app'      TO 'park_app'@'localhost', 'park_app'@'127.0.0.1';
GRANT 'role_readonly' TO 'park_readonly'@'localhost';
GRANT 'role_auditor'  TO 'park_auditor'@'localhost';
SET DEFAULT ROLE ALL TO 'park_app'@'localhost', 'park_app'@'127.0.0.1',
                        'park_readonly'@'localhost', 'park_auditor'@'localhost';

-- ---------- 3. 直接授权（运营账号 park_ops） ----------
GRANT SELECT ON parking_db.v_space_summary TO 'park_ops'@'localhost';
GRANT SELECT ON parking_db.v_daily_revenue TO 'park_ops'@'localhost';
GRANT SELECT ON parking_db.v_active_parking TO 'park_ops'@'localhost';
GRANT SELECT ON parking_db.v_space_status TO 'park_ops'@'localhost';
GRANT SELECT ON parking_db.v_user_masked TO 'park_ops'@'localhost';
GRANT SELECT ON parking_db.v_reservation_masked TO 'park_ops'@'localhost';
GRANT SELECT ON parking_db.v_parking_record_masked TO 'park_ops'@'localhost';
GRANT INSERT, UPDATE, DELETE ON parking_db.vehicle       TO 'park_ops'@'localhost';
GRANT INSERT, UPDATE, DELETE ON parking_db.parking_zone  TO 'park_ops'@'localhost';
GRANT INSERT, UPDATE, DELETE ON parking_db.operation_log TO 'park_ops'@'localhost';

-- ---------- 4. 权限回收（REVOKE）演示 ----------
-- 运营账号不允许删除审计日志（日志只增不删），也不允许改动车位核心数据
REVOKE DELETE ON parking_db.operation_log FROM 'park_ops'@'localhost';
REVOKE INSERT, UPDATE, DELETE ON parking_db.vehicle      FROM 'park_ops'@'localhost';
-- 回收后再单独授予：只允许运营维护车辆，但不能删除车辆
GRANT INSERT, UPDATE ON parking_db.vehicle TO 'park_ops'@'localhost';

-- ---------- 5. 数据库管理员账号（备份 / DDL 维护用） ----------
GRANT ALL PRIVILEGES ON parking_db.* TO 'park_dba'@'localhost' WITH GRANT OPTION;

-- ---------- 6. 查看授权结果 ----------
SHOW GRANTS FOR 'park_app'@'localhost';
SHOW GRANTS FOR 'park_ops'@'localhost';
SHOW GRANTS FOR 'park_readonly'@'localhost';
SHOW GRANTS FOR 'park_auditor'@'localhost';
SHOW GRANTS FOR 'park_dba'@'localhost';