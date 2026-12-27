-- =====================================================================
-- 智慧停车管理系统（ParkGo）· 02 触发器 / 存储过程 / 定时事件
-- 说明：
--   1) 所有业务写操作（预约、取消、占用、离场、车位维护等）都封装在存储过程里，
--      存储过程内部使用“行锁(SELECT ... FOR UPDATE) + 事务”保证并发安全；
--   2) 车位状态流转、费用计算、信用分扣减、审计日志全部由触发器自动完成，
--      应用程序无法绕过业务规则直接篡改数据；
--   3) 存储过程均以 SQL SECURITY DEFINER 方式定义（定义者为 root），
--      应用账号 park_app 只需 EXECUTE 权限即可完成全部业务操作（最小权限原则）。
-- =====================================================================

USE parking_db;
SET NAMES utf8mb4;

DROP EVENT     IF EXISTS ev_expire_reservations;
DROP TRIGGER   IF EXISTS trg_user_before_insert;
DROP TRIGGER   IF EXISTS trg_vehicle_before_insert;
DROP TRIGGER   IF EXISTS trg_vehicle_before_update;
DROP TRIGGER   IF EXISTS trg_reservation_before_insert;
DROP TRIGGER   IF EXISTS trg_reservation_after_insert;
DROP TRIGGER   IF EXISTS trg_reservation_after_update;
DROP TRIGGER   IF EXISTS trg_record_before_insert;
DROP TRIGGER   IF EXISTS trg_record_after_insert;
DROP TRIGGER   IF EXISTS trg_record_before_update;
DROP TRIGGER   IF EXISTS trg_record_after_update;
DROP TRIGGER   IF EXISTS trg_space_before_update;
DROP TRIGGER   IF EXISTS trg_space_after_update;
DROP PROCEDURE IF EXISTS sp_register_user;
DROP PROCEDURE IF EXISTS sp_get_free_spaces;
DROP PROCEDURE IF EXISTS sp_reserve_space;
DROP PROCEDURE IF EXISTS sp_cancel_reservation;
DROP PROCEDURE IF EXISTS sp_occupy_space;
DROP PROCEDURE IF EXISTS sp_exit_parking;
DROP PROCEDURE IF EXISTS sp_expire_reservations;
DROP PROCEDURE IF EXISTS sp_delete_vehicle;
DROP PROCEDURE IF EXISTS sp_create_zone;
DROP PROCEDURE IF EXISTS sp_update_zone;
DROP PROCEDURE IF EXISTS sp_delete_zone;
DROP PROCEDURE IF EXISTS sp_set_zone_coords;
DROP PROCEDURE IF EXISTS sp_create_space;
DROP PROCEDURE IF EXISTS sp_update_space;
DROP PROCEDURE IF EXISTS sp_delete_space;
DROP PROCEDURE IF EXISTS sp_daily_revenue;
DROP PROCEDURE IF EXISTS sp_user_spending;

DELIMITER $$

-- #####################################################################
-- 一、触发器（TRIGGER）
-- #####################################################################

-- ---------------------------------------------------------------------
-- 1) 用户注册前置校验：规整用户名、校验手机号格式
-- ---------------------------------------------------------------------
CREATE TRIGGER trg_user_before_insert
BEFORE INSERT ON sys_user FOR EACH ROW
BEGIN
    SET NEW.username = TRIM(NEW.username);
    SET NEW.phone    = REGEXP_REPLACE(TRIM(NEW.phone), '[^0-9]', '');
    IF NEW.phone NOT REGEXP '^1[3-9][0-9]{9}$' THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = '手机号格式不正确（应为11位大陆手机号）';
    END IF;
    IF NEW.credit_score IS NULL THEN
        SET NEW.credit_score = 100;
    END IF;
END$$

-- ---------------------------------------------------------------------
-- 2) 车辆新增/修改：车牌号统一大写并校验格式
-- ---------------------------------------------------------------------
CREATE TRIGGER trg_vehicle_before_insert
BEFORE INSERT ON vehicle FOR EACH ROW
BEGIN
    SET NEW.plate_no = UPPER(TRIM(NEW.plate_no));
    IF NEW.plate_no NOT REGEXP '^[京津沪渝冀豫云辽黑湘皖鲁新苏浙赣鄂桂甘晋蒙陕吉闽贵粤青藏川宁琼][A-Z][A-Z0-9]{5,6}$' THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = '车牌号格式不正确（示例：鄂A12345 或 鄂AD12345）';
    END IF;
END$$

CREATE TRIGGER trg_vehicle_before_update
BEFORE UPDATE ON vehicle FOR EACH ROW
BEGIN
    SET NEW.plate_no = UPPER(TRIM(NEW.plate_no));
    IF NEW.plate_no NOT REGEXP '^[京津沪渝冀豫云辽黑湘皖鲁新苏浙赣鄂桂甘晋蒙陕吉闽贵粤青藏川宁琼][A-Z][A-Z0-9]{5,6}$' THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = '车牌号格式不正确（示例：鄂A12345 或 鄂AD12345）';
    END IF;
END$$

-- ---------------------------------------------------------------------
-- 3) 预约：插入前完整校验业务规则（INSERT 触发器）
-- ---------------------------------------------------------------------
CREATE TRIGGER trg_reservation_before_insert
BEFORE INSERT ON reservation FOR EACH ROW
BEGIN
    DECLARE v_user_status  TINYINT;
    DECLARE v_space_status VARCHAR(20);
    DECLARE v_space_type   VARCHAR(20);
    DECLARE v_owner        INT UNSIGNED;
    DECLARE v_vehicle_type VARCHAR(20);
    DECLARE v_plate        VARCHAR(10);
    DECLARE v_cnt          INT;

    IF NEW.start_time IS NULL THEN
        SET NEW.start_time = NOW();
    END IF;
    IF NEW.expire_time <= NEW.start_time THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = '预约截止时间必须晚于开始时间';
    END IF;
    IF NEW.expire_time <= NOW() THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = '预约截止时间必须晚于当前时间';
    END IF;

    -- 用户必须存在且状态正常
    SELECT status INTO v_user_status FROM sys_user WHERE user_id = NEW.user_id;
    IF v_user_status IS NULL THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = '用户不存在';
    ELSEIF v_user_status <> 1 THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = '账号已被禁用，无法预约';
    END IF;

    -- 车位必须存在、空闲、非维护
    SELECT status, space_type INTO v_space_status, v_space_type
      FROM parking_space WHERE space_id = NEW.space_id;
    IF v_space_status IS NULL THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = '车位不存在';
    ELSEIF v_space_status = 'maintenance' THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = '该车位正在维护中，暂不可预约';
    ELSEIF v_space_status <> 'free' THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = '该车位已被预约或占用，请选择其他车位';
    END IF;

    -- 车辆必须存在且属于当前用户
    SELECT user_id, vehicle_type, plate_no INTO v_owner, v_vehicle_type, v_plate
      FROM vehicle WHERE vehicle_id = NEW.vehicle_id;
    IF v_owner IS NULL THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = '车辆不存在';
    ELSEIF v_owner <> NEW.user_id THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = '只能使用本人名下的车辆预约';
    END IF;

    -- 新能源专用车位只允许新能源车
    IF v_space_type = 'new_energy' AND v_vehicle_type <> 'new_energy' THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = '新能源专用车位仅限新能源车辆预约';
    END IF;

    -- 同一用户同时只能有一个“待使用”的预约
    SELECT COUNT(*) INTO v_cnt FROM reservation
     WHERE user_id = NEW.user_id AND status = 'pending';
    IF v_cnt > 0 THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = '您已有待使用的预约，请先取消或完成入场';
    END IF;

    -- 正在停车的用户不能再预约
    SELECT COUNT(*) INTO v_cnt FROM parking_record
     WHERE user_id = NEW.user_id AND status = 'parking';
    IF v_cnt > 0 THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = '您有正在停车的记录，请先离场再预约';
    END IF;

    SET NEW.plate_no = v_plate;
    SET NEW.status   = 'pending';
END$$

-- ---------------------------------------------------------------------
-- 4) 预约：插入成功后自动把车位改为“已预约”并写日志
-- ---------------------------------------------------------------------
CREATE TRIGGER trg_reservation_after_insert
AFTER INSERT ON reservation FOR EACH ROW
BEGIN
    UPDATE parking_space
       SET status = 'reserved', version = version + 1
     WHERE space_id = NEW.space_id AND status = 'free';

    INSERT INTO operation_log(user_id, actor, action_type, detail)
    VALUES (NEW.user_id, CURRENT_USER(), 'RESERVE',
            CONCAT('预约成功：预约单号 ', NEW.res_id, '，车位 #', NEW.space_id,
                   '，保留至 ', DATE_FORMAT(NEW.expire_time, '%Y-%m-%d %H:%i:%s')));
END$$

-- ---------------------------------------------------------------------
-- 5) 预约：状态变更后的联动（取消/过期释放车位，过期扣信用分）
-- ---------------------------------------------------------------------
CREATE TRIGGER trg_reservation_after_update
AFTER UPDATE ON reservation FOR EACH ROW
BEGIN
    IF OLD.status = 'pending' THEN
        IF NEW.status = 'cancelled' THEN
            UPDATE parking_space
               SET status = 'free', version = version + 1
             WHERE space_id = OLD.space_id AND status = 'reserved';

            INSERT INTO operation_log(user_id, actor, action_type, detail)
            VALUES (NEW.user_id, CURRENT_USER(), 'CANCEL',
                    CONCAT('取消预约：预约单号 ', NEW.res_id, '，释放车位 #', OLD.space_id));

        ELSEIF NEW.status = 'expired' THEN
            UPDATE parking_space
               SET status = 'free', version = version + 1
             WHERE space_id = OLD.space_id AND status = 'reserved';

            UPDATE sys_user
               SET credit_score = GREATEST(credit_score - 5, 0)
             WHERE user_id = NEW.user_id;

            INSERT INTO operation_log(user_id, actor, action_type, detail)
            VALUES (NEW.user_id, CURRENT_USER(), 'EXPIRE',
                    CONCAT('预约超时：预约单号 ', NEW.res_id, ' 超时未入场自动过期，释放车位 #',
                           OLD.space_id, '，扣除信用分 5 分'));

        ELSEIF NEW.status = 'used' THEN
            INSERT INTO operation_log(user_id, actor, action_type, detail)
            VALUES (NEW.user_id, CURRENT_USER(), 'RES_USE',
                    CONCAT('预约核销：预约单号 ', NEW.res_id, ' 已凭预约入场'));
        END IF;
    END IF;
END$$

-- ---------------------------------------------------------------------
-- 6) 停车记录：插入前校验（车位状态、人车归属、预约单合法性）
-- ---------------------------------------------------------------------
CREATE TRIGGER trg_record_before_insert
BEFORE INSERT ON parking_record FOR EACH ROW
BEGIN
    DECLARE v_space_status VARCHAR(20);
    DECLARE v_space_type   VARCHAR(20);
    DECLARE v_owner        INT UNSIGNED;
    DECLARE v_vehicle_type VARCHAR(20);
    DECLARE v_plate        VARCHAR(10);
    DECLARE v_cnt          INT;

    SET NEW.entry_time       = IFNULL(NEW.entry_time, NOW());
    SET NEW.exit_time        = NULL;
    SET NEW.duration_minutes = NULL;
    SET NEW.fee              = 0.00;
    SET NEW.pay_status       = 'unpaid';
    SET NEW.status           = 'parking';

    SELECT status, space_type INTO v_space_status, v_space_type
      FROM parking_space WHERE space_id = NEW.space_id;
    IF v_space_status IS NULL THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = '车位不存在';
    ELSEIF v_space_status = 'maintenance' THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = '该车位正在维护中，无法占用';
    END IF;

    SELECT user_id, vehicle_type, plate_no INTO v_owner, v_vehicle_type, v_plate
      FROM vehicle WHERE vehicle_id = NEW.vehicle_id;
    IF v_owner IS NULL THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = '车辆不存在';
    ELSEIF v_owner <> NEW.user_id THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = '只能使用本人名下的车辆入场';
    END IF;

    IF v_space_type = 'new_energy' AND v_vehicle_type <> 'new_energy' THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = '新能源专用车位仅限新能源车辆停放';
    END IF;

    SET NEW.plate_no = v_plate;

    -- 同一用户同一时间只能有一条“停车中”记录
    SELECT COUNT(*) INTO v_cnt FROM parking_record
     WHERE user_id = NEW.user_id AND status = 'parking';
    IF v_cnt > 0 THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = '您有正在停车的记录，请先离场';
    END IF;

    IF NEW.res_id IS NULL THEN
        -- 临时停车：车位必须空闲
        IF v_space_status = 'reserved' THEN
            SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = '该车位已被预约，请凭预约入场或选择其他车位';
        ELSEIF v_space_status <> 'free' THEN
            SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = '该车位当前不可用';
        END IF;
    ELSE
        -- 凭预约入场：预约单必须有效且与车位、车辆一致
        SELECT COUNT(*) INTO v_cnt FROM reservation
         WHERE res_id = NEW.res_id
           AND user_id = NEW.user_id
           AND space_id = NEW.space_id
           AND vehicle_id = NEW.vehicle_id
           AND status = 'pending'
           AND expire_time > NOW();
        IF v_cnt = 0 THEN
            SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = '预约单无效、已过期或与车位/车辆不匹配';
        END IF;
        IF v_space_status <> 'reserved' THEN
            SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = '车位状态与预约单不一致，无法入场';
        END IF;
    END IF;
END$$

-- ---------------------------------------------------------------------
-- 7) 停车记录：插入成功后把车位改为“占用”并写日志
-- ---------------------------------------------------------------------
CREATE TRIGGER trg_record_after_insert
AFTER INSERT ON parking_record FOR EACH ROW
BEGIN
    UPDATE parking_space
       SET status = 'occupied', version = version + 1
     WHERE space_id = NEW.space_id;

    INSERT INTO operation_log(user_id, actor, action_type, detail)
    VALUES (NEW.user_id, CURRENT_USER(), 'OCCUPY',
            CONCAT('入场占用：车辆 ', NEW.plate_no, ' 停入车位 #', NEW.space_id,
                   '，停车记录号 ', NEW.record_id, '，预约单 ',
                   IFNULL(NEW.res_id, '无（临时停车）')));
END$$

-- ---------------------------------------------------------------------
-- 8) 停车记录：离场时由触发器自动计算停车时长与费用（核心计费逻辑）
--    计费规则：15 分钟（含）以内免费；超出部分按小时向上取整计费
--             费用 = 车位时租 × CEIL((分钟数 - 15) / 60)
-- ---------------------------------------------------------------------
CREATE TRIGGER trg_record_before_update
BEFORE UPDATE ON parking_record FOR EACH ROW
BEGIN
    DECLARE v_rate    DECIMAL(6,2);
    DECLARE v_seconds BIGINT;
    DECLARE v_minutes INT;

    IF OLD.status = 'finished' THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = '已结束的停车记录不可修改';
    END IF;

    -- 关键字段不可篡改
    SET NEW.entry_time = OLD.entry_time;
    SET NEW.space_id   = OLD.space_id;
    SET NEW.user_id    = OLD.user_id;
    SET NEW.vehicle_id = OLD.vehicle_id;
    SET NEW.res_id     = OLD.res_id;
    SET NEW.plate_no   = OLD.plate_no;

    IF NEW.status = 'finished' THEN
        IF NEW.exit_time IS NULL THEN
            SET NEW.exit_time = NOW();
        END IF;
        IF NEW.exit_time < OLD.entry_time THEN
            SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = '离场时间不能早于入场时间';
        END IF;

        SET v_seconds       = TIMESTAMPDIFF(SECOND, OLD.entry_time, NEW.exit_time);
        SET v_minutes       = CEIL(v_seconds / 60);
        SET NEW.duration_minutes = v_minutes;

        SELECT hourly_rate INTO v_rate FROM parking_space WHERE space_id = OLD.space_id;
        IF v_minutes <= 15 THEN
            SET NEW.fee = 0.00;
        ELSE
            SET NEW.fee = ROUND(v_rate * CEIL((v_minutes - 15) / 60), 2);
        END IF;
    ELSE
        -- 仍在停车中：禁止提前写入离场时间与费用
        SET NEW.exit_time        = NULL;
        SET NEW.duration_minutes = NULL;
        SET NEW.fee              = 0.00;
    END IF;
END$$

-- ---------------------------------------------------------------------
-- 9) 停车记录：离场后释放车位并写结算日志
-- ---------------------------------------------------------------------
CREATE TRIGGER trg_record_after_update
AFTER UPDATE ON parking_record FOR EACH ROW
BEGIN
    IF OLD.status = 'parking' AND NEW.status = 'finished' THEN
        UPDATE parking_space
           SET status = 'free', version = version + 1
         WHERE space_id = OLD.space_id AND status = 'occupied';

        INSERT INTO operation_log(user_id, actor, action_type, detail)
        VALUES (NEW.user_id, CURRENT_USER(), 'EXIT',
                CONCAT('离场结算：车辆 ', NEW.plate_no, ' 离开车位 #', NEW.space_id,
                       '，停车 ', NEW.duration_minutes, ' 分钟，费用 ', NEW.fee, ' 元（已支付）'));
    END IF;
END$$

-- ---------------------------------------------------------------------
-- 10) 车位状态机保护：只允许合法状态流转
--     free <-> maintenance, free -> reserved -> occupied -> free, free -> occupied
-- ---------------------------------------------------------------------
CREATE TRIGGER trg_space_before_update
BEFORE UPDATE ON parking_space FOR EACH ROW
BEGIN
    -- 维护状态只能恢复为空闲
    IF OLD.status = 'maintenance' AND NEW.status NOT IN ('maintenance','free') THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = '维护中的车位只能恢复为空闲';
    END IF;
    -- 只有空闲车位可以被预约
    IF NEW.status = 'reserved' AND OLD.status NOT IN ('free','reserved') THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = '只有空闲车位才能被预约';
    END IF;
    -- 只有空闲或被预约的车位可以被占用
    IF NEW.status = 'occupied' AND OLD.status NOT IN ('free','reserved','occupied') THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = '只有空闲或已预约的车位才能被占用';
    END IF;
    -- 被预约的车位不能直接转为维护或空闲（必须先取消预约）
    IF OLD.status = 'reserved' AND NEW.status NOT IN ('reserved','free','occupied') THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = '车位已被预约，不能直接设为维护';
    END IF;
    -- 被占用的车位不能直接转为维护或预约
    IF OLD.status = 'occupied' AND NEW.status NOT IN ('occupied','free') THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = '车位正被占用，请先办理离场';
    END IF;
    -- 注意：free/reserved/occupied 之间的流转仅由上面各触发器发出；
    -- 管理端只能执行 free <-> maintenance，且必须携带正确的乐观锁版本号（由存储过程校验）。

    -- 若本次 UPDATE 修改了业务字段但未显式递增版本号，则由触发器自动递增
    IF NEW.version = OLD.version AND (
           NEW.status <> OLD.status OR NEW.space_no <> OLD.space_no OR
           NEW.space_type <> OLD.space_type OR NEW.hourly_rate <> OLD.hourly_rate OR
           NEW.zone_id <> OLD.zone_id) THEN
        SET NEW.version = OLD.version + 1;
    END IF;
END$$

-- ---------------------------------------------------------------------
-- 11) 车位状态变化审计：任意状态变化都写入操作日志
-- ---------------------------------------------------------------------
CREATE TRIGGER trg_space_after_update
AFTER UPDATE ON parking_space FOR EACH ROW
BEGIN
    IF OLD.status <> NEW.status THEN
        INSERT INTO operation_log(user_id, actor, action_type, detail)
        VALUES (NULL, CURRENT_USER(), 'SPACE_STATUS',
                CONCAT('车位 ', NEW.space_no, ' 状态变更：', OLD.status, ' -> ', NEW.status));
    END IF;
END$$

-- #####################################################################
-- 二、存储过程（PROCEDURE）
-- #####################################################################

-- ---------------------------------------------------------------------
-- 1) 用户注册：自动生成随机盐并保存 SHA-256(盐+密码)，不存明文
-- ---------------------------------------------------------------------
CREATE PROCEDURE sp_register_user(
    IN  p_username  VARCHAR(30),
    IN  p_password  VARCHAR(64),
    IN  p_real_name VARCHAR(30),
    IN  p_phone     VARCHAR(20),
    OUT p_user_id   INT UNSIGNED,
    OUT p_code      INT,
    OUT p_msg       VARCHAR(200)
)
BEGIN
    DECLARE v_salt VARCHAR(16);
    DECLARE v_uid  INT UNSIGNED;
    DECLARE v_err  VARCHAR(500);

    DECLARE EXIT HANDLER FOR 1062
    BEGIN
        ROLLBACK;
        SET p_user_id = NULL, p_code = 1, p_msg = '用户名已被注册，请更换';
    END;
    DECLARE EXIT HANDLER FOR SQLSTATE '45000'
    BEGIN
        ROLLBACK;
        GET STACKED DIAGNOSTICS CONDITION 1 v_err = MESSAGE_TEXT;
        SET p_user_id = NULL, p_code = 1, p_msg = v_err;
    END;
    DECLARE EXIT HANDLER FOR SQLEXCEPTION
    BEGIN
        ROLLBACK;
        GET STACKED DIAGNOSTICS CONDITION 1 v_err = MESSAGE_TEXT;
        SET p_user_id = NULL, p_code = -1, p_msg = CONCAT('注册失败：', v_err);
    END;

    START TRANSACTION;
    IF p_username IS NULL OR TRIM(p_username) NOT REGEXP '^[A-Za-z0-9_]{3,20}$' THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = '用户名需为 3~20 位字母、数字或下划线';
    END IF;
    IF p_password IS NULL OR CHAR_LENGTH(p_password) < 6 THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = '密码长度不能少于 6 位';
    END IF;
    IF p_real_name IS NULL OR CHAR_LENGTH(TRIM(p_real_name)) = 0 THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = '请填写真实姓名';
    END IF;

    SET v_salt = SUBSTRING(REPLACE(UUID(), '-', ''), 1, 8);
    INSERT INTO sys_user(username, password_hash, salt, real_name, phone, role)
    VALUES (TRIM(p_username), SHA2(CONCAT(v_salt, p_password), 256), v_salt,
            TRIM(p_real_name), p_phone, 'owner');
    SET v_uid = LAST_INSERT_ID();
    COMMIT;

    SET p_user_id = v_uid, p_code = 0, p_msg = '注册成功';
END$$

-- ---------------------------------------------------------------------
-- 2) 查询剩余（空闲）车位列表
-- ---------------------------------------------------------------------
CREATE PROCEDURE sp_get_free_spaces(
    IN p_zone_id    INT UNSIGNED,
    IN p_space_type VARCHAR(20)
)
BEGIN
    SELECT space_id, space_no, zone_id, zone_name, location_desc, space_type, hourly_rate
      FROM v_space_status
     WHERE status = 'free'
       AND (p_zone_id IS NULL OR zone_id = p_zone_id)
       AND (p_space_type IS NULL OR p_space_type = '' OR space_type = p_space_type)
     ORDER BY zone_id, space_no;
END$$

-- ---------------------------------------------------------------------
-- 3) 预约车位（并发控制核心）
--    加锁顺序：sys_user 行 -> reservation 行 -> parking_space 行（固定顺序避免死锁）
-- ---------------------------------------------------------------------
CREATE PROCEDURE sp_reserve_space(
    IN  p_user_id      INT UNSIGNED,
    IN  p_space_id     INT UNSIGNED,
    IN  p_vehicle_id   INT UNSIGNED,
    IN  p_hold_minutes INT,
    OUT p_res_id       BIGINT UNSIGNED,
    OUT p_code         INT,
    OUT p_msg          VARCHAR(200)
)
BEGIN
    DECLARE v_err         VARCHAR(500);
    DECLARE v_user_status TINYINT;
    DECLARE v_space_status VARCHAR(20);
    DECLARE v_cnt         INT;
    DECLARE v_new_res_id  BIGINT UNSIGNED;

    DECLARE EXIT HANDLER FOR SQLSTATE '45000'
    BEGIN
        ROLLBACK;
        GET STACKED DIAGNOSTICS CONDITION 1 v_err = MESSAGE_TEXT;
        SET p_res_id = NULL, p_code = 1, p_msg = v_err;
    END;
    DECLARE EXIT HANDLER FOR 1213
    BEGIN
        ROLLBACK;
        SET p_res_id = NULL, p_code = -3, p_msg = '系统繁忙（检测到死锁），事务已回滚，请重试';
    END;
    DECLARE EXIT HANDLER FOR SQLEXCEPTION
    BEGIN
        ROLLBACK;
        GET STACKED DIAGNOSTICS CONDITION 1 v_err = MESSAGE_TEXT;
        SET p_res_id = NULL, p_code = -1, p_msg = CONCAT('预约失败：', v_err);
    END;

    SET p_res_id = NULL, p_code = 0, p_msg = '';
    IF p_hold_minutes IS NULL THEN
        SET p_hold_minutes = 60;
    END IF;
    IF p_hold_minutes < 15 OR p_hold_minutes > 240 THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = '预约保留时长需在 15~240 分钟之间';
    END IF;

    START TRANSACTION;

    -- ① 先锁用户行：同一用户的并发请求在此串行化，防止“一人多约”
    SELECT status INTO v_user_status FROM sys_user WHERE user_id = p_user_id FOR UPDATE;
    IF v_user_status IS NULL THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = '用户不存在';
    ELSEIF v_user_status <> 1 THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = '账号已被禁用，无法预约';
    END IF;

    -- ② 惰性清理该用户已经超时的预约（触发器自动释放车位、扣信用分）
    UPDATE reservation
       SET status = 'expired'
     WHERE user_id = p_user_id AND status = 'pending' AND expire_time <= NOW();

    -- ③ 校验车辆归属
    SELECT COUNT(*) INTO v_cnt FROM vehicle
     WHERE vehicle_id = p_vehicle_id AND user_id = p_user_id;
    IF v_cnt = 0 THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = '只能预约本人名下的车辆';
    END IF;

    -- ④ 悲观锁：锁住目标车位行，其他事务在此阻塞，直到本事务提交/回滚
    SELECT status INTO v_space_status
      FROM parking_space WHERE space_id = p_space_id FOR UPDATE;
    IF v_space_status IS NULL THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = '车位不存在';
    ELSEIF v_space_status = 'maintenance' THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = '该车位正在维护中，暂不可预约';
    ELSEIF v_space_status <> 'free' THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = '手慢了，该车位刚刚被预约或占用，请选择其他车位';
    END IF;

    -- ⑤ 写入预约（BEFORE INSERT 触发器再次校验全部业务规则）
    INSERT INTO reservation(user_id, space_id, vehicle_id, plate_no, start_time, expire_time, status)
    VALUES (p_user_id, p_space_id, p_vehicle_id, '', NOW(),
            DATE_ADD(NOW(), INTERVAL p_hold_minutes MINUTE), 'pending');
    SET v_new_res_id = LAST_INSERT_ID();

    -- ⑥ AFTER INSERT 触发器此时已把车位状态改为 reserved
    COMMIT;

    SET p_res_id = v_new_res_id, p_code = 0,
        p_msg = CONCAT('预约成功，已为您保留 ', p_hold_minutes, ' 分钟');
END$$

-- ---------------------------------------------------------------------
-- 4) 取消预约（车主本人或管理员）
-- ---------------------------------------------------------------------
CREATE PROCEDURE sp_cancel_reservation(
    IN  p_res_id   BIGINT UNSIGNED,
    IN  p_actor_id INT UNSIGNED,
    OUT p_code     INT,
    OUT p_msg      VARCHAR(200)
)
BEGIN
    DECLARE v_err     VARCHAR(500);
    DECLARE v_owner   INT UNSIGNED;
    DECLARE v_status  VARCHAR(20);
    DECLARE v_role    VARCHAR(10);

    DECLARE EXIT HANDLER FOR SQLSTATE '45000'
    BEGIN
        ROLLBACK;
        GET STACKED DIAGNOSTICS CONDITION 1 v_err = MESSAGE_TEXT;
        SET p_code = 1, p_msg = v_err;
    END;
    DECLARE EXIT HANDLER FOR SQLEXCEPTION
    BEGIN
        ROLLBACK;
        GET STACKED DIAGNOSTICS CONDITION 1 v_err = MESSAGE_TEXT;
        SET p_code = -1, p_msg = CONCAT('取消失败：', v_err);
    END;

    SET p_code = 0, p_msg = '';
    START TRANSACTION;

    SELECT role INTO v_role FROM sys_user WHERE user_id = p_actor_id;
    SELECT user_id, status INTO v_owner, v_status
      FROM reservation WHERE res_id = p_res_id FOR UPDATE;

    IF v_owner IS NULL THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = '预约单不存在';
    END IF;
    IF v_role IS NULL OR (v_role <> 'admin' AND v_owner <> p_actor_id) THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = '无权取消他人的预约';
    END IF;
    IF v_status <> 'pending' THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = '只有“待使用”状态的预约可以取消';
    END IF;

    UPDATE reservation SET status = 'cancelled' WHERE res_id = p_res_id;
    COMMIT;

    SET p_code = 0, p_msg = '预约已取消，车位已释放';
END$$

-- ---------------------------------------------------------------------
-- 5) 占用车位（入场）
--    · 若用户名下有有效预约：核销预约并占用预约的车位
--    · 否则：以临时停车方式占用空闲车位
-- ---------------------------------------------------------------------
CREATE PROCEDURE sp_occupy_space(
    IN  p_user_id    INT UNSIGNED,
    IN  p_space_id   INT UNSIGNED,
    IN  p_vehicle_id INT UNSIGNED,
    OUT p_record_id  BIGINT UNSIGNED,
    OUT p_res_id     BIGINT UNSIGNED,
    OUT p_code       INT,
    OUT p_msg        VARCHAR(200)
)
BEGIN
    DECLARE v_err          VARCHAR(500);
    DECLARE v_user_status  TINYINT;
    DECLARE v_space_status VARCHAR(20);
    DECLARE v_act_res      BIGINT UNSIGNED;
    DECLARE v_act_res_space INT UNSIGNED;
    DECLARE v_act_res_veh  INT UNSIGNED;
    DECLARE v_new_record   BIGINT UNSIGNED;
    DECLARE v_tmp_msg      VARCHAR(300);

    DECLARE EXIT HANDLER FOR SQLSTATE '45000'
    BEGIN
        ROLLBACK;
        GET STACKED DIAGNOSTICS CONDITION 1 v_err = MESSAGE_TEXT;
        SET p_record_id = NULL, p_res_id = NULL, p_code = 1, p_msg = v_err;
    END;
    DECLARE EXIT HANDLER FOR 1213
    BEGIN
        ROLLBACK;
        SET p_record_id = NULL, p_res_id = NULL, p_code = -3,
            p_msg = '系统繁忙（检测到死锁），事务已回滚，请重试';
    END;
    DECLARE EXIT HANDLER FOR SQLEXCEPTION
    BEGIN
        ROLLBACK;
        GET STACKED DIAGNOSTICS CONDITION 1 v_err = MESSAGE_TEXT;
        SET p_record_id = NULL, p_res_id = NULL, p_code = -1, p_msg = CONCAT('入场失败：', v_err);
    END;

    SET p_record_id = NULL, p_res_id = NULL, p_code = 0, p_msg = '';
    START TRANSACTION;

    -- ① 锁用户行（与预约保持相同的加锁顺序）
    SELECT status INTO v_user_status FROM sys_user WHERE user_id = p_user_id FOR UPDATE;
    IF v_user_status IS NULL THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = '用户不存在';
    ELSEIF v_user_status <> 1 THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = '账号已被禁用，无法入场';
    END IF;

    -- ② 先清理当前用户已过期的预约
    UPDATE reservation SET status = 'expired'
     WHERE user_id = p_user_id AND status = 'pending' AND expire_time <= NOW();

    -- ③ 锁定当前用户的有效预约（同时阻止并发重复核销）
    SELECT res_id, space_id, vehicle_id INTO v_act_res, v_act_res_space, v_act_res_veh
      FROM reservation
     WHERE user_id = p_user_id AND status = 'pending' AND expire_time > NOW()
     ORDER BY res_id LIMIT 1
     FOR UPDATE;

    -- ④ 锁定车位行
    SELECT status INTO v_space_status
      FROM parking_space WHERE space_id = p_space_id FOR UPDATE;
    IF v_space_status IS NULL THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = '车位不存在';
    ELSEIF v_space_status = 'maintenance' THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = '该车位正在维护中，无法占用';
    END IF;

    IF v_act_res IS NOT NULL THEN
        -- 有有效预约：必须到预约的车位、用预约的车入场
        IF v_act_res_space <> p_space_id THEN
            SET v_tmp_msg = CONCAT('您已预约了车位 #', v_act_res_space, '，请前往该车位入场或先取消预约');
            SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = v_tmp_msg;
        END IF;
        IF v_act_res_veh <> p_vehicle_id THEN
            SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = '请使用预约时绑定的车辆入场';
        END IF;
        IF v_space_status <> 'reserved' THEN
            SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = '车位状态与预约单不一致，无法入场';
        END IF;

        INSERT INTO parking_record(user_id, space_id, vehicle_id, res_id, plate_no, entry_time, status)
        VALUES (p_user_id, p_space_id, p_vehicle_id, v_act_res, '', NOW(), 'parking');
        SET v_new_record = LAST_INSERT_ID();

        UPDATE reservation SET status = 'used' WHERE res_id = v_act_res;
        SET p_res_id = v_act_res;
        SET p_msg = '已核销预约并成功入场，车位已占用';
    ELSE
        -- 无预约：仅允许临时占用空闲车位
        IF v_space_status <> 'free' THEN
            SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = '该车位当前不可用（已被预约或占用）';
        END IF;

        INSERT INTO parking_record(user_id, space_id, vehicle_id, res_id, plate_no, entry_time, status)
        VALUES (p_user_id, p_space_id, p_vehicle_id, NULL, '', NOW(), 'parking');
        SET v_new_record = LAST_INSERT_ID();
        SET p_msg = '临时停车入场成功，车位已占用';
    END IF;

    COMMIT;

    SET p_record_id = v_new_record, p_code = 0;
END$$

-- ---------------------------------------------------------------------
-- 6) 离场结算：由触发器计算时长与费用，并自动释放车位
-- ---------------------------------------------------------------------
CREATE PROCEDURE sp_exit_parking(
    IN  p_record_id BIGINT UNSIGNED,
    IN  p_actor_id  INT UNSIGNED,
    OUT p_fee       DECIMAL(10,2),
    OUT p_minutes   INT,
    OUT p_code      INT,
    OUT p_msg       VARCHAR(200)
)
BEGIN
    DECLARE v_err    VARCHAR(500);
    DECLARE v_owner  INT UNSIGNED;
    DECLARE v_status VARCHAR(20);
    DECLARE v_role   VARCHAR(10);
    DECLARE v_fee    DECIMAL(10,2);
    DECLARE v_min    INT;

    DECLARE EXIT HANDLER FOR SQLSTATE '45000'
    BEGIN
        ROLLBACK;
        GET STACKED DIAGNOSTICS CONDITION 1 v_err = MESSAGE_TEXT;
        SET p_fee = NULL, p_minutes = NULL, p_code = 1, p_msg = v_err;
    END;
    DECLARE EXIT HANDLER FOR SQLEXCEPTION
    BEGIN
        ROLLBACK;
        GET STACKED DIAGNOSTICS CONDITION 1 v_err = MESSAGE_TEXT;
        SET p_fee = NULL, p_minutes = NULL, p_code = -1, p_msg = CONCAT('结算失败：', v_err);
    END;

    SET p_fee = NULL, p_minutes = NULL, p_code = 0, p_msg = '';
    START TRANSACTION;

    SELECT role INTO v_role FROM sys_user WHERE user_id = p_actor_id;
    SELECT user_id, status INTO v_owner, v_status
      FROM parking_record WHERE record_id = p_record_id FOR UPDATE;

    IF v_owner IS NULL THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = '停车记录不存在';
    END IF;
    IF v_role IS NULL OR (v_role <> 'admin' AND v_owner <> p_actor_id) THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = '无权结算他人的停车记录';
    END IF;
    IF v_status <> 'parking' THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = '该记录已结算，不能重复离场';
    END IF;

    -- BEFORE UPDATE 触发器计算 duration_minutes 与 fee；AFTER UPDATE 触发器释放车位并写日志
    UPDATE parking_record
       SET exit_time = NOW(), status = 'finished', pay_status = 'paid'
     WHERE record_id = p_record_id;

    SELECT fee, duration_minutes INTO v_fee, v_min FROM parking_record WHERE record_id = p_record_id;
    COMMIT;

    SET p_fee = v_fee, p_minutes = v_min, p_code = 0,
        p_msg = CONCAT('离场成功，停车 ', v_min, ' 分钟，应付 ', v_fee, ' 元（已支付）');
END$$

-- ---------------------------------------------------------------------
-- 7) 批量处理超时预约（定时事件每分钟调用；管理端也可手动触发）
-- ---------------------------------------------------------------------
CREATE PROCEDURE sp_expire_reservations(OUT p_count INT)
BEGIN
    DECLARE v_cnt INT DEFAULT 0;
    DECLARE EXIT HANDLER FOR SQLEXCEPTION
    BEGIN
        ROLLBACK;
        SET p_count = -1;
    END;

    START TRANSACTION;
    UPDATE reservation
       SET status = 'expired'
     WHERE status = 'pending' AND expire_time <= NOW();
    SET v_cnt = ROW_COUNT();
    COMMIT;
    SET p_count = v_cnt;
END$$

-- ---------------------------------------------------------------------
-- 8) 删除车辆（应用账号没有 DELETE 权限，通过定义者权限的存储过程完成）
-- ---------------------------------------------------------------------
CREATE PROCEDURE sp_delete_vehicle(
    IN  p_vehicle_id INT UNSIGNED,
    IN  p_actor_id   INT UNSIGNED,
    OUT p_code       INT,
    OUT p_msg        VARCHAR(200)
)
BEGIN
    DECLARE v_err   VARCHAR(500);
    DECLARE v_role  VARCHAR(10);
    DECLARE v_owner INT UNSIGNED;
    DECLARE v_cnt   INT;

    DECLARE EXIT HANDLER FOR SQLSTATE '45000'
    BEGIN
        ROLLBACK;
        GET STACKED DIAGNOSTICS CONDITION 1 v_err = MESSAGE_TEXT;
        SET p_code = 1, p_msg = v_err;
    END;
    DECLARE EXIT HANDLER FOR SQLEXCEPTION
    BEGIN
        ROLLBACK;
        GET STACKED DIAGNOSTICS CONDITION 1 v_err = MESSAGE_TEXT;
        SET p_code = -1, p_msg = CONCAT('删除失败：', v_err);
    END;

    SET p_code = 0, p_msg = '';
    START TRANSACTION;

    SELECT role INTO v_role FROM sys_user WHERE user_id = p_actor_id;
    SELECT user_id INTO v_owner FROM vehicle WHERE vehicle_id = p_vehicle_id FOR UPDATE;
    IF v_owner IS NULL THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = '车辆不存在';
    END IF;
    IF v_role IS NULL OR (v_role <> 'admin' AND v_owner <> p_actor_id) THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = '只能删除本人名下的车辆';
    END IF;

    SELECT COUNT(*) INTO v_cnt FROM reservation WHERE vehicle_id = p_vehicle_id;
    IF v_cnt > 0 THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = '该车辆存在预约记录，不能删除';
    END IF;
    SELECT COUNT(*) INTO v_cnt FROM parking_record WHERE vehicle_id = p_vehicle_id;
    IF v_cnt > 0 THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = '该车辆存在停车记录，不能删除';
    END IF;

    DELETE FROM vehicle WHERE vehicle_id = p_vehicle_id;
    COMMIT;
    SET p_code = 0, p_msg = '车辆已删除';
END$$

-- ---------------------------------------------------------------------
-- 9) 区域新增 / 修改 / 删除
-- ---------------------------------------------------------------------
CREATE PROCEDURE sp_create_zone(
    IN  p_zone_name     VARCHAR(30),
    IN  p_location_desc VARCHAR(100),
    IN  p_floor_level SMALLINT,
    OUT p_zone_id       INT UNSIGNED,
    OUT p_code          INT,
    OUT p_msg           VARCHAR(200)
)
BEGIN
    DECLARE v_err VARCHAR(500);
    DECLARE v_id  INT UNSIGNED;

    DECLARE EXIT HANDLER FOR 1062
    BEGIN
        ROLLBACK;
        SET p_zone_id = NULL, p_code = 1, p_msg = '区域名称或区域标识已存在';
    END;
    DECLARE EXIT HANDLER FOR SQLSTATE '45000'
    BEGIN
        ROLLBACK;
        GET STACKED DIAGNOSTICS CONDITION 1 v_err = MESSAGE_TEXT;
        SET p_zone_id = NULL, p_code = 1, p_msg = v_err;
    END;
    DECLARE EXIT HANDLER FOR SQLEXCEPTION
    BEGIN
        ROLLBACK;
        GET STACKED DIAGNOSTICS CONDITION 1 v_err = MESSAGE_TEXT;
        SET p_zone_id = NULL, p_code = -1, p_msg = CONCAT('新增区域失败：', v_err);
    END;

    SET p_zone_id = NULL, p_code = 0, p_msg = '';
    IF p_floor_level IS NULL OR p_floor_level < -20 OR p_floor_level > 100 THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = '区域楼层必须在-20到100之间';
    END IF;
    START TRANSACTION;
    IF p_zone_name IS NULL OR CHAR_LENGTH(TRIM(p_zone_name)) = 0 THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = '区域名称不能为空';
    END IF;
    INSERT INTO parking_zone(zone_name, location_desc, floor_level)
    VALUES (TRIM(p_zone_name), IFNULL(TRIM(p_location_desc), ''), p_floor_level);
    SET v_id = LAST_INSERT_ID();
    UPDATE parking_zone SET zone_code = IFNULL(NULLIF(REPLACE(IFNULL(REGEXP_SUBSTR(UPPER(TRIM(p_zone_name)), '^[A-Z]{1,8}区'), ''), '区', ''), ''), CONCAT('Z', CONV(v_id,10,36))) WHERE zone_id=v_id;
    COMMIT;
    SET p_zone_id = v_id, p_code = 0, p_msg = '区域已新增';
END$$

CREATE PROCEDURE sp_update_zone(
    IN  p_zone_id       INT UNSIGNED,
    IN  p_zone_name     VARCHAR(30),
    IN  p_location_desc VARCHAR(100),
    IN  p_floor_level SMALLINT,
    OUT p_code          INT,
    OUT p_msg           VARCHAR(200)
)
BEGIN
    DECLARE v_err VARCHAR(500);
    DECLARE v_cnt INT;
    DECLARE v_floor SMALLINT;

    DECLARE EXIT HANDLER FOR 1062
    BEGIN
        ROLLBACK;
        SET p_code = 1, p_msg = '区域名称已存在';
    END;
    DECLARE EXIT HANDLER FOR SQLSTATE '45000'
    BEGIN
        ROLLBACK;
        GET STACKED DIAGNOSTICS CONDITION 1 v_err = MESSAGE_TEXT;
        SET p_code = 1, p_msg = v_err;
    END;
    DECLARE EXIT HANDLER FOR SQLEXCEPTION
    BEGIN
        ROLLBACK;
        GET STACKED DIAGNOSTICS CONDITION 1 v_err = MESSAGE_TEXT;
        SET p_code = -1, p_msg = CONCAT('修改区域失败：', v_err);
    END;

    SET p_code = 0, p_msg = '';
    IF p_floor_level IS NULL OR p_floor_level < -20 OR p_floor_level > 100 THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = '区域楼层必须在-20到100之间';
    END IF;
    START TRANSACTION;
    IF p_zone_name IS NULL OR CHAR_LENGTH(TRIM(p_zone_name)) = 0 THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = '区域名称不能为空';
    END IF;
    SELECT floor_level INTO v_floor FROM parking_zone WHERE zone_id=p_zone_id FOR UPDATE;
    IF v_floor IS NULL THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = '区域不存在';
    END IF;
    IF v_floor <> p_floor_level THEN
        SELECT COUNT(*) INTO v_cnt FROM parking_space WHERE zone_id=p_zone_id AND status IN ('reserved','occupied');
        IF v_cnt>0 THEN
            SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = '区域存在已预约或占用车位，暂不能修改楼层';
        END IF;
    END IF;
    UPDATE parking_zone
       SET zone_name = TRIM(p_zone_name), location_desc = IFNULL(TRIM(p_location_desc), ''), floor_level=p_floor_level
     WHERE zone_id = p_zone_id;
    IF ROW_COUNT() = 0 THEN
        SELECT COUNT(*) INTO v_cnt FROM parking_zone WHERE zone_id = p_zone_id;
        IF v_cnt = 0 THEN
            SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = '区域不存在';
        END IF;
    END IF;
    UPDATE parking_space SET floor_level=p_floor_level, version=version+1 WHERE zone_id=p_zone_id AND floor_level<>p_floor_level;
    COMMIT;
    SET p_code = 0, p_msg = '区域已更新';
END$$

CREATE PROCEDURE sp_delete_zone(
    IN  p_zone_id INT UNSIGNED,
    OUT p_code    INT,
    OUT p_msg     VARCHAR(200)
)
BEGIN
    DECLARE v_err VARCHAR(500);
    DECLARE v_cnt INT;
    DECLARE v_zid INT UNSIGNED;

    DECLARE EXIT HANDLER FOR SQLSTATE '45000'
    BEGIN
        ROLLBACK;
        GET STACKED DIAGNOSTICS CONDITION 1 v_err = MESSAGE_TEXT;
        SET p_code = 1, p_msg = v_err;
    END;
    DECLARE EXIT HANDLER FOR SQLEXCEPTION
    BEGIN
        ROLLBACK;
        GET STACKED DIAGNOSTICS CONDITION 1 v_err = MESSAGE_TEXT;
        SET p_code = -1, p_msg = CONCAT('删除区域失败：', v_err);
    END;

    SET p_code = 0, p_msg = '';
    START TRANSACTION;
    SELECT zone_id INTO v_zid FROM parking_zone WHERE zone_id = p_zone_id FOR UPDATE;
    IF v_zid IS NULL THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = '区域不存在';
    END IF;
    SELECT COUNT(*) INTO v_cnt FROM parking_space WHERE zone_id = p_zone_id;
    IF v_cnt > 0 THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = '该区域下还有车位，请先删除或迁移车位';
    END IF;
    DELETE FROM parking_zone WHERE zone_id = p_zone_id;
    COMMIT;
    SET p_code = 0, p_msg = '区域已删除';
END$$

-- 9.1) 区域地图坐标：设置或清除区域经纬度（新增停车场只需填坐标即可落在地图上）
CREATE PROCEDURE sp_set_zone_coords(
    IN  p_zone_id INT UNSIGNED,
    IN  p_lng     DECIMAL(10,7),
    IN  p_lat     DECIMAL(10,7),
    OUT p_code    INT,
    OUT p_msg     VARCHAR(200)
)
BEGIN
    DECLARE v_err VARCHAR(500);
    DECLARE v_zid INT UNSIGNED;

    DECLARE EXIT HANDLER FOR SQLSTATE '45000'
    BEGIN
        ROLLBACK;
        GET STACKED DIAGNOSTICS CONDITION 1 v_err = MESSAGE_TEXT;
        SET p_code = 1, p_msg = v_err;
    END;
    DECLARE EXIT HANDLER FOR SQLEXCEPTION
    BEGIN
        ROLLBACK;
        GET STACKED DIAGNOSTICS CONDITION 1 v_err = MESSAGE_TEXT;
        SET p_code = -1, p_msg = CONCAT('设置区域坐标失败：', v_err);
    END;

    SET p_code = 0, p_msg = '';
    IF (p_lng IS NULL) <> (p_lat IS NULL) THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = '经度和纬度必须同时填写或同时清空';
    END IF;
    IF p_lng IS NOT NULL AND (p_lng < -180 OR p_lng > 180) THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = '经度必须在 -180 到 180 之间';
    END IF;
    IF p_lat IS NOT NULL AND (p_lat < -90 OR p_lat > 90) THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = '纬度必须在 -90 到 90 之间';
    END IF;
    START TRANSACTION;
    SELECT zone_id INTO v_zid FROM parking_zone WHERE zone_id = p_zone_id FOR UPDATE;
    IF v_zid IS NULL THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = '区域不存在';
    END IF;
    UPDATE parking_zone SET lng = p_lng, lat = p_lat WHERE zone_id = p_zone_id;
    COMMIT;
    SET p_code = 0, p_msg = IF(p_lng IS NULL, '已清除区域坐标', '区域坐标已更新');
END$$

-- ---------------------------------------------------------------------
-- 10) 车位新增 / 修改（乐观锁） / 删除
-- ---------------------------------------------------------------------
CREATE PROCEDURE sp_create_space(
    IN  p_zone_id     INT UNSIGNED,
    IN  p_space_no    VARCHAR(10),
    IN  p_space_type  VARCHAR(20),
    IN  p_hourly_rate DECIMAL(6,2),
    IN  p_floor_level SMALLINT,
    OUT p_space_id    INT UNSIGNED,
    OUT p_code        INT,
    OUT p_msg         VARCHAR(200)
)
BEGIN
    DECLARE v_err VARCHAR(500);
    DECLARE v_no  VARCHAR(20);
    DECLARE v_digits VARCHAR(10);
    DECLARE v_prefix VARCHAR(8);
    DECLARE v_id  INT UNSIGNED;
    DECLARE v_cnt INT;

    DECLARE EXIT HANDLER FOR 1062
    BEGIN
        ROLLBACK;
        SET p_space_id = NULL, p_code = 1, p_msg = '车位编号已存在，请更换';
    END;
    DECLARE EXIT HANDLER FOR 1265, 1366
    BEGIN
        ROLLBACK;
        SET p_space_id = NULL, p_code = 1, p_msg = '车位类型或费率取值不合法';
    END;
    DECLARE EXIT HANDLER FOR SQLSTATE '45000'
    BEGIN
        ROLLBACK;
        GET STACKED DIAGNOSTICS CONDITION 1 v_err = MESSAGE_TEXT;
        SET p_space_id = NULL, p_code = 1, p_msg = v_err;
    END;
    DECLARE EXIT HANDLER FOR SQLEXCEPTION
    BEGIN
        ROLLBACK;
        GET STACKED DIAGNOSTICS CONDITION 1 v_err = MESSAGE_TEXT;
        SET p_space_id = NULL, p_code = -1, p_msg = CONCAT('新增车位失败：', v_err);
    END;

    SET p_space_id = NULL, p_code = 0, p_msg = '';
    START TRANSACTION;
    SET v_no = UPPER(TRIM(p_space_no));
    IF v_no IS NULL OR v_no = '' OR CHAR_LENGTH(v_no) > 10 THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = '车位编号不能为空且不超过 10 个字符';
    END IF;
    SELECT COUNT(*) INTO v_cnt FROM parking_zone WHERE zone_id = p_zone_id;
    IF v_cnt = 0 THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = '所属区域不存在';
    END IF;
    SELECT zone_code, floor_level INTO v_prefix, p_floor_level FROM parking_zone WHERE zone_id=p_zone_id FOR UPDATE;
    IF v_no REGEXP '^[0-9]+$' THEN
        SET v_digits=v_no;
    ELSEIF LEFT(v_no,CHAR_LENGTH(v_prefix)) <> v_prefix OR SUBSTRING(v_no,CHAR_LENGTH(v_prefix)+1) NOT REGEXP '^[0-9]+$' THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = '编号与所属区域不匹配，请只填写数字序号';
    ELSE
        SET v_digits=SUBSTRING(v_no,CHAR_LENGTH(v_prefix)+1);
    END IF;
    SET v_digits=CAST(CAST(v_digits AS UNSIGNED) AS CHAR);
    SET v_no=CONCAT(v_prefix,LPAD(v_digits,GREATEST(2,CHAR_LENGTH(v_digits)),'0'));
    IF CHAR_LENGTH(v_no)>10 THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = '完整车位编号不能超过10个字符';
    END IF;
    IF p_hourly_rate IS NULL OR p_hourly_rate < 0 OR p_hourly_rate > 9999 THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = '费率必须在 0~9999 元/小时之间';
    END IF;
    IF p_floor_level IS NULL OR p_floor_level < -20 OR p_floor_level > 100 THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = '楼层必须在地下20层到地上100层之间';
    END IF;
    INSERT INTO parking_space(zone_id, space_no, space_type, hourly_rate, floor_level)
    VALUES (p_zone_id, v_no, IFNULL(p_space_type, 'normal'), p_hourly_rate, p_floor_level);
    SET v_id = LAST_INSERT_ID();
    COMMIT;
    SET p_space_id = v_id, p_code = 0, p_msg = CONCAT('车位 ', v_no, ' 已新增');
END$$

-- 修改车位信息 / 切换 空闲<->维护：使用 version 字段实现乐观锁
-- p_code: 0 成功；1 业务失败；2 乐观锁冲突（版本号不一致）
CREATE PROCEDURE sp_update_space(
    IN  p_space_id    INT UNSIGNED,
    IN  p_zone_id     INT UNSIGNED,
    IN  p_space_no    VARCHAR(10),
    IN  p_space_type  VARCHAR(20),
    IN  p_hourly_rate DECIMAL(6,2),
    IN  p_status      VARCHAR(20),
    IN  p_version     INT UNSIGNED,
    IN  p_floor_level SMALLINT,
    OUT p_new_version INT UNSIGNED,
    OUT p_code        INT,
    OUT p_msg         VARCHAR(200)
)
BEGIN
    DECLARE v_err        VARCHAR(500);
    DECLARE v_old_status VARCHAR(20);
    DECLARE v_no         VARCHAR(20);
    DECLARE v_digits VARCHAR(10);
    DECLARE v_prefix VARCHAR(8);
    DECLARE v_cnt        INT;

    DECLARE EXIT HANDLER FOR 1062
    BEGIN
        ROLLBACK;
        SET p_code = 1, p_msg = '车位编号已存在，请更换';
    END;
    DECLARE EXIT HANDLER FOR 1265, 1366
    BEGIN
        ROLLBACK;
        SET p_code = 1, p_msg = '车位类型或费率取值不合法';
    END;
    DECLARE EXIT HANDLER FOR SQLSTATE '45000'
    BEGIN
        ROLLBACK;
        GET STACKED DIAGNOSTICS CONDITION 1 v_err = MESSAGE_TEXT;
        SET p_code = 1, p_msg = v_err;
    END;
    DECLARE EXIT HANDLER FOR SQLEXCEPTION
    BEGIN
        ROLLBACK;
        GET STACKED DIAGNOSTICS CONDITION 1 v_err = MESSAGE_TEXT;
        SET p_code = -1, p_msg = CONCAT('修改车位失败：', v_err);
    END;

    SET p_new_version = NULL, p_code = 0, p_msg = '';
    START TRANSACTION;

    -- 先读并锁住当前行，检查当前真实状态
    SELECT status INTO v_old_status FROM parking_space WHERE space_id = p_space_id FOR UPDATE;
    IF v_old_status IS NULL THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = '车位不存在';
    END IF;

    IF v_old_status IN ('reserved', 'occupied') THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = '车位正处于“已预约/占用”状态，不能修改信息或状态，请先完成入场或离场流程';
    END IF;

    SET v_no = UPPER(TRIM(p_space_no));
    IF v_no IS NULL OR v_no = '' OR CHAR_LENGTH(v_no) > 10 THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = '车位编号不能为空且不超过 10 个字符';
    END IF;
    SELECT COUNT(*) INTO v_cnt FROM parking_zone WHERE zone_id = p_zone_id;
    IF v_cnt = 0 THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = '所属区域不存在';
    END IF;
    SELECT zone_code, floor_level INTO v_prefix, p_floor_level FROM parking_zone WHERE zone_id=p_zone_id FOR UPDATE;
    IF v_no REGEXP '^[0-9]+$' THEN
        SET v_digits=v_no;
    ELSEIF LEFT(v_no,CHAR_LENGTH(v_prefix)) <> v_prefix OR SUBSTRING(v_no,CHAR_LENGTH(v_prefix)+1) NOT REGEXP '^[0-9]+$' THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = '编号与所属区域不匹配，请只填写数字序号';
    ELSE
        SET v_digits=SUBSTRING(v_no,CHAR_LENGTH(v_prefix)+1);
    END IF;
    SET v_digits=CAST(CAST(v_digits AS UNSIGNED) AS CHAR);
    SET v_no=CONCAT(v_prefix,LPAD(v_digits,GREATEST(2,CHAR_LENGTH(v_digits)),'0'));
    IF CHAR_LENGTH(v_no)>10 THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = '完整车位编号不能超过10个字符';
    END IF;
    IF p_hourly_rate IS NULL OR p_hourly_rate < 0 OR p_hourly_rate > 9999 THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = '费率必须在 0~9999 元/小时之间';
    END IF;
    IF p_status NOT IN ('free', 'maintenance') THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = '状态只能设置为 空闲(free) 或 维护(maintenance)';
    END IF;

    IF p_floor_level IS NULL OR p_floor_level < -20 OR p_floor_level > 100 THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = '楼层必须在地下20层到地上100层之间';
    END IF;
    -- 乐观锁：仅当版本号与前端读取到的一致时才允许更新
    UPDATE parking_space
       SET zone_id = p_zone_id,
           floor_level = p_floor_level,
           space_no = v_no,
           space_type = IFNULL(p_space_type, space_type),
           hourly_rate = p_hourly_rate,
           status = p_status,
           version = version + 1
     WHERE space_id = p_space_id AND version = p_version;

    IF ROW_COUNT() = 0 THEN
        ROLLBACK;
        SET p_code = 2, p_msg = '乐观锁冲突：该车位刚被其他人修改过，请刷新列表后重试';
    ELSE
        SELECT version INTO p_new_version FROM parking_space WHERE space_id = p_space_id;
        COMMIT;
        SET p_code = 0, p_msg = '车位信息已更新';
    END IF;
END$$

CREATE PROCEDURE sp_delete_space(
    IN  p_space_id INT UNSIGNED,
    OUT p_code     INT,
    OUT p_msg      VARCHAR(200)
)
BEGIN
    DECLARE v_err    VARCHAR(500);
    DECLARE v_status VARCHAR(20);
    DECLARE v_cnt    INT;

    DECLARE EXIT HANDLER FOR SQLSTATE '45000'
    BEGIN
        ROLLBACK;
        GET STACKED DIAGNOSTICS CONDITION 1 v_err = MESSAGE_TEXT;
        SET p_code = 1, p_msg = v_err;
    END;
    DECLARE EXIT HANDLER FOR SQLEXCEPTION
    BEGIN
        ROLLBACK;
        GET STACKED DIAGNOSTICS CONDITION 1 v_err = MESSAGE_TEXT;
        SET p_code = -1, p_msg = CONCAT('删除车位失败：', v_err);
    END;

    SET p_code = 0, p_msg = '';
    START TRANSACTION;
    SELECT status INTO v_status FROM parking_space WHERE space_id = p_space_id FOR UPDATE;
    IF v_status IS NULL THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = '车位不存在';
    END IF;
    IF v_status IN ('reserved', 'occupied') THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = '车位当前被预约或占用，无法删除';
    END IF;
    SELECT COUNT(*) INTO v_cnt FROM reservation WHERE space_id = p_space_id;
    IF v_cnt > 0 THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = '该车位存在历史预约记录，无法删除，可将其设为“维护”下架';
    END IF;
    SELECT COUNT(*) INTO v_cnt FROM parking_record WHERE space_id = p_space_id;
    IF v_cnt > 0 THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = '该车位存在历史停车记录，无法删除，可将其设为“维护”下架';
    END IF;
    DELETE FROM parking_space WHERE space_id = p_space_id;
    COMMIT;
    SET p_code = 0, p_msg = '车位已删除';
END$$

-- ---------------------------------------------------------------------
-- 11) 统计查询：近 N 天每日营收
-- ---------------------------------------------------------------------
CREATE PROCEDURE sp_daily_revenue(IN p_days INT)
BEGIN
    DECLARE v_days INT;
    SET v_days = IFNULL(p_days, 7);
    IF v_days < 1 THEN SET v_days = 1; END IF;
    IF v_days > 90 THEN SET v_days = 90; END IF;

    SELECT stat_date, order_cnt, total_fee, avg_fee, avg_minutes, total_hours
      FROM v_daily_revenue
     WHERE stat_date >= DATE_SUB(CURDATE(), INTERVAL v_days - 1 DAY)
     ORDER BY stat_date;
END$$

-- ---------------------------------------------------------------------
-- 12) 统计查询：用户消费排行榜
-- ---------------------------------------------------------------------
CREATE PROCEDURE sp_user_spending(IN p_limit INT)
BEGIN
    DECLARE v_limit INT;
    SET v_limit = IFNULL(p_limit, 10);
    IF v_limit < 1 THEN SET v_limit = 1; END IF;
    IF v_limit > 100 THEN SET v_limit = 100; END IF;

    SELECT u.user_id, u.username, u.real_name, u.credit_score,
           COUNT(r.record_id)                                    AS order_cnt,
           IFNULL(SUM(r.fee), 0)                                 AS total_fee,
           IFNULL(SUM(r.duration_minutes), 0)                    AS total_minutes,
           IFNULL(MAX(r.fee), 0)                                 AS max_fee
      FROM sys_user u
      JOIN parking_record r ON r.user_id = u.user_id AND r.status = 'finished'
     GROUP BY u.user_id, u.username, u.real_name, u.credit_score
     ORDER BY total_fee DESC, order_cnt DESC
     LIMIT v_limit;
END$$

DELIMITER ;

-- #####################################################################
-- 三、定时事件（EVENT）：每分钟自动清理超时预约
-- #####################################################################
SET GLOBAL event_scheduler = ON;

CREATE EVENT ev_expire_reservations
ON SCHEDULE EVERY 1 MINUTE
ON COMPLETION PRESERVE
ENABLE
COMMENT '每分钟自动将超时未入场的预约置为已过期（触发器负责释放车位并扣减信用分）'
DO CALL sp_expire_reservations(@ev_expired_cnt);