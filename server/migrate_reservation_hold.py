"""Update reservation duration without modifying existing reservations."""
import datetime,json,re
from pathlib import Path
from db import BASE_DIR,get_admin_conn

def migrate():
 root=Path(BASE_DIR);conn=get_admin_conn()
 try:
  with conn.cursor() as cur:
   cur.execute('SHOW CREATE PROCEDURE sp_reserve_space');old=cur.fetchone()['Create Procedure']
   target=root/'backup'/('reservation_hold_before_'+datetime.datetime.now().strftime('%Y%m%d_%H%M%S')+'.json')
   target.write_text(json.dumps({'sp_reserve_space':old},ensure_ascii=False,indent=2),encoding='utf-8')
   source=(root/'database/02_procedures_triggers_events.sql').read_text(encoding='utf-8')
   sql=re.search(r'CREATE PROCEDURE sp_reserve_space\(.*?END\$\$',source,re.S).group(0)[:-2]
   cur.execute('DROP PROCEDURE sp_reserve_space')
   try:cur.execute(sql)
   except Exception:
    cur.execute(old);raise
   print('New reservations now have a fixed 30-minute hold; existing rows preserved.')
 finally:conn.close()

if __name__=='__main__':migrate()
