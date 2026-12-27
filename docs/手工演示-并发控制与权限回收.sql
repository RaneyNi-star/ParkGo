-- =====================================================================
-- 智慧停车管理系统（ParkGo）· 手工演示脚本：并发控制 + 权限授权/回收
-- 用法：打开 两个 MySQL 客户端窗口（会话 A、会话 B），按注释顺序逐个执行语句，
--       建议用 root 或 park_dba 账号连接 parking_db（授权演示部分用对应低权限账号另开会话）。
--       也可在 MySQL Workbench 中开两个 Query Tab，选中一行按 Ctrl+Enter 执行。
-- 前置：已执行 python server/init_db.py 恢复演示数据（A01 为空闲车位）
-- =====================================================================

-- #####################################################################
-- 演示一：行锁（SELECT ... FOR UPDATE）—— 两个用户同时抢 A01，后者阻塞等待
-- #####################################################################

-- 【会话 A】开启事务并锁住 A01 这一行（拿到排他行锁）
START TRANSACTION;
SELECT space_id, space_no, status FROM parking_space WHERE space_id = 1 FOR UPDATE;   -- 返回 free，持锁

-- 【会话 B】再对同一行加锁 —— 此时 B 会阻塞（等待 A 提交/回滚），
--            超过 innodb_lock_wait_timeout（默认 50s）才会报 1205 Lock wait timeout
-- SELECT space_id, space_no, status FROM parking_space WHERE space_id = 1 FOR UPDATE;

-- 【会话 A】把车位改为已预约（模拟“预约成功”），然后提交释放锁
UPDATE parking_space SET status = 'reserved' WHERE space_id = 1;
COMMIT;

-- 回到【会话 B】：阻塞解除，B 拿到锁并读到的是“当前读”的最新结果 status = 'reserved'
--   -> 存储过程 sp_reserve_space 正是依据该状态判断“手慢了，该车位刚刚被预约或占用，请选择其他车位”
-- 演示结束把数据还原：
UPDATE parking_space SET status = 'free' WHERE space_id = 1;

-- #####################################################################
-- 演示二：隔离级别对比 —— REPEATABLE READ（默认） vs READ COMMITTED
-- #####################################################################

-- 【会话 A】（默认 REPEATABLE READ）
SET SESSION TRANSACTION ISOLATION LEVEL REPEATABLE READ;
START TRANSACTION;
SELECT COUNT(*) AS before_cnt FROM operation_log;          -- 例如 28

-- 【会话 B】插入一条新日志并提交
INSERT INTO operation_log (user_id, actor, action_type, detail)
VALUES (NULL, 'demo_iso', 'ISO_DEMO', 'RR 隔离级别演示');
COMMIT;

-- 【会话 A】仍在同一事务中再读 —— 结果仍为 28（快照读，可重复读，看不到 B 新提交的行）
SELECT COUNT(*) AS after_cnt_same_txn FROM operation_log;
COMMIT;
-- 【会话 A】提交后开启新事务再读 —— 结果为 29（新快照才能看到 B 的提交）
START TRANSACTION;
SELECT COUNT(*) AS after_commit_new_txn FROM operation_log;
COMMIT;

-- 【会话 A】切到 READ COMMITTED，重复实验：同一事务内第二次读就能看到 30
SET SESSION TRANSACTION ISOLATION LEVEL READ COMMITTED;
START TRANSACTION;
SELECT COUNT(*) AS rc_before FROM operation_log;           -- 29

-- 【会话 B】再插入一条并提交
INSERT INTO operation_log (user_id, actor, action_type, detail)
VALUES (NULL, 'demo_iso', 'ISO_DEMO', 'RC 隔离级别演示');
COMMIT;

-- 【会话 A】同一事务内再读 —— 结果变为 30（不可重复读）
SELECT COUNT(*) AS rc_after FROM operation_log;
COMMIT;
SET SESSION TRANSACTION ISOLATION LEVEL REPEATABLE READ;   -- 还原会话默认

-- 清理演示日志
DELETE FROM operation_log WHERE actor = 'demo_iso';

-- 【思考】本系统把“先读后写”的关键业务（预约、占用、取消、离场）都放在存储过程中，
--         用 SELECT ... FOR UPDATE 当前读把并发写入串行化，因此在默认的可重复读级别下
--         也不会出现“两个事务都读到车位空闲进而双预约”的幻读/超卖。

-- #####################################################################
-- 演示三：乐观锁（version 字段）—— 后提交者更新 0 行，应用层返回 409 冲突
-- #####################################################################

-- 查看 A01 当前版本号（记作 v，假设为 v0）
SELECT space_id, space_no, hourly_rate, version FROM parking_space WHERE space_id = 1;

-- 【会话 A】带版本号更新费率：影响行数 = 1
UPDATE parking_space SET hourly_rate = 6.00, version = version + 1
 WHERE space_id = 1 AND version = 0;

-- 【会话 B】仍用旧版本号 0 更新：影响行数 = 0（说明数据已被别人改过）
UPDATE parking_space SET hourly_rate = 7.00, version = version + 1
 WHERE space_id = 1 AND version = 0;

-- 应用层的对应实现：sp_update_space(..., p_version, OUT p_new_version, p_code, p_msg)
--   p_code = 2 -> server/app.py 返回 HTTP 409 {"ok":false,"message":"数据已被其他管理员修改，请刷新后重试"}
-- 手工查看当前最新值：version 已变为 1、hourly_rate 为 6.00
SELECT space_id, hourly_rate, version FROM parking_space WHERE space_id = 1;
-- 还原演示修改：
UPDATE parking_space SET hourly_rate = 5.00, version = version + 1 WHERE space_id = 1;

-- #####################################################################
-- 演示四：授权（GRANT）与回收（REVOKE）—— 越权被 MySQL 1142 拒绝
-- #####################################################################
-- 下面用命令行分别以不同账号登录后执行：
--   mysql -h 127.0.0.1 -P 3306 -u park_app      -pApp@2026  parking_db
--   mysql -h 127.0.0.1 -P 3306 -u park_ops      -pOps@2026  parking_db
--   mysql -h 127.0.0.1 -P 3306 -u park_readonly -pRead@2026 parking_db
--   mysql -h 127.0.0.1 -P 3306 -u park_auditor  -pAudit@2026 parking_db

-- ① 查看授权情况（root 账号执行）
SHOW GRANTS FOR 'park_app'@'localhost';
SHOW GRANTS FOR 'park_ops'@'localhost';
SHOW GRANTS FOR 'park_readonly'@'localhost';
SHOW GRANTS FOR 'park_auditor'@'localhost';
SELECT * FROM mysql.role_edges;

-- ② park_app（应用账号）：只能读 + 调存储过程；直接改核心业务表会被拒绝
--    UPDATE parking_space SET status = 'maintenance' WHERE space_id = 1;
--    -> ERROR 1142 (42000): UPDATE command denied to user 'park_app'@'localhost' for table 'parking_space'
--    但调用存储过程可以正常完成预约（存储过程以定义者权限执行）：
--    演示数据中 user2 李娜的 user_id = 3，名下车辆 vehicle_id = 3（鄂A88888，普通车），A01 为 normal 空闲车位
CALL sp_reserve_space(3, 1, 3, 30, @res_id, @code, @msg);   -- user2 预约 A01 保留 30 分钟，预期 @code = 0
SELECT @res_id AS res_id, @code AS code, @msg AS msg;
-- 取消该演示预约（需在同一个 MySQL 会话中执行，@res_id 是会话变量；也可直接把 @res_id 换成上一步返回的数字）：
-- CALL sp_cancel_reservation(@res_id, 3, @code, @msg); SELECT @code, @msg;

-- ③ park_ops（运营账号）：之前已 REVOKE DELETE ON operation_log，删除审计日志被拒绝
--    DELETE FROM operation_log WHERE log_id = 1;
--    -> ERROR 1142 (42000): DELETE command denied to user 'park_ops'@'localhost' for table 'operation_log'
--    park_ops 可以新增/修改车辆，但不能删除车辆（DELETE 权限已被回收）：
--    DELETE FROM vehicle WHERE vehicle_id = 1;
--    -> ERROR 1142 (42000): DELETE command denied to user 'park_ops'@'localhost' for table 'vehicle'

-- ④ park_readonly（只读账号）：只能 SELECT，任何写操作都会 1142
--    INSERT INTO parking_zone(zone_name, location_desc) VALUES ('F区', '测试');
--    -> ERROR 1142 (42000): INSERT command denied to user 'park_readonly'@'localhost' for table 'parking_zone'

-- ⑤ park_auditor（审计账号）：只能看 operation_log，读车位表都会被拒绝
SELECT COUNT(*) AS log_cnt FROM operation_log;                -- 正常
--    SELECT COUNT(*) FROM parking_space;
--    -> ERROR 1142 (42000): SELECT command denied to user 'park_auditor'@'localhost' for table 'parking_space'

-- ⑥ 回收权限演示（root 账号执行）
--    REVOKE SELECT ON parking_db.* FROM 'park_readonly'@'localhost';   -- 回收后 park_readonly 连查询都会失败
--    SHOW GRANTS FOR 'park_readonly'@'localhost';
--    -- 再次授权（恢复）
--    GRANT SELECT ON parking_db.* TO 'park_readonly'@'localhost';

-- ⑦ 应用账号的权限边界：所有业务写操作只能经存储过程，因此即使应用被注入也无法直接改表
--    SHOW GRANTS FOR 'park_app'@'localhost' 中应只有：SELECT 全部、vehicle 的 INSERT/UPDATE、
--    sys_user 的 UPDATE、以及 EXECUTE 全部存储过程。