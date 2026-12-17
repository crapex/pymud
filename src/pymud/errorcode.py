from pymud.i18n import t

class ErrorCode:
    ERR_SESSION_NAME_DUPLICATED = 23101
    ERR_USER_PREF_KEY_INVALID = 23201
    ERR_USER_PREF_VALUE_TOO_LARGE = 23202
    ERR_TRIGGER_TEST_MODE_INVALID = 23301
    ERR_SQLITE_REQUEST_INVALID = 23401
    ERR_SQLITE_FILTER_INVALID = 23402
    ERR_USER_PREF_NOT_FOUND = 23203
    ERR_SESSION_NOT_FOUND = 23102
    ERR_TRIGGER_NOT_FOUND = 23302
    ERR_SQLITE_TABLE_NOT_FOUND = 23403
    ERR_SQLITE_DATABASE_INVALID = 23404
    ERR_SQLITE_DATABASE_READONLY = 23405
    ERR_SQLITE_DATABASE_BUSY = 23406
    ERR_CONFIG_PATH_INVALID = 23501
    ERR_CONFIG_VALUE_INVALID = 23502
    ERR_CONFIG_ITEM_READONLY = 23503
    ERR_CONFIG_ITEM_NOT_FOUND = 23504
    ERR_CONFIG_FILE_INVALID = 23505
    ERR_PERSISTENCE_QUERY_INVALID = 23801
    ERR_PERSISTENCE_DB_NOT_FOUND = 23802
    ERR_PERSISTENCE_DB_UNREADABLE = 23803
    ERR_PERSISTENCE_WRITE_FAILED = 23804
    ERR_PERSISTENCE_UNKNOWN = 23899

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
    ERR_PERSISTENCE_QUERY_INVALID = "pymud.persistence.error.query.invalid"
    ERR_PERSISTENCE_DB_NOT_FOUND = "pymud.persistence.error.db.not.found"
    ERR_PERSISTENCE_DB_UNREADABLE = "pymud.persistence.error.db.unreadable"
    ERR_PERSISTENCE_WRITE_FAILED = "pymud.persistence.error.write.failed"
    ERR_PERSISTENCE_UNKNOWN = "pymud.persistence.error.unknown"
