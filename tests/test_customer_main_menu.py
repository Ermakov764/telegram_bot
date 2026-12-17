from bot.keyboards import main_menu_kb
from bot.customer_screen_kind import message_is_customer_apps_list


def test_customer_menu_has_two_rows_and_exact_labels():
    for unread, review in [(0, False), (12, True)]:
        keyboard = main_menu_kb('customer', customer_unread=unread, customer_review_pending=review)
        assert [[button.text for button in row] for row in keyboard.keyboard] == [
            ['Новая заявка', 'Мои заказы'], ['Оплата', 'Почта'],
        ]


def test_owner_retains_switch_below_customer_menu():
    keyboard = main_menu_kb('customer', can_switch_role=True)
    assert keyboard.keyboard[-1][0].text == 'Сменить роль'


def test_mail_is_navigation_and_screen():
    from bot.handlers.customer import _customer_main_menu_nav
    assert _customer_main_menu_nav('Почта')
    assert message_is_customer_apps_list('Почта\nВсе сообщения прочитаны.')
