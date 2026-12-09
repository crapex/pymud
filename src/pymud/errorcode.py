from pymud.i18n import t

class ErrorCode:
    ERR_SESSION_NAME_DUPLICATED = 10001
    ERR_USER_PREF_KEY_INVALID = 10031
    ERR_USER_PREF_VALUE_TOO_LARGE = 10032
    ERR_TRIGGER_TEST_MODE_INVALID = 10033
    ERR_USER_PREF_NOT_FOUND = 20031
    ERR_SESSION_NOT_FOUND = 20032
    ERR_TRIGGER_NOT_FOUND = 20033

class ErrorMessage:
    ERR_SESSION_NAME_DUPLICATED = "pymud.session.create.error.session.name.duplicated"
    ERR_USER_PREF_KEY_INVALID = "pymud.user.pref.error.key.invalid"
    ERR_USER_PREF_VALUE_TOO_LARGE = "pymud.user.pref.error.value.too.large"
    ERR_TRIGGER_TEST_MODE_INVALID = "pymud.trigger.test.mode.invalid"
    ERR_USER_PREF_NOT_FOUND = "pymud.user.pref.error.not.found"
    ERR_SESSION_NOT_FOUND = "pymud.session.not.exists"
    ERR_TRIGGER_NOT_FOUND = "pymud.trigger.not.exists"
