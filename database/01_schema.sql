-- =====================================================================
-- 智慧停车管理系统（ParkGo）· 01 数据库结构定义脚本
-- 数据库：parking_db        引擎：InnoDB        字符集：utf8mb4
-- 执行方式：mysql -u root -p --default-character-set=utf8mb4 < 01_schema.sql
-- 说明：本脚本会重建 parking_db，请勿在生产数据上直接执行
-- =====================================================================

SET NAMES utf8mb4;
SET FOREIGN_KEY_CHECKS = 0;

DROP DATABASE IF EXISTS parking_db;
CREATE DATABASE parking_db
    DEFAULT CHARACTER SET utf8mb4
    DEFAULT COLLATE utf8mb4_0900_ai_ci;
USE parking_db;

-- ---------------------------------------------------------------------
-- 1. 用户表 sys_user（车主 / 管理员共用）
-- ---------------------------------------------------------------------
CREATE TABLE sys_user (
    user_id       INT UNSIGNED     NOT NULL AUTO_INCREMENT COMMENT '用户ID',
    username      VARCHAR(30)      NOT NULL                COMMENT '登录名',
    password_hash CHAR(64)         NOT NULL                COMMENT 'SHA-256(盐值+明文)',
    salt          VARCHAR(16)      NOT NULL                COMMENT '随机盐值',
    real_name     VARCHAR(30)      NOT NULL                COMMENT '真实姓名',
    phone         CHAR(11)         NOT NULL                COMMENT '手机号',
    role          ENUM('owner','admin') NOT NULL DEFAULT 'owner' COMMENT '角色：owner 车主 / admin 管理员',
    credit_score  INT              NOT NULL DEFAULT 100    COMMENT '信用分（违约预约扣分）',
    status        TINYINT          NOT NULL DEFAULT 1      COMMENT '账号状态：1 正常 / 0 禁用',
    created_at    DATETIME         NOT NULL DEFAULT CURRENT_TIMESTAMP COMMENT '注册时间',
    PRIMARY KEY (user_id),
    UNIQUE KEY uk_user_username (username),
    CONSTRAINT chk_user_credit CHECK (credit_score BETWEEN 0 AND 150)
) ENGINE = InnoDB COMMENT = '用户表';

-- ---------------------------------------------------------------------
-- 2. 停车区域表 parking_zone
-- ---------------------------------------------------------------------
CREATE TABLE parking_zone (
    zone_id       INT UNSIGNED     NOT NULL AUTO_INCREMENT COMMENT '区域ID',
    floor_level   SMALLINT         NOT NULL DEFAULT 0 COMMENT '区域所属楼层',
    zone_code     VARCHAR(8)       NULL COMMENT '固定区域标识，用作车位编号前缀',
    zone_name     VARCHAR(30)      NOT NULL                COMMENT '区域名称',
    location_desc VARCHAR(100)     NOT NULL DEFAULT ''     COMMENT '位置描述',
    lng           DECIMAL(10,7)    NULL                    COMMENT '地图经度（GCJ-02，可空=未定位）',
    lat           DECIMAL(10,7)    NULL                    COMMENT '地图纬度（GCJ-02，可空=未定位）',
    created_at    DATETIME         NOT NULL DEFAULT CURRENT_TIMESTAMP COMMENT '创建时间',
    PRIMARY KEY (zone_id),
    UNIQUE KEY uk_zone_code (zone_code),
    UNIQUE KEY uk_zone_name (zone_name)
) ENGINE = InnoDB COMMENT = '停车区域表';

-- ---------------------------------------------------------------------
-- 3. 车位表 parking_space
--    status 状态机：free(空闲) -> reserved(已预约) -> occupied(占用) -> free
--                   free <-> maintenance(维护)
--    状态只能由预约/占用/离场流程（触发器）或维护开关（版本号乐观锁）修改
-- ---------------------------------------------------------------------
CREATE TABLE parking_space (
    space_id     INT UNSIGNED      NOT NULL AUTO_INCREMENT COMMENT '车位ID',
    zone_id      INT UNSIGNED      NOT NULL                COMMENT '所属区域',
    floor_level  SMALLINT         NOT NULL DEFAULT 0      COMMENT '楼层：0 地面，-1 地下一层，1 地上一层',
    space_no     VARCHAR(10)       NOT NULL                COMMENT '车位编号，如 A01',
    space_type   ENUM('normal','new_energy','accessible','vip') NOT NULL DEFAULT 'normal'
                                                           COMMENT '类型：普通/新能源/无障碍/VIP',
    status       ENUM('free','reserved','occupied','maintenance') NOT NULL DEFAULT 'free'
                                                           COMMENT '状态：空闲/已预约/占用/维护',
    hourly_rate  DECIMAL(6,2)      NOT NULL DEFAULT 5.00   COMMENT '每小时费率（元）',
    version      INT UNSIGNED      NOT NULL DEFAULT 0      COMMENT '乐观锁版本号',
    created_at   DATETIME          NOT NULL DEFAULT CURRENT_TIMESTAMP COMMENT '创建时间',
    updated_at   DATETIME          NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP COMMENT '更新时间',
    PRIMARY KEY (space_id),
    UNIQUE KEY uk_space_no (space_no),
    KEY idx_space_zone_status (zone_id, status),
    KEY idx_space_status_type (status, space_type),
    CONSTRAINT fk_space_zone FOREIGN KEY (zone_id) REFERENCES parking_zone (zone_id)
        ON DELETE RESTRICT ON UPDATE CASCADE,
    CONSTRAINT chk_space_rate CHECK (hourly_rate >= 0)
) ENGINE = InnoDB COMMENT = '车位表';

-- ---------------------------------------------------------------------
-- 4. 车辆表 vehicle（一个用户可绑定多辆车）
-- ---------------------------------------------------------------------
CREATE TABLE vehicle (
    vehicle_id   INT UNSIGNED      NOT NULL AUTO_INCREMENT COMMENT '车辆ID',
    user_id      INT UNSIGNED      NOT NULL                COMMENT '所属用户',
    plate_no     VARCHAR(10)       NOT NULL                COMMENT '车牌号',
    vehicle_type ENUM('normal','new_energy') NOT NULL DEFAULT 'normal' COMMENT '车辆类型：燃油车/新能源',
    brand        VARCHAR(30)       NOT NULL DEFAULT ''     COMMENT '品牌型号',
    color        VARCHAR(20)       NOT NULL DEFAULT ''     COMMENT '颜色',
    created_at   DATETIME          NOT NULL DEFAULT CURRENT_TIMESTAMP COMMENT '绑定时间',
    PRIMARY KEY (vehicle_id),
    UNIQUE KEY uk_vehicle_plate (plate_no),
    KEY idx_vehicle_user (user_id),
    CONSTRAINT fk_vehicle_user FOREIGN KEY (user_id) REFERENCES sys_user (user_id)
        ON DELETE CASCADE ON UPDATE CASCADE
) ENGINE = InnoDB COMMENT = '车辆表';

-- ---------------------------------------------------------------------
-- 5. 预约表 reservation
--    status：pending(待使用) -> used(已核销) / cancelled(已取消) / expired(已过期)
-- ---------------------------------------------------------------------
CREATE TABLE reservation (
    res_id       BIGINT UNSIGNED   NOT NULL AUTO_INCREMENT COMMENT '预约单号',
    user_id      INT UNSIGNED      NOT NULL                COMMENT '预约用户',
    space_id     INT UNSIGNED      NOT NULL                COMMENT '预约车位',
    vehicle_id   INT UNSIGNED      NOT NULL                COMMENT '预约车辆',
    plate_no     VARCHAR(10)       NOT NULL                COMMENT '车牌号（冗余，便于查询）',
    start_time   DATETIME          NOT NULL                COMMENT '预约开始时间',
    expire_time  DATETIME          NOT NULL                COMMENT '保留截止时间',
    status       ENUM('pending','used','cancelled','expired') NOT NULL DEFAULT 'pending' COMMENT '预约状态',
    created_at   DATETIME          NOT NULL DEFAULT CURRENT_TIMESTAMP COMMENT '创建时间',
    PRIMARY KEY (res_id),
    KEY idx_res_user_status (user_id, status),
    KEY idx_res_space_status (space_id, status),
    KEY idx_res_expire (status, expire_time),
    CONSTRAINT fk_res_user    FOREIGN KEY (user_id)    REFERENCES sys_user (user_id)      ON DELETE RESTRICT ON UPDATE CASCADE,
    CONSTRAINT fk_res_space   FOREIGN KEY (space_id)   REFERENCES parking_space (space_id) ON DELETE RESTRICT ON UPDATE CASCADE,
    CONSTRAINT fk_res_vehicle FOREIGN KEY (vehicle_id) REFERENCES vehicle (vehicle_id)     ON DELETE RESTRICT ON UPDATE CASCADE,
    CONSTRAINT chk_res_time CHECK (expire_time > start_time)
) ENGINE = InnoDB COMMENT = '车位预约表';

-- ---------------------------------------------------------------------
-- 6. 停车（占用）记录表 parking_record
--    status：parking(停车中) -> finished(已结束)；fee 由 BEFORE UPDATE 触发器计算
-- ---------------------------------------------------------------------
CREATE TABLE parking_record (
    record_id        BIGINT UNSIGNED NOT NULL AUTO_INCREMENT COMMENT '停车记录号',
    user_id          INT UNSIGNED    NOT NULL                COMMENT '停车用户',
    space_id         INT UNSIGNED    NOT NULL                COMMENT '车位',
    vehicle_id       INT UNSIGNED    NOT NULL                COMMENT '车辆',
    res_id           BIGINT UNSIGNED NULL                    COMMENT '关联预约单（临时停车为 NULL）',
    plate_no         VARCHAR(10)     NOT NULL                COMMENT '车牌号（由触发器从车辆表回填）',
    entry_time       DATETIME        NOT NULL                COMMENT '入场时间',
    exit_time        DATETIME        NULL                    COMMENT '离场时间',
    duration_minutes INT UNSIGNED    NULL                    COMMENT '停车分钟数（触发器计算）',
    fee              DECIMAL(10,2)   NOT NULL DEFAULT 0.00   COMMENT '停车费（触发器计算）',
    status           ENUM('parking','finished') NOT NULL DEFAULT 'parking' COMMENT '记录状态',
    pay_status       ENUM('unpaid','paid') NOT NULL DEFAULT 'unpaid'       COMMENT '缴费状态',
    created_at       DATETIME        NOT NULL DEFAULT CURRENT_TIMESTAMP    COMMENT '创建时间',
    PRIMARY KEY (record_id),
    KEY idx_rec_user_status (user_id, status),
    KEY idx_rec_space_status (space_id, status),
    KEY idx_rec_exit_time (exit_time),
    CONSTRAINT fk_rec_user    FOREIGN KEY (user_id)    REFERENCES sys_user (user_id)      ON DELETE RESTRICT ON UPDATE CASCADE,
    CONSTRAINT fk_rec_space   FOREIGN KEY (space_id)   REFERENCES parking_space (space_id) ON DELETE RESTRICT ON UPDATE CASCADE,
    CONSTRAINT fk_rec_vehicle FOREIGN KEY (vehicle_id) REFERENCES vehicle (vehicle_id)     ON DELETE RESTRICT ON UPDATE CASCADE,
    CONSTRAINT fk_rec_res     FOREIGN KEY (res_id)     REFERENCES reservation (res_id)     ON DELETE SET NULL ON UPDATE CASCADE,
    CONSTRAINT chk_rec_fee CHECK (fee >= 0)
) ENGINE = InnoDB COMMENT = '停车（占用）记录表';

-- ---------------------------------------------------------------------
-- 7. 操作日志表 operation_log（主要由触发器写入，用于审计）
-- ---------------------------------------------------------------------
CREATE TABLE operation_log (
    log_id      BIGINT UNSIGNED NOT NULL AUTO_INCREMENT COMMENT '日志ID',
    user_id     INT UNSIGNED    NULL                    COMMENT '相关用户（系统动作为 NULL）',
    actor       VARCHAR(64)     NOT NULL DEFAULT 'system' COMMENT '数据库执行者（CURRENT_USER）',
    action_type VARCHAR(30)     NOT NULL                COMMENT '动作类型',
    detail      VARCHAR(500)    NOT NULL DEFAULT ''     COMMENT '描述',
    created_at  DATETIME        NOT NULL DEFAULT CURRENT_TIMESTAMP COMMENT '时间',
    PRIMARY KEY (log_id),
    KEY idx_log_action (action_type, created_at),
    KEY idx_log_time (created_at)
) ENGINE = InnoDB COMMENT = '操作日志表（审计）';

-- =====================================================================
-- 视图定义
-- =====================================================================

-- 视图1：车位实时状态视图（车位 + 区域 + 当前预约人 / 当前停车人）
CREATE OR REPLACE VIEW v_space_status AS
SELECT
    s.space_id,
    s.space_no,
    s.floor_level,
    s.space_type,
    s.status,
    s.hourly_rate,
    s.version,
    s.zone_id,
    z.zone_name,
    z.location_desc,
    r.res_id                                    AS active_res_id,
    r.user_id                                   AS res_user_id,
    r.expire_time                               AS res_expire_time,
    p.record_id                                 AS active_record_id,
    p.user_id                                   AS park_user_id,
    p.entry_time                                AS park_entry_time,
    CASE WHEN CHAR_LENGTH(p.plate_no) >= 4
         THEN CONCAT(LEFT(p.plate_no, 2), '****', RIGHT(p.plate_no, 1))
         ELSE p.plate_no END                    AS park_plate_no  -- 脱敏：鄂A****5
FROM parking_space s
JOIN parking_zone z ON z.zone_id = s.zone_id
LEFT JOIN reservation   r ON r.space_id = s.space_id AND r.status = 'pending'
LEFT JOIN parking_record p ON p.space_id = s.space_id AND p.status = 'parking';

-- 视图2：各区域车位统计视图（剩余车位看板）
CREATE OR REPLACE VIEW v_space_summary AS
SELECT
    z.zone_id,
    z.zone_name,
    z.location_desc,
    COUNT(s.space_id)                                                          AS total_cnt,
    SUM(CASE WHEN s.status = 'free'        THEN 1 ELSE 0 END)                  AS free_cnt,
    SUM(CASE WHEN s.status = 'reserved'    THEN 1 ELSE 0 END)                  AS reserved_cnt,
    SUM(CASE WHEN s.status = 'occupied'    THEN 1 ELSE 0 END)                  AS occupied_cnt,
    SUM(CASE WHEN s.status = 'maintenance' THEN 1 ELSE 0 END)                  AS maintenance_cnt,
    ROUND(SUM(CASE WHEN s.status = 'free' THEN 1 ELSE 0 END) /
          GREATEST(COUNT(s.space_id), 1) * 100, 1)                              AS free_rate
FROM parking_zone z
LEFT JOIN parking_space s ON s.zone_id = z.zone_id
GROUP BY z.zone_id, z.zone_name, z.location_desc;

-- 视图3：正在停车的车辆视图（含实时预估费用）
CREATE OR REPLACE VIEW v_active_parking AS
SELECT
    p.record_id,
    p.user_id,
    u.username,
    u.real_name,
    CASE WHEN CHAR_LENGTH(u.phone) = 11
         THEN CONCAT(LEFT(u.phone, 3), '****', RIGHT(u.phone, 4))
         ELSE u.phone END                       AS phone,        -- 脱敏：138****0001
    CASE WHEN CHAR_LENGTH(p.plate_no) >= 4
         THEN CONCAT(LEFT(p.plate_no, 2), '****', RIGHT(p.plate_no, 1))
         ELSE p.plate_no END                    AS plate_no,     -- 脱敏：鄂A****5
    p.entry_time,
    p.res_id,
    s.space_id,
    s.space_no,
    s.space_type,
    s.hourly_rate,
    z.zone_name,
    TIMESTAMPDIFF(MINUTE, p.entry_time, NOW()) AS parked_minutes,
    CASE
        WHEN TIMESTAMPDIFF(MINUTE, p.entry_time, NOW()) <= 15 THEN 0.00
        ELSE ROUND(s.hourly_rate * CEIL((TIMESTAMPDIFF(MINUTE, p.entry_time, NOW()) - 15) / 60), 2)
    END AS estimated_fee
FROM parking_record p
JOIN sys_user     u ON u.user_id = p.user_id
JOIN parking_space s ON s.space_id = p.space_id
JOIN parking_zone  z ON z.zone_id = s.zone_id
WHERE p.status = 'parking';

-- 视图4：每日营收统计视图（已结束的停车记录）
CREATE OR REPLACE VIEW v_daily_revenue AS
SELECT
    DATE(exit_time)                          AS stat_date,
    COUNT(*)                                 AS order_cnt,
    SUM(fee)                                 AS total_fee,
    ROUND(AVG(fee), 2)                       AS avg_fee,
    ROUND(AVG(duration_minutes), 1)          AS avg_minutes,
    SUM(duration_minutes) / 60.0             AS total_hours
FROM parking_record
WHERE status = 'finished' AND exit_time IS NOT NULL
GROUP BY DATE(exit_time);

-- =====================================================================
-- 敏感信息脱敏视图（供报表 / 只读账号使用，不暴露明文手机号与完整车牌）
-- 应用仍直接查询原表用于本人资料编辑与管理员按需查看明文；
-- 前端与 API 默认返回脱敏值，需明文时走专用授权接口。
-- =====================================================================

-- 视图5：用户脱敏清单（报表 / 只读账号可使用）
CREATE OR REPLACE VIEW v_user_masked AS
SELECT
    u.user_id,
    u.username,
    u.real_name,
    CASE WHEN CHAR_LENGTH(u.phone) = 11
         THEN CONCAT(LEFT(u.phone, 3), '****', RIGHT(u.phone, 4))
         ELSE u.phone END                       AS phone,
    u.role,
    u.credit_score,
    u.status,
    u.created_at
FROM sys_user u;

-- 视图6：预约记录脱敏清单
CREATE OR REPLACE VIEW v_reservation_masked AS
SELECT
    r.res_id,
    r.user_id,
    u.username,
    u.real_name,
    CASE WHEN CHAR_LENGTH(u.phone) = 11
         THEN CONCAT(LEFT(u.phone, 3), '****', RIGHT(u.phone, 4))
         ELSE u.phone END                       AS phone,
    r.space_id,
    s.space_no,
    z.zone_name,
    CASE WHEN CHAR_LENGTH(r.plate_no) >= 4
         THEN CONCAT(LEFT(r.plate_no, 2), '****', RIGHT(r.plate_no, 1))
         ELSE r.plate_no END                    AS plate_no,
    r.start_time,
    r.expire_time,
    r.status,
    r.created_at
FROM reservation r
JOIN sys_user     u ON u.user_id = r.user_id
JOIN parking_space s ON s.space_id = r.space_id
JOIN parking_zone  z ON z.zone_id = s.zone_id;

-- 视图7：停车记录脱敏清单
CREATE OR REPLACE VIEW v_parking_record_masked AS
SELECT
    p.record_id,
    p.user_id,
    u.username,
    u.real_name,
    CASE WHEN CHAR_LENGTH(u.phone) = 11
         THEN CONCAT(LEFT(u.phone, 3), '****', RIGHT(u.phone, 4))
         ELSE u.phone END                       AS phone,
    p.space_id,
    s.space_no,
    z.zone_name,
    CASE WHEN CHAR_LENGTH(p.plate_no) >= 4
         THEN CONCAT(LEFT(p.plate_no, 2), '****', RIGHT(p.plate_no, 1))
         ELSE p.plate_no END                    AS plate_no,
    p.res_id,
    p.entry_time,
    p.exit_time,
    p.duration_minutes,
    p.fee,
    p.status,
    p.pay_status
FROM parking_record p
JOIN sys_user      u ON u.user_id = p.user_id
JOIN parking_space s ON s.space_id = p.space_id
JOIN parking_zone  z ON z.zone_id = s.zone_id;

SET FOREIGN_KEY_CHECKS = 1;