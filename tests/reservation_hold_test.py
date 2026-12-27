import sys,unittest
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'server'))
import app as server

class ReservationHoldTests(unittest.TestCase):
 def test_client_cannot_change_hold(self):
  with patch.object(server,'current_user',return_value={'user_id':5,'role':'owner'}), patch.object(server,'DB') as database:
   db=database.return_value.__enter__.return_value
   db.call.return_value=({'res_id':12,'code':0,'msg':'OK'},None)
   for value in [None,15,30,60,240,-1,'invalid']:
    with self.subTest(value=value):
     data={'space_id':1,'vehicle_id':3}
     if value is not None:data['hold_minutes']=value
     result=server.app.test_client().post('/api/reservations',json=data)
     self.assertEqual(result.status_code,200)
     self.assertEqual(db.call.call_args.args[1][-1],30)

if __name__=='__main__':unittest.main()
