"""Integration tests: isolated MySQL schemas; never modify business rows.

Run: python -m unittest tests.data_snapshot_test
Requires the configured admin account and an initialized parking_db.
"""
import sys
import tempfile
import unittest
import uuid
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'server'))
from db import BASE_DIR, CONFIG, get_admin_conn
from init_db import find_mysql, run_sql_file


class DataSnapshotTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.source = 'snapshot_test_source_' + uuid.uuid4().hex[:10]
        cls.target = 'snapshot_test_target_' + uuid.uuid4().hex[:10]
        cls.conn = get_admin_conn()
        cls.tables = ['sys_user', 'parking_zone', 'parking_space', 'vehicle',
                      'reservation', 'parking_record', 'operation_log']
        try:
            with cls.conn.cursor() as cur:
                cur.execute(f'CREATE DATABASE `{cls.source}`')
                for table in cls.tables:
                    cur.execute(f'CREATE TABLE `{cls.source}`.`{table}` LIKE parking_db.`{table}`')
                    cur.execute(f'INSERT INTO `{cls.source}`.`{table}` SELECT * FROM parking_db.`{table}` LIMIT 3')
            sql = (Path(BASE_DIR) / 'database/05_data_snapshots.sql').read_text(encoding='utf-8')
            # Test only tables/procedure, without installing a scheduled event or changing global settings.
            sql = sql.split('-- 使用安装连接')[0]
            sql = sql.replace('parking_backup', cls.target).replace('parking_db', cls.source)
            sql = sql.replace('parkgo_data_snapshot', cls.target)
            scratch = Path('D:/CodexData/work')
            scratch.mkdir(parents=True, exist_ok=True)
            with tempfile.TemporaryDirectory(dir=scratch, prefix='snapshot_test_') as temp:
                script = Path(temp) / 'install.sql'
                script.write_text(sql, encoding='utf-8')
                admin = CONFIG['admin_mysql']
                code, _, err = run_sql_file(find_mysql(), admin['host'], admin['port'],
                                           admin['user'], admin.get('password', ''), str(script))
                if code:
                    raise RuntimeError(err)
        except Exception:
            cls.tearDownClass()
            raise

    @classmethod
    def tearDownClass(cls):
        with cls.conn.cursor() as cur:
            cur.execute(f'DROP DATABASE IF EXISTS `{cls.target}`')
            cur.execute(f'DROP DATABASE IF EXISTS `{cls.source}`')
        cls.conn.close()

    def snapshot(self):
        with self.conn.cursor() as cur:
            cur.execute(f'CALL `{self.target}`.sp_create_data_snapshot(@snapshot_id)')
            while cur.nextset():
                pass
            cur.execute('SELECT @snapshot_id AS id')
            return cur.fetchone()['id']

    def batches(self):
        with self.conn.cursor() as cur:
            cur.execute(f'SELECT COUNT(*) AS n FROM `{self.target}`.snapshot_batch')
            return cur.fetchone()['n']

    def test_complete_snapshot_and_empty_table(self):
        with self.conn.cursor() as cur:
            cur.execute(f'DELETE FROM `{self.source}`.operation_log')
        snapshot_id = self.snapshot()
        with self.conn.cursor() as cur:
            cur.execute(f'SELECT * FROM `{self.target}`.snapshot_table WHERE snapshot_id=%s', (snapshot_id,))
            import json
            snapshots = {row['table_name']: row for row in cur.fetchall()}
            self.assertEqual(set(snapshots), set(self.tables))
            for table in self.tables:
                cur.execute(f'SELECT * FROM `{self.source}`.`{table}`')
                source_rows = cur.fetchall()
                data = json.loads(snapshots[table]['rows_json'])
                self.assertEqual(snapshots[table]['row_count'], len(source_rows))
                self.assertEqual(len(data), len(source_rows))
                cur.execute(f'SHOW COLUMNS FROM `{self.source}`.`{table}`')
                columns = {row['Field'] for row in cur.fetchall()}
                for row in data:
                    self.assertEqual(set(row), columns)
                if table == 'parking_space':
                    self.assertEqual({row['space_id']: float(row['hourly_rate']) for row in data},
                                     {row['space_id']: float(row['hourly_rate']) for row in source_rows})
            self.assertEqual(json.loads(snapshots['operation_log']['rows_json']), [])
            cur.execute(f'SELECT completed_at FROM `{self.target}`.snapshot_batch WHERE snapshot_id=%s', (snapshot_id,))
            self.assertIsNotNone(cur.fetchone()['completed_at'])

    def test_failure_rolls_back_batch_and_releases_lock(self):
        before = self.batches()
        with self.conn.cursor() as cur:
            cur.execute(f'RENAME TABLE `{self.source}`.operation_log TO `{self.source}`.saved_log')
        try:
            with self.assertRaises(Exception):
                self.snapshot()
            self.assertEqual(self.batches(), before)
        finally:
            with self.conn.cursor() as cur:
                cur.execute(f'RENAME TABLE `{self.source}`.saved_log TO `{self.source}`.operation_log')
        self.assertIsNotNone(self.snapshot())

    def test_overlapping_execution_rejected(self):
        holder = get_admin_conn()
        try:
            with holder.cursor() as cur:
                cur.execute('SELECT GET_LOCK(%s, 0)', (self.target,))
            before = self.batches()
            with self.assertRaisesRegex(Exception, 'already running'):
                self.snapshot()
            self.assertEqual(self.batches(), before)
        finally:
            with holder.cursor() as cur:
                cur.execute('SELECT RELEASE_LOCK(%s)', (self.target,))
            holder.close()


if __name__ == '__main__':
    unittest.main()
