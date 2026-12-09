import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import tempfile
from pathlib import Path
import bot.storage as storage
from bot.config import settings
from bot.executor_offers import create_offers_for_order
with tempfile.TemporaryDirectory() as d:
 storage.DATA_DIR=Path(d)
 storage.DATA_FILE=Path(d)/'store.json'
 s=storage.MemoryStore()
 settings.executor_telegram_ids='3'
 s.roles[3]='executor'
 s.admin_executor_meta['3']={'work_limit':1}
 s.orders['active']=storage.OrderDraft(id='active',application_id='a',customer_telegram_id=9,status='in_progress',executor_telegram_id=3)
 s.orders['next']=storage.OrderDraft(id='next',application_id='b',customer_telegram_id=9,status='awaiting_executor')
 assert not create_offers_for_order(s,'next',save=False)
 s.executor_offers.append({'id':'old','order_id':'next','executor_telegram_id':3,'status':'pending'})
 assert not s.pending_offers_for_executor(3)
 assert s.accept_executor_offer('old',executor_id=3)[0] is None
 s.orders['active'].status='closed'
 assert len(s.pending_offers_for_executor(3))==1
 print('PASS: executor workload limit and stale offers')
