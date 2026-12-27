"""Normalize numeric suffixes (A2/A02/A002 -> A02), preserving row IDs and history."""
import datetime
import json
import re
from pathlib import Path
from db import BASE_DIR, get_admin_conn


def normalize(value):
    value = value.strip().upper()
    match = re.search(r'[0-9]+$', value)
    if match:
        value = value[:match.start()] + str(int(match.group())).zfill(2)
    if not value or len(value) > 10:
        raise ValueError('Normalized space number must have 1-10 characters: ' + value)
    return value


def migrate():
    root = Path(BASE_DIR)
    source = (root/'database/02_procedures_triggers_events.sql').read_text(encoding='utf-8')
    definitions = {name: re.search(r'CREATE PROCEDURE '+name+r'\(.*?END\$\$', source, re.S).group(0)[:-2]
                   for name in ('sp_create_space','sp_update_space')}
    conn = get_admin_conn()
    try:
        with conn.cursor() as cur:
            cur.execute('SELECT space_id, space_no, version FROM parking_space ORDER BY space_id')
            rows = cur.fetchall()
            groups = {}
            for row in rows:
                groups.setdefault(normalize(row['space_no']), []).append(row)
            conflicts = {key: values for key,values in groups.items() if len(values)>1}
            if conflicts:
                raise RuntimeError('Existing equivalent numbers need manual resolution; no rows changed: '+json.dumps(conflicts,ensure_ascii=False))
            backup = {'spaces': rows, 'procedures': {}}
            for name in definitions:
                cur.execute('SHOW CREATE PROCEDURE '+name)
                backup['procedures'][name] = cur.fetchone()['Create Procedure']
            target = root/'backup'/('space_numbers_before_'+datetime.datetime.now().strftime('%Y%m%d_%H%M%S_%f')+'.json')
            target.write_text(json.dumps(backup,ensure_ascii=False,indent=2,default=str),encoding='utf-8')
            changed = 0
            conn.begin()
            try:
                for row in rows:
                    value = normalize(row['space_no'])
                    if value != row['space_no']:
                        cur.execute('UPDATE parking_space SET space_no=%s, version=version+1 WHERE space_id=%s', (value,row['space_id']))
                        changed += 1
                conn.commit()
            except Exception:
                conn.rollback()
                raise
            for name,sql in definitions.items():
                cur.execute('DROP PROCEDURE IF EXISTS '+name)
                try:
                    cur.execute(sql)
                except Exception:
                    cur.execute(backup['procedures'][name])
                    raise
            print('Migration complete; renamed',changed,'rows; backup:',target)
    finally:
        conn.close()


if __name__ == '__main__':
    migrate()
