"""Add fixed zone prefixes without changing existing space IDs or business rows."""
import datetime,json,re
from pathlib import Path
from db import BASE_DIR,get_admin_conn

def migrate():
 root=Path(BASE_DIR);conn=get_admin_conn()
 try:
  with conn.cursor() as cur:
   cur.execute('SELECT zone_id,zone_name FROM parking_zone ORDER BY zone_id');zones=cur.fetchall()
   backup={'zones':zones,'procedures':{}}
   source=(root/'database/02_procedures_triggers_events.sql').read_text(encoding='utf-8')
   names=['sp_create_zone','sp_create_space','sp_update_space']
   for name in names:
    cur.execute('SHOW CREATE PROCEDURE '+name);backup['procedures'][name]=cur.fetchone()['Create Procedure']
   target=root/'backup'/('zone_codes_before_'+datetime.datetime.now().strftime('%Y%m%d_%H%M%S')+'.json')
   target.write_text(json.dumps(backup,ensure_ascii=False,default=str,indent=2),encoding='utf-8')
   cur.execute("SHOW COLUMNS FROM parking_zone LIKE 'zone_code'")
   if not cur.fetchone():
    cur.execute('ALTER TABLE parking_zone ADD COLUMN zone_code VARCHAR(8) NULL, ADD UNIQUE KEY uk_zone_code (zone_code)')
   cur.execute("UPDATE parking_zone SET zone_code=IFNULL(NULLIF(REPLACE(IFNULL(REGEXP_SUBSTR(UPPER(TRIM(zone_name)), '^[A-Z]{1,8}区'), ''), '区', ''), ''),CONCAT('Z',CONV(zone_id,10,36))) WHERE zone_code IS NULL")
   for name in names:
    sql=re.search(r'CREATE PROCEDURE '+name+r'\(.*?END\$\$',source,re.S).group(0)[:-2]
    cur.execute('DROP PROCEDURE IF EXISTS '+name)
    try:cur.execute(sql)
    except Exception:
     cur.execute(backup['procedures'][name]);raise
   cur.execute('SELECT zone_id,zone_code FROM parking_zone');print('Zone codes:',cur.fetchall())
 finally:conn.close()

if __name__=='__main__':migrate()
