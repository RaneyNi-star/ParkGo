"""Move floor ownership to zones; preserve space IDs and refuse ambiguous multi-floor zones."""
import datetime,json,re
from pathlib import Path
from db import BASE_DIR,get_admin_conn

def migrate():
 root=Path(BASE_DIR);conn=get_admin_conn()
 try:
  with conn.cursor() as cur:
   cur.execute('SELECT zone_id, COUNT(DISTINCT floor_level) AS cnt FROM parking_space GROUP BY zone_id HAVING cnt>1')
   if cur.fetchall(): raise RuntimeError('Some zones span multiple floors. Split these zones before migration; no data changed.')
   names=['sp_create_zone','sp_update_zone','sp_create_space','sp_update_space'];backup={}
   for name in names:
    cur.execute('SHOW CREATE PROCEDURE '+name);backup[name]=cur.fetchone()['Create Procedure']
   cur.execute('SELECT * FROM parking_zone');backup['zones']=cur.fetchall()
   target=root/'backup'/('zone_floors_before_'+datetime.datetime.now().strftime('%Y%m%d_%H%M%S')+'.json')
   target.write_text(json.dumps(backup,ensure_ascii=False,default=str,indent=2),encoding='utf-8')
   cur.execute("SHOW COLUMNS FROM parking_zone LIKE 'floor_level'")
   if not cur.fetchone():
    cur.execute('ALTER TABLE parking_zone ADD COLUMN floor_level SMALLINT NOT NULL DEFAULT 0')
    cur.execute('UPDATE parking_zone z JOIN (SELECT zone_id,MIN(floor_level) AS floor_level FROM parking_space GROUP BY zone_id) s ON z.zone_id=s.zone_id SET z.floor_level=s.floor_level')
   source=(root/'database/02_procedures_triggers_events.sql').read_text(encoding='utf-8')
   for name in names:
    sql=re.search(r'CREATE PROCEDURE '+name+r'\(.*?END\$\$',source,re.S).group(0)[:-2]
    cur.execute('DROP PROCEDURE IF EXISTS '+name)
    try:cur.execute(sql)
    except Exception:
     cur.execute(backup[name]);raise
   print('Zone floor migration complete; existing floor assignments retained.')
 finally:conn.close()

if __name__=='__main__':migrate()
