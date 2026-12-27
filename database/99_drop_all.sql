-- =====================================================================
-- 智慧停车管理系统（ParkGo）· 99 清理脚本（危险：会删除整个数据库和账号）
-- 仅在想彻底重装时使用：mysql -u root -p < 99_drop_all.sql
-- =====================================================================
DROP DATABASE IF EXISTS parking_db;
DROP USER IF EXISTS
    'park_app'@'localhost', 'park_app'@'127.0.0.1',
    'park_ops'@'localhost',
    'park_readonly'@'localhost',
    'park_auditor'@'localhost',
    'park_dba'@'localhost';
DROP ROLE IF EXISTS 'role_app', 'role_readonly', 'role_auditor';