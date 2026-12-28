-- SQL 数据快照：独立库保存七张业务表的数据，不替代 mysqldump 完整备份。
-- 可在已有数据库上单独执行；不会删除业务数据或已有快照。
SET NAMES utf8mb4;
CREATE DATABASE IF NOT EXISTS parking_backup CHARACTER SET utf8mb4 COLLATE utf8mb4_0900_ai_ci;
USE parking_backup;

CREATE TABLE IF NOT EXISTS snapshot_batch (
    snapshot_id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT PRIMARY KEY,
    started_at DATETIME(6) NOT NULL,
    completed_at DATETIME(6) NULL,
    source_schema VARCHAR(64) NOT NULL DEFAULT 'parking_db',
    schema_version INT NOT NULL DEFAULT 1,
    created_by VARCHAR(288) NOT NULL
) ENGINE=InnoDB COMMENT='完整提交的业务数据快照批次';

CREATE TABLE IF NOT EXISTS snapshot_table (
    snapshot_id BIGINT UNSIGNED NOT NULL,
    table_name VARCHAR(64) NOT NULL,
    row_count BIGINT UNSIGNED NOT NULL,
    rows_json JSON NOT NULL,
    PRIMARY KEY (snapshot_id, table_name),
    CONSTRAINT fk_snapshot_batch FOREIGN KEY (snapshot_id)
        REFERENCES snapshot_batch(snapshot_id) ON DELETE CASCADE
) ENGINE=InnoDB COMMENT='每批每表一个JSON数组，保留字段名、原主键和NULL';

DROP EVENT IF EXISTS ev_daily_data_snapshot;
DROP PROCEDURE IF EXISTS sp_create_data_snapshot;
DELIMITER $$
CREATE PROCEDURE sp_create_data_snapshot(OUT p_snapshot_id BIGINT UNSIGNED)
SQL SECURITY DEFINER
BEGIN
    DECLARE v_rows JSON;
    DECLARE v_lock INT DEFAULT 0;
    DECLARE EXIT HANDLER FOR SQLEXCEPTION
    BEGIN
        ROLLBACK;
        IF v_lock = 1 THEN DO RELEASE_LOCK('parkgo_data_snapshot'); END IF;
        SET p_snapshot_id = NULL;
        RESIGNAL;
    END;

    SET p_snapshot_id = NULL;
    SELECT GET_LOCK('parkgo_data_snapshot', 0) INTO v_lock;
    IF v_lock IS NULL OR v_lock <> 1 THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'A data snapshot is already running';
    END IF;
    -- 普通 SELECT ... INTO 在同一RR快照读取；避免 INSERT SELECT 对源业务表加锁。
    -- 请在独立连接、无外层事务时调用。本过程自行控制事务。
    SET TRANSACTION ISOLATION LEVEL REPEATABLE READ;
    START TRANSACTION WITH CONSISTENT SNAPSHOT;
    INSERT INTO snapshot_batch(started_at, created_by) VALUES (NOW(6), USER());
    SET p_snapshot_id = LAST_INSERT_ID();

    SELECT COALESCE(JSON_ARRAYAGG(JSON_OBJECT(
        'user_id',user_id,'username',username,'password_hash',password_hash,'salt',salt,
        'real_name',real_name,'phone',phone,'role',role,'credit_score',credit_score,
        'status',status,'created_at',created_at)), JSON_ARRAY()) INTO v_rows FROM parking_db.sys_user;
    INSERT INTO snapshot_table VALUES (p_snapshot_id,'sys_user',JSON_LENGTH(v_rows),v_rows);

    SELECT COALESCE(JSON_ARRAYAGG(JSON_OBJECT(
        'zone_id',zone_id,'floor_level',floor_level,'zone_code',zone_code,'zone_name',zone_name,
        'location_desc',location_desc,'lng',lng,'lat',lat,'created_at',created_at)), JSON_ARRAY())
        INTO v_rows FROM parking_db.parking_zone;
    INSERT INTO snapshot_table VALUES (p_snapshot_id,'parking_zone',JSON_LENGTH(v_rows),v_rows);

    SELECT COALESCE(JSON_ARRAYAGG(JSON_OBJECT(
        'space_id',space_id,'zone_id',zone_id,'floor_level',floor_level,'space_no',space_no,
        'space_type',space_type,'status',status,'hourly_rate',hourly_rate,'version',version,
        'created_at',created_at,'updated_at',updated_at)), JSON_ARRAY()) INTO v_rows FROM parking_db.parking_space;
    INSERT INTO snapshot_table VALUES (p_snapshot_id,'parking_space',JSON_LENGTH(v_rows),v_rows);

    SELECT COALESCE(JSON_ARRAYAGG(JSON_OBJECT(
        'vehicle_id',vehicle_id,'user_id',user_id,'plate_no',plate_no,'vehicle_type',vehicle_type,
        'brand',brand,'color',color,'created_at',created_at)), JSON_ARRAY()) INTO v_rows FROM parking_db.vehicle;
    INSERT INTO snapshot_table VALUES (p_snapshot_id,'vehicle',JSON_LENGTH(v_rows),v_rows);

    SELECT COALESCE(JSON_ARRAYAGG(JSON_OBJECT(
        'res_id',res_id,'user_id',user_id,'space_id',space_id,'vehicle_id',vehicle_id,
        'plate_no',plate_no,'start_time',start_time,'expire_time',expire_time,
        'status',status,'created_at',created_at)), JSON_ARRAY()) INTO v_rows FROM parking_db.reservation;
    INSERT INTO snapshot_table VALUES (p_snapshot_id,'reservation',JSON_LENGTH(v_rows),v_rows);

    SELECT COALESCE(JSON_ARRAYAGG(JSON_OBJECT(
        'record_id',record_id,'user_id',user_id,'space_id',space_id,'vehicle_id',vehicle_id,
        'res_id',res_id,'plate_no',plate_no,'entry_time',entry_time,'exit_time',exit_time,
        'duration_minutes',duration_minutes,'fee',fee,'status',status,'pay_status',pay_status,
        'created_at',created_at)), JSON_ARRAY()) INTO v_rows FROM parking_db.parking_record;
    INSERT INTO snapshot_table VALUES (p_snapshot_id,'parking_record',JSON_LENGTH(v_rows),v_rows);

    SELECT COALESCE(JSON_ARRAYAGG(JSON_OBJECT(
        'log_id',log_id,'user_id',user_id,'actor',actor,'action_type',action_type,
        'detail',detail,'created_at',created_at)), JSON_ARRAY()) INTO v_rows FROM parking_db.operation_log;
    INSERT INTO snapshot_table VALUES (p_snapshot_id,'operation_log',JSON_LENGTH(v_rows),v_rows);

    UPDATE snapshot_batch SET completed_at=NOW(6) WHERE snapshot_id=p_snapshot_id;
    COMMIT;
    DO RELEASE_LOCK('parkgo_data_snapshot');
END$$
DELIMITER ;

-- 使用安装连接的MySQL时区；下一天01:00开始，完整文件备份另由用户手动触发。
SET GLOBAL event_scheduler = ON;
CREATE EVENT ev_daily_data_snapshot
ON SCHEDULE EVERY 1 DAY
STARTS (CURRENT_DATE + INTERVAL 1 DAY + INTERVAL 1 HOUR)
ON COMPLETION PRESERVE
ENABLE
COMMENT 'Daily SQL-only snapshot of seven parking_db business tables'
DO CALL parking_backup.sp_create_data_snapshot(@daily_snapshot_id);

-- 不向应用角色授权；其 parking_db.* 权限不会扩展到本库。
