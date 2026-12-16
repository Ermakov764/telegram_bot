"""Load a conversation collection only when domain code first accesses it."""
COLLECTIONS = ("manager_inbox", "executor_messages", "customer_inbox")


class ConversationCollection:
    def __set_name__(self, owner, name):
        self.name = name

    def __get__(self, instance, owner=None):
        if instance is None:
            return self
        deferred = instance.__dict__.get("_deferred_conversations", set())
        if self.name in deferred:
            from bot.crm_unit_of_work import current_working_set

            if current_working_set().state is not instance:
                raise RuntimeError("Conversation access belongs to another transaction")
            value = instance._conversation_loader(self.name)
            if self.name == "customer_inbox":
                value = {int(key): messages for key, messages in value.items()}
            instance.__dict__[self.name] = value
            deferred.remove(self.name)
        try:
            return instance.__dict__[self.name]
        except KeyError:
            raise AttributeError(f"Conversation collection {self.name!r} is not loaded") from None

    def __set__(self, instance, value):
        instance.__dict__.get("_deferred_conversations", set()).discard(self.name)
        instance.__dict__[self.name] = value


def defer_conversations(state, repository):
    state._deferred_conversations = set(COLLECTIONS)
    state._conversation_loader = repository.load_conversation
