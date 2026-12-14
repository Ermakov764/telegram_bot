"""HTTP adapters for shared domain input validation."""
from bot import domain_validators
from bot.api_errors import call_domain, _API_CONTRACT_ERROR_CODES


def require(condition, text, status=422):
    return call_domain(domain_validators.require, condition, text, _API_CONTRACT_ERROR_CODES[status])


def money_integer(value, label, *, minimum=0, maximum=49_999_999):
    return call_domain(domain_validators.money_integer, value, label, minimum=minimum, maximum=maximum)


def telegram_id(value, label="ID"):
    return call_domain(domain_validators.telegram_id, value, label)


def date_value(value, label):
    return call_domain(domain_validators.date_value, value, label)


def text_value(payload, key, label, *, limit=4000):
    return call_domain(domain_validators.text_value, payload, key, label, limit=limit)
