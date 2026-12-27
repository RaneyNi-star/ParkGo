-- =====================================================================
-- 智慧停车管理系统（ParkGo）· 03 初始化演示数据
-- 执行前请确保 01_schema.sql、02_procedures_triggers_events.sql 已执行
-- 演示账号（明文密码均为 123456，库中仅保存 SHA-256 加盐摘要）：
--   admin / 123456   系统管理员
--   user1 / 123456   张伟（车主，名下有 2 辆车，有 1 条待使用预约）
--   user2 / 123456   李娜（车主）
--   user3 / 123456   王强（车主，当前正在 B03 车位停车）
--   user4 / 123456   赵敏（车主）
--   user5 / 123456   陈晨（车主，有一条超时未入场预约，信用分已扣）
--   user6 / 123456   刘洋（车主）
-- 注意：插入停车记录/预约的 INSERT 语句只写 VALUES(变量)，
--       避免 INSERT ... SELECT 读取 parking_space 时触发器再更新同一张表（MySQL 1442 限制）
-- =====================================================================

USE parking_db;
SET NAMES utf8mb4;

-- ---------------------------------------------------------------------
-- 1. 用户（salt 固定为 park2026，password_hash = SHA2(CONCAT(salt, 明文), 256)）
-- ---------------------------------------------------------------------
INSERT INTO sys_user (username, password_hash, salt, real_name, phone, role, credit_score, status) VALUES
('admin', SHA2(CONCAT('park2026', '123456'), 256), 'park2026', '系统管理员', '13800000000', 'admin', 100, 1),
('user1', SHA2(CONCAT('park2026', '123456'), 256), 'park2026', '张伟',       '13811110001', 'owner', 100, 1),
('user2', SHA2(CONCAT('park2026', '123456'), 256), 'park2026', '李娜',       '13811110002', 'owner', 100, 1),
('user3', SHA2(CONCAT('park2026', '123456'), 256), 'park2026', '王强',       '13811110003', 'owner', 100, 1),
('user4', SHA2(CONCAT('park2026', '123456'), 256), 'park2026', '赵敏',       '13811110004', 'owner', 100, 1),
('user5', SHA2(CONCAT('park2026', '123456'), 256), 'park2026', '陈晨',       '13811110005', 'owner', 100, 1),
('user6', SHA2(CONCAT('park2026', '123456'), 256), 'park2026', '刘洋',       '13811110006', 'owner', 100, 1);

-- ---------------------------------------------------------------------
-- 2. 停车区域
-- ---------------------------------------------------------------------
INSERT INTO parking_zone (zone_name, location_desc) VALUES
('A区·东门地面停车场', '东门入口旁，近第一教学楼'),
('B区·新能源充电专区', '西门南侧，配 10 个充电桩'),
('C区·地下车库',       '图书馆地下负一层'),
('D区·临时停车区',     '南门访客通道旁');

UPDATE parking_zone SET zone_code=LEFT(zone_name,1), floor_level=CASE WHEN zone_name='C区·地下车库' THEN -1 ELSE 0 END;

-- 鉴湖校区（南湖校区北院）示意坐标：lng/lat 为 GCJ-02 近似值，落点见 web/assets/jianhu-campus.svg
UPDATE parking_zone SET lng=114.3458750, lat=30.5132910, location_desc='工大路东门（2号门）内南侧，北教三东侧' WHERE zone_name='A区·东门地面停车场';
UPDATE parking_zone SET lng=114.3421630, lat=30.5132910, location_desc='洪兴巷西门南侧，北舍宿舍区北侧，配10个充电桩' WHERE zone_name='B区·新能源充电专区';
UPDATE parking_zone SET lng=114.3441200, lat=30.5133790, location_desc='爱特楼（原鉴主楼）地下负一层' WHERE zone_name='C区·地下车库';
UPDATE parking_zone SET lng=114.3443360, lat=30.5119540, location_desc='雄楚大道南门（鉴湖大门）访客通道旁' WHERE zone_name='D区·临时停车区';

-- ---------------------------------------------------------------------
-- 3. 车位（共 40 个）
-- ---------------------------------------------------------------------
SET @zA = (SELECT zone_id FROM parking_zone WHERE zone_name = 'A区·东门地面停车场');
SET @zB = (SELECT zone_id FROM parking_zone WHERE zone_name = 'B区·新能源充电专区');
SET @zC = (SELECT zone_id FROM parking_zone WHERE zone_name = 'C区·地下车库');
SET @zD = (SELECT zone_id FROM parking_zone WHERE zone_name = 'D区·临时停车区');

-- A 区：普通车位 15 个，5.00 元/小时
INSERT INTO parking_space (zone_id, space_no, space_type, hourly_rate) VALUES
(@zA, 'A01', 'normal', 5.00), (@zA, 'A02', 'normal', 5.00), (@zA, 'A03', 'normal', 5.00),
(@zA, 'A04', 'normal', 5.00), (@zA, 'A05', 'normal', 5.00), (@zA, 'A06', 'normal', 5.00),
(@zA, 'A07', 'normal', 5.00), (@zA, 'A08', 'normal', 5.00), (@zA, 'A09', 'normal', 5.00),
(@zA, 'A10', 'normal', 5.00), (@zA, 'A11', 'normal', 5.00), (@zA, 'A12', 'normal', 5.00),
(@zA, 'A13', 'normal', 5.00), (@zA, 'A14', 'normal', 5.00), (@zA, 'A15', 'normal', 5.00);

-- B 区：新能源车位 10 个，4.00 元/小时
INSERT INTO parking_space (zone_id, space_no, space_type, hourly_rate) VALUES
(@zB, 'B01', 'new_energy', 4.00), (@zB, 'B02', 'new_energy', 4.00), (@zB, 'B03', 'new_energy', 4.00),
(@zB, 'B04', 'new_energy', 4.00), (@zB, 'B05', 'new_energy', 4.00), (@zB, 'B06', 'new_energy', 4.00),
(@zB, 'B07', 'new_energy', 4.00), (@zB, 'B08', 'new_energy', 4.00), (@zB, 'B09', 'new_energy', 4.00),
(@zB, 'B10', 'new_energy', 4.00);

-- C 区：无障碍 2 个 + 普通 7 个 + VIP 3 个
INSERT INTO parking_space (zone_id, space_no, space_type, hourly_rate) VALUES
(@zC, 'C01', 'accessible', 4.50), (@zC, 'C02', 'accessible', 4.50),
(@zC, 'C03', 'normal',     4.50), (@zC, 'C04', 'normal',     4.50),
(@zC, 'C05', 'normal',     4.50), (@zC, 'C06', 'normal',     4.50),
(@zC, 'C07', 'normal',     4.50), (@zC, 'C08', 'normal',     4.50), (@zC, 'C09', 'normal', 4.50),
(@zC, 'C10', 'vip',        8.00), (@zC, 'C11', 'vip',        8.00), (@zC, 'C12', 'vip',    8.00);

-- D 区：D01 初始为维护状态，方便演示
INSERT INTO parking_space (zone_id, space_no, space_type, hourly_rate, status) VALUES
(@zD, 'D01', 'normal', 5.00, 'maintenance'),
(@zD, 'D02', 'normal', 5.00, 'free'),
(@zD, 'D03', 'normal', 5.00, 'free');

-- 已有演示 C 区位于图书馆地下一层。
UPDATE parking_space SET floor_level = -1 WHERE zone_id = @zC;

-- ---------------------------------------------------------------------
-- 4. 车辆
-- ---------------------------------------------------------------------
SET @u1 = (SELECT user_id FROM sys_user WHERE username = 'user1');
SET @u2 = (SELECT user_id FROM sys_user WHERE username = 'user2');
SET @u3 = (SELECT user_id FROM sys_user WHERE username = 'user3');
SET @u4 = (SELECT user_id FROM sys_user WHERE username = 'user4');
SET @u5 = (SELECT user_id FROM sys_user WHERE username = 'user5');
SET @u6 = (SELECT user_id FROM sys_user WHERE username = 'user6');

INSERT INTO vehicle (user_id, plate_no, vehicle_type, brand, color) VALUES
(@u1, '鄂A12345',  'normal',     '比亚迪汉 DM-i', '黑色'),
(@u1, '鄂AD12345', 'new_energy', '特斯拉 Model 3', '白色'),
(@u2, '鄂A88888',  'normal',     '宝马 3 系',      '白色'),
(@u3, '鄂AD66666', 'new_energy', '小鹏 P7',        '银色'),
(@u4, '鄂A66666',  'normal',     '奥迪 A4L',       '灰色'),
(@u5, '鄂A54321',  'normal',     '大众迈腾',       '蓝色'),
(@u6, '鄂A90123',  'normal',     '本田雅阁',       '黑色');

SET @v1a = (SELECT vehicle_id FROM vehicle WHERE plate_no = '鄂A12345');
SET @v1b = (SELECT vehicle_id FROM vehicle WHERE plate_no = '鄂AD12345');
SET @v2  = (SELECT vehicle_id FROM vehicle WHERE plate_no = '鄂A88888');
SET @v3  = (SELECT vehicle_id FROM vehicle WHERE plate_no = '鄂AD66666');
SET @v4  = (SELECT vehicle_id FROM vehicle WHERE plate_no = '鄂A66666');
SET @v5  = (SELECT vehicle_id FROM vehicle WHERE plate_no = '鄂A54321');
SET @v6  = (SELECT vehicle_id FROM vehicle WHERE plate_no = '鄂A90123');

SET @sA03 = (SELECT space_id FROM parking_space WHERE space_no = 'A03');
SET @sA05 = (SELECT space_id FROM parking_space WHERE space_no = 'A05');
SET @sA06 = (SELECT space_id FROM parking_space WHERE space_no = 'A06');
SET @sA08 = (SELECT space_id FROM parking_space WHERE space_no = 'A08');
SET @sA10 = (SELECT space_id FROM parking_space WHERE space_no = 'A10');
SET @sB03 = (SELECT space_id FROM parking_space WHERE space_no = 'B03');
SET @sC03 = (SELECT space_id FROM parking_space WHERE space_no = 'C03');
SET @sC05 = (SELECT space_id FROM parking_space WHERE space_no = 'C05');

-- ---------------------------------------------------------------------
-- 5. 历史停车记录（模拟“入场 -> 离场”，费用由 BEFORE UPDATE 触发器自动计算）
--    以下 INSERT 只引用变量，避免读取 parking_space 与触发器更新冲突
-- ---------------------------------------------------------------------
-- 5.1 李娜：昨天在 C03 停车 200 分钟 -> 4.50 * CEIL((200-15)/60) = 18.00 元
INSERT INTO parking_record (user_id, space_id, vehicle_id, plate_no, entry_time, status)
VALUES (@u2, @sC03, @v2, '', NOW() - INTERVAL 1 DAY - INTERVAL 200 MINUTE, 'parking');
SET @rid = LAST_INSERT_ID();
UPDATE parking_record SET status = 'finished', exit_time = NOW() - INTERVAL 1 DAY, pay_status = 'paid' WHERE record_id = @rid;

-- 5.2 赵敏：今天在 A06 停车 180 分钟 -> 5.00 * CEIL((180-15)/60) = 15.00 元
INSERT INTO parking_record (user_id, space_id, vehicle_id, plate_no, entry_time, status)
VALUES (@u4, @sA06, @v4, '', NOW() - INTERVAL 5 HOUR, 'parking');
SET @rid = LAST_INSERT_ID();
UPDATE parking_record SET status = 'finished', exit_time = NOW() - INTERVAL 2 HOUR, pay_status = 'paid' WHERE record_id = @rid;

-- 5.3 陈晨：2 天前在 A08 停车 50 分钟 -> 5.00 * CEIL((50-15)/60) = 5.00 元
INSERT INTO parking_record (user_id, space_id, vehicle_id, plate_no, entry_time, status)
VALUES (@u5, @sA08, @v5, '', NOW() - INTERVAL 2 DAY - INTERVAL 50 MINUTE, 'parking');
SET @rid = LAST_INSERT_ID();
UPDATE parking_record SET status = 'finished', exit_time = NOW() - INTERVAL 2 DAY, pay_status = 'paid' WHERE record_id = @rid;

-- 5.4 刘洋：3 天前在 C05 停车 20 分钟 -> 4.50 * CEIL((20-15)/60) = 4.50 元
INSERT INTO parking_record (user_id, space_id, vehicle_id, plate_no, entry_time, status)
VALUES (@u6, @sC05, @v6, '', NOW() - INTERVAL 3 DAY - INTERVAL 20 MINUTE, 'parking');
SET @rid = LAST_INSERT_ID();
UPDATE parking_record SET status = 'finished', exit_time = NOW() - INTERVAL 3 DAY, pay_status = 'paid' WHERE record_id = @rid;

-- 5.5 张伟：昨天在 A03 停车 10 分钟（15 分钟内免费）-> 0.00 元
INSERT INTO parking_record (user_id, space_id, vehicle_id, plate_no, entry_time, status)
VALUES (@u1, @sA03, @v1a, '', NOW() - INTERVAL 1 DAY - INTERVAL 40 MINUTE, 'parking');
SET @rid = LAST_INSERT_ID();
UPDATE parking_record SET status = 'finished', exit_time = NOW() - INTERVAL 1 DAY - INTERVAL 30 MINUTE, pay_status = 'paid' WHERE record_id = @rid;

-- ---------------------------------------------------------------------
-- 6. 正在进行中的停车：王强 驾驶 鄂AD66666 停在 B03（已停约 125 分钟）
-- ---------------------------------------------------------------------
INSERT INTO parking_record (user_id, space_id, vehicle_id, plate_no, entry_time, status)
VALUES (@u3, @sB03, @v3, '', NOW() - INTERVAL 125 MINUTE, 'parking');

-- ---------------------------------------------------------------------
-- 7. 待使用的预约：张伟 预约 A05（保留 45 分钟）
-- ---------------------------------------------------------------------
INSERT INTO reservation (user_id, space_id, vehicle_id, plate_no, start_time, expire_time, status)
VALUES (@u1, @sA05, @v1a, '', NOW(), NOW() + INTERVAL 45 MINUTE, 'pending');

-- ---------------------------------------------------------------------
-- 8. 演示“超时预约自动过期”：陈晨 预约 A10 但已超时 10 分钟，
--    立即调用一次过期处理过程 -> 预约变为 expired，A10 释放，信用分 100 -> 95
-- ---------------------------------------------------------------------
-- 注意：触发器禁止直接插入已过期的预约，所以先按“未过期”插入，
--       再把它改到 10 分钟前截止（仅初始化脚本模拟历史数据时使用），最后调用过期处理过程
INSERT INTO reservation (user_id, space_id, vehicle_id, plate_no, start_time, expire_time, status)
VALUES (@u5, @sA10, @v5, '', NOW() - INTERVAL 40 MINUTE, NOW() + INTERVAL 1 MINUTE, 'pending');
SET @exp_res = LAST_INSERT_ID();
UPDATE reservation SET expire_time = NOW() - INTERVAL 10 MINUTE WHERE res_id = @exp_res;

CALL sp_expire_reservations(@expired_cnt);
SELECT CONCAT('初始化完成：已处理超时预约 ', @expired_cnt, ' 条') AS init_result;