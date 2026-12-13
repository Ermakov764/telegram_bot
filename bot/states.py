from aiogram.fsm.state import State, StatesGroup


class NewApplication(StatesGroup):
    work_type = State()
    topic = State()
    discipline = State()
    customer_deadline = State()
    deadline_time = State()
    deadline_confirm = State()
    edit_fields = State()
    complexity = State()
    positions = State()
    page_count = State()
    journal = State()
    part_titles = State()
    description = State()
    parts_count = State()
    attachments = State()
    confirm = State()


class WriteManager(StatesGroup):
    pick_app = State()
    text = State()


class ManagerReply(StatesGroup):
    app_id = State()
    customer_id = State()
    text = State()


class ManagerQuote(StatesGroup):
    app_id = State()
    customer_id = State()
    price = State()
    stages = State()
    requisites = State()


class ManagerChatRoom(StatesGroup):
    active = State()


class ManagerAdminMessage(StatesGroup):
    text = State()


class CustomerChatRoom(StatesGroup):
    active = State()


class PaymentReceipt(StatesGroup):
    waiting_file = State()


class EditApplication(StatesGroup):
    """Правка заявки заказчиком (только awaiting_price)."""

    topic = State()
    description = State()
    work_type = State()
    parts_count = State()


class CancelRequest(StatesGroup):
    """Заказчик описывает причину отмены оплаченного заказа."""

    reason = State()
