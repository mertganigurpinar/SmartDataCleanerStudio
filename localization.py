"""Interface text and the persisted language preference."""

from PyQt6.QtCore import QSettings

from english_strings import ENGLISH

LANGUAGES = (("tr", "Türkçe"), ("en", "English"))
_language = "tr"


def language_settings() -> QSettings:
    return QSettings("SmartDataCleanerStudio", "Preferences")


def preferred_language() -> str:
    choice = language_settings().value("language", "tr", type=str)
    return choice if choice in ("tr", "en") else "tr"


def set_language(language: str) -> None:
    global _language
    _language = language if language in ("tr", "en") else "tr"


def active_language() -> str:
    return _language


def save_language(language: str) -> bool:
    store = language_settings()
    store.setValue("language", language)
    store.sync()
    return store.status() == QSettings.Status.NoError


def _render(text: str, values: tuple[object, ...]) -> str:
    message = ENGLISH.get(text, text) if _language == "en" else text
    return message.format(*(retranslate(value) for value in values)) if values else message


class LocalizedText(str):
    """A rendered string that can be translated again after a language change."""

    def __new__(cls, text: str, *values: object):
        instance = super().__new__(cls, _render(text, values))
        instance.source = text
        instance.values = values
        return instance

    def __getnewargs__(self) -> tuple:
        return self.source, *self.values


def retranslate(value):
    if isinstance(value, LocalizedText):
        return _render(value.source, value.values)
    return value


def tr(text: str, *values: object) -> LocalizedText:
    if isinstance(text, LocalizedText) and not values:
        return LocalizedText(text.source, *text.values)
    return LocalizedText(text, *values)
