"""Update persistent widgets without replacing them or resetting their state."""

from functools import partial

from localization import tr


class TextBindings:
    def __init__(self):
        self._bindings = []

    def bind(self, setter, text):
        self._bindings.append((setter, text))
        setter(tr(text))

    def add_choice(self, combo, text, value):
        index = combo.count()
        combo.addItem("", value)
        self.bind(partial(combo.setItemText, index), text)

    def add_action(self, menu, text, callback):
        action = menu.addAction("", callback)
        self.bind(action.setText, text)
        return action

    def refresh(self):
        for setter, text in self._bindings:
            setter(tr(text))
