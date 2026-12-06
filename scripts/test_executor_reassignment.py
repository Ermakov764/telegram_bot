#!/usr/bin/env python3
import tempfile
import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent.parent))
import bot.storage as storage
import bot.executor_offers as offers
from bot.config import settings

with tempfile.TemporaryDirectory() as tmp:
    storage.DATA_DIR=Path(tmp); storage.DATA_FILE=Path(tmp)/'store.json'
    st=storage.MemoryStore(); offers.store=st
    settings.executor_telegram_ids='3,4,5'; settings.allow_self_assignment=True
    st.roles={3:'executor',4:'executor',5:'executor'}; st.executor_paused=[5]
    order=storage.OrderDraft(id='order',application_id='app',customer_telegram_id=1,manager_telegram_id=2,executor_telegram_id=3,status='in_progress')
    st.orders[order.id]=order
    st.executor_offers=[{'id':'prior3','order_id':'order','executor_telegram_id':3,'status':'accepted'}, {'id':'prior4','order_id':'order','executor_telegram_id':4,'status':'expired'}]
    st.add_executor_message('order','manager',2,'старый чат')
    assert st.request_reassignment('order',4,'Причина')[0] is None
    assert st.request_reassignment('order',3,'Причина')[0] and order.status=='reassignment_pending'
    assert st.reassign_executor('order',4)[0] is None
    assert st.reassign_executor('order',2)[0] and order.status=='awaiting_executor'
    assert order.previous_executor_ids==[3] and order.assignment_version==1
    pending=[o for o in st.executor_offers if o.get('status')=='pending']
    assert len(pending)==1 and pending[0]['executor_telegram_id']==4
    assert st.accept_executor_offer(pending[0]['id'],executor_id=4)[0]
    assert [r['sender'] for r in st.executor_conversation_for('order',4)]==['system']
    st.add_executor_message('order','manager',2,'новый чат')
    assert [r['text'] for r in st.executor_conversation_for('order',4) if r['sender']=='manager']==['новый чат']
    assert st.executor_conversation_for('order',3)==[]
    assert len(st.executor_conversation('order'))==3
    loaded=storage.MemoryStore(); assert loaded.executor_paused==[5] and loaded.orders['order'].assignment_version==1
print('OK: pause, reassignment, offer eligibility and chat isolation')
