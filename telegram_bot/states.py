from aiogram.fsm.state import State, StatesGroup


class SearchForm(StatesGroup):
    waiting_for_region = State()
    waiting_for_query = State()
