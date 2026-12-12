from pymud.i18n import t

class ErrorCode:
    ERR_SESSION_NAME_DUPLICATED = 10001
    ERR_USER_PREF_KEY_INVALID = 10031
    ERR_USER_PREF_VALUE_TOO_LARGE = 10032
    ERR_TRIGGER_TEST_MODE_INVALID = 10033
    ERR_SQLITE_REQUEST_INVALID = 10034
    ERR_SQLITE_FILTER_INVALID = 10035
    ERR_USER_PREF_NOT_FOUND = 20031
    ERR_SESSION_NOT_FOUND = 20032
    ERR_TRIGGER_NOT_FOUND = 20033
    ERR_SQLITE_TABLE_NOT_FOUND = 20034
    ERR_SQLITE_DATABASE_INVALID = 20035
    ERR_SQLITE_DATABASE_READONLY = 20036
    ERR_SQLITE_DATABASE_BUSY = 30034
    ERR_CONFIG_PATH_INVALID = 10036
    ERR_CONFIG_VALUE_INVALID = 10037
    ERR_CONFIG_ITEM_READONLY = 10038
    ERR_CONFIG_ITEM_NOT_FOUND = 20038
    ERR_CONFIG_FILE_INVALID = 20037

class ErrorMessage:
    ERR_SESSION_NAME_DUPLICATED = "pymud.session.create.error.session.name.duplicated"
    ERR_USER_PREF_KEY_INVALID = "pymud.user.pref.error.key.invalid"
    ERR_USER_PREF_VALUE_TOO_LARGE = "pymud.user.pref.error.value.too.large"
    ERR_TRIGGER_TEST_MODE_INVALID = "pymud.trigger.test.mode.invalid"
    ERR_SQLITE_REQUEST_INVALID = "pymud.sqlite.error.request.invalid"
    ERR_SQLITE_FILTER_INVALID = "pymud.sqlite.error.filter.invalid"
    ERR_USER_PREF_NOT_FOUND = "pymud.user.pref.error.not.found"
    ERR_SESSION_NOT_FOUND = "pymud.session.not.exists"
    ERR_TRIGGER_NOT_FOUND = "pymud.trigger.not.exists"
    ERR_SQLITE_TABLE_NOT_FOUND = "pymud.sqlite.error.table.not.found"
    ERR_SQLITE_DATABASE_INVALID = "pymud.sqlite.error.database.invalid"
    ERR_SQLITE_DATABASE_READONLY = "pymud.sqlite.error.database.readonly"
    ERR_SQLITE_DATABASE_BUSY = "pymud.sqlite.error.database.busy"
    ERR_CONFIG_ITEM_NOT_FOUND = "pymud.config.error.item.not.found"
