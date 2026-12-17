# internationalization (i18n)
from __future__ import annotations
from pathlib import Path

from app_framework.i18n import (
    get_supported_locales,
    register_messages,
    register_messages_dir,
    t,
)
# from pymud.i18n.messages.i18n_chs import TRANSLATION as TRANSLATION_ZH_CN
# from pymud.i18n.messages.i18n_eng import TRANSLATION as TRANSLATION_EN_US


# def i18n_ListAvailableLanguages():
#     """
#     List all available languages.

#     This function checks all files in the `lang` directory for files starting with `i18n.` and ending with `.py`.
#     These files represent internationalization configurations for different languages. The default language is Simplified Chinese ("chs").

#     Returns:
#         list: A list containing all available language codes.
#     """
#     # Define the default language list, here the default language is Simplified Chinese
#     languages = []
#     # Define the directory where the language files are located
#     lang_dir = os.path.join(os.path.dirname(__file__), "lang")

#     # Check if the language directory exists. If it doesn't, return the default language list directly
#     if os.path.exists(lang_dir):
#         # Iterate through all files in the language directory
#         for filename in os.listdir(lang_dir):
#             # Check if the file starts with "i18n.", ends with ".py", and is not the default Simplified Chinese file
#             if filename.startswith("i18n_") and filename.endswith(".py"):
#                 # Extract the language code from the filename, removing "i18n." and ".py"
#                 language = filename[5:-3]
#                 # Add the extracted language code to the list of available languages
#                 languages.append(language)

#     if not languages:
#         languages.append("chs")

#     return languages


# def i18n_LoadLanguage(lang: str):
#     lang_file = os.path.join(os.path.dirname(__file__), "lang", f"i18n_{lang}.py")
#     if os.path.exists(lang_file):
#         modLang = importlib.import_module(f"pymud.lang.i18n_{lang}")
#         TRANS = modLang.__dict__["TRANSLATION"]
#         if isinstance(TRANS, dict):
#             from .settings import Settings

#             Settings.text.update(TRANS["text"])

#             if "docstring" in TRANS.keys():
#                 docstring = TRANS["docstring"]
#                 if isinstance(docstring, dict):
#                     if "Session" in docstring.keys():
#                         from .session import Session

#                         docstring_class_session = docstring["Session"]
#                         if isinstance(docstring_class_session, dict):
#                             for key, newdoc in docstring_class_session.items():
#                                 if hasattr(Session, key):
#                                     obj = getattr(Session, key)
#                                     obj.__doc__ = newdoc

#                     if "PyMudApp" in docstring.keys():
#                         from .pymud import PyMudApp

#                         docstring_class_pymudapp = docstring["PyMudApp"]
#                         if isinstance(docstring_class_pymudapp, dict):
#                             for key, newdoc in docstring_class_pymudapp.items():
#                                 if hasattr(PyMudApp, key):
#                                     obj = getattr(PyMudApp, key)
#                                     obj.__doc__ = newdoc

def register_python_language():
    """加载默认语言包（框架内置 zh-CN）"""
    register_messages_dir(Path(__file__).parent / "messages")
    # register_messages("zh-CN", TRANSLATION_ZH_CN["text"])
    # register_messages("en-US", TRANSLATION_EN_US["text"])


__ALL__ = [
    "register_python_language",
    "get_supported_locales",
    "t",
    "register_messages",
    "register_messages_dir",
]