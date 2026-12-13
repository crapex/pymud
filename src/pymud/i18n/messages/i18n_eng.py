TRANSLATION = {
    "text": {
        "pymud.user.pref.error.key.invalid": "Invalid preference key: must start with a letter or digit, contain only letters, digits and ._:-, and be at most 64 characters",
        "pymud.user.pref.error.value.too.large": "Preference value too large: serialized JSON must not exceed 65536 characters",
        "pymud.user.pref.error.not.found": "User preference not found",
        "welcome": "Welcome to PYMUD Client",  # the welcome text shown in the statusbar when pymud start
        # text in pymud.py
        "world": "World",  # the display text of menu "world"
        "new_session": "Create New Session",  # the display text of sub-menu "new_session"
        "show_log": "Show Log Information",  # the display text of sub-menu "show_log"
        "exit": "Exit",  # the display text of sub-menu "exit"
        "session": "Session",  # the display text of menu "session"
        "connect": "Connect/Reconnect",  # the display text of sub-menu "connect"
        "disconnect": "Disconnect",  # the display text of sub-menu "disconnect"
        "beautify": "Toggle Beautify Display",  # the display text of sub-menu "toggle beautify"
        "echoinput": "Toggle Echo Input Commands",  # the display text of sub-menu "toggle echo input"
        "nosplit": "Disable Split Screen",  # the display text of sub-menu "no split"
        "copy": "Copy (Plain Text)",  # the display text of sub-menu "copy (pure text)"
        "copyraw": "Copy (ANSI)",  # the display text of sub-menu "copy (raw infomation)"
        "clearsession": "Clear Session Content",  # the display text of sub-menu "clear session buffer"
        "closesession": "Close Current Page",  # the display text of sub-menu "close current session"
        "autoreconnect": "Toggle Auto Reconnect",  # the display text of sub-menu "toggle auto reconnect"
        "loadconfig": "Load Script Configuration",  # the display text of sub-menu "load config"
        "reloadconfig": "Reload Script Configuration",  # the display text of sub-menu "reload config"
        "layout": "Layout",  # the display text of menu "layout" (not used now)
        "hide": "Hide Status Window",  # the display text of sub-menu "hide status window" (not used now)
        "horizon": "Bottom Status Window",  # the display text of sub-menu "horizon layout" (not used now)
        "vertical": "Right Status Window",  # the display text of sub-menu "vertical layout" (not used now)
        "help": "Help",  # the display text of menu "help"
        "about": "About",  # the display text of menu "about"
        "session_changed": "Successfully switched to session: %(session)s",
        "input_prompt": "<prompt><b>Command:</b></prompt>",
        "msg_copy": "Copied: %(text)s",
        "msg_copylines": "Copied: %(count)s lines",
        "msg_no_selection": "No content selected...",
        "msg_session_exists": "Error! A session named %(session)s already exists, please try another name.",
        "logfile_name": "Log File Name",
        "logfile_size": "File Size",
        "logfile_modified": "Last Modified Time",
        "warning": "Warning",
        "warning_exit": "Application Exit Warning",
        "session_close_prompt": "Session %(session)s is still connected, confirm to close?",
        "session_close_cancelled": "Closing session %(session)s was cancelled",
        "session_exit_cancelled": "Exit cancelled, session %(session)s is still connected",
        "session_not_exists": "Session %(session)s does not exist!",
        "app_exit_prompt": "There are still %(count)s sessions %(sessions)s connected, confirm to close?",
        "msg_beautify": "Beautify display is now",
        "msg_echoinput": "Echo input commands is set to:",
        "msg_autoreconnect": "Auto reconnect is set to:",
        "msg_open": "On",
        "msg_close": "Off",
        "msg_cmd_session_error": "When creating a session with a single parameter, use the format group.name, e.g. #session pkuxkx.newstart",
        "msg_cmdline_input": "Command line input:",
        "msg_no_session": "No active session currently running.",
        "msg_invalid_plugins": "File: %(file)s is not a valid plugin file, loading error, message: %(ex)s",
        "msg_error_in_tick": "Error in system timer tick callback: %(error)s",
        "status_nobeautify": "Beautify disabled",
        "status_mouseinh": "Mouse disabled",
        "status_ignore": "Global disable",
        "status_notconnect": "Not connected",
        "status_connected": "Connected",
        # text in dialogs.py
        "basic_dialog": "Basic Dialog",
        "ok": "OK",
        "cancel": "Cancel",
        "visit": "Visit",
        "displayhelp": "to view the latest help documentation",
        "appinfo": "<b fg=\"red\">PYMUD %(version)s</b> - a MUD Client Written in Python",
        "author": "Author: <b>%(name)s</b> <b>E-mail</b>: <u>%(email)s</u>",
        "sysversion": "System:%(system)s %(release)s   Python Version:%(python)s",
        "sessionname": "Session Name",
        "host": "Server Address",
        "port": "Port",
        "encoding": "Encoding",
        "nolog": "No Log",
        "chooselog": "Select Log to View",
        # text in modules.py
        "configuration_created": "Configuration object %(module)s.%(config)s created successfully.",
        "configuration_recreated": "Configuration object %(module)s.%(config)s recreated successfully.",
        "configuration_fail": "Configuration object %(module)s.%(config)s creation failed. Error message: %(error)s",
        "entity_module": "Main Configuration Module",
        "non_entity_module": "Sub Configuration Module",
        "load_ok": "Load completed",
        "load_fail": "Load failed",
        "unload_ok": "Unload completed",
        "reload_ok": "Reload completed",
        "msg_plugin_unloaded": "Plugin %(module)s has been disabled for this session.",
        "msg_plugin_loaded": "Plugin %(module)s has been enabled for this session.",
        # text in objects.py
        "excpetion_brace_not_matched": "Invalid code block, number of braces does not match",
        "exception_quote_not_matched": "Number of quotes does not match",
        "exception_forced_async": "This command contains both forced synchronous and asynchronous commands, will use asynchronous execution, synchronous commands will be invalid.",
        "exception_session_type_fail": "session must be an instance of Session type object!",
        "exception_message": "Exception information: <%(type)s> %(message)s",
        "exception_traceback": "Exception occurred at line number %(lineno)s in file '%(file)s', and function name is '%(function)s'",
        "script_error": "Script Error",
        "script_error_hint": "Exception %(type)s occurred in script function %(function)s (file: %(file)s, lineno: %(lineno)s)",
        # text display in session.py
        "msg_var_autoload_success": "Variables automatically loaded from %(file)s successfully.",
        "msg_var_autoload_fail": "Failed to automatically load variables from %(file)s, error message: %(ex)s.",
        "msg_auto_script": "Will automatically load the following modules: %(scripts)s",
        "msg_connection_fail": "Error occurred during connection creation, time: %(time)s, error message: %(ex)s.",
        "msg_auto_reconnect": "Will automatically reconnect in %(timeout)s seconds...",
        "msg_connected": "%(time)s: Successfully connected to server.",
        "msg_disconnected": "%(time)s: Disconnected from server.",
        "msg_duplicate_logname": "A logger named %(name)s already exists in other sessions, will return this logger directly.",
        "msg_default_statuswindow": "This is a default status window message\nSession: %(session)s Connection Status: %(connected)s",
        "msg_mxp_not_support": "MXP support is not yet developed, please do not enable MXP support settings for now!",
        "msg_no_specified_session": "No session named %(session)s exists.",
        "msg_num_positive": "#{num} {cmd} only supports positive integers!",
        "msg_cmd_not_recognized": "Unrecognized command: %(command)s",
        "msg_id_not_consistent": "Object %(obj)s dictionary key %(dict_key)s does not match its id %(id)s, will discard key and add to session using its id...",
        "msg_shall_be_string": "%(name)s must be string type",
        "msg_shall_be_list_or_tuple": "%(name)s names should be tuple or list, other types not accepted",
        "msg_names_and_values": "names and values should not be empty and have equal length",
        "msg_not_null": "%(name)s cannot be null",
        "msg_topic_not_found": "Topic %(topic)s not found, please confirm input is correct.",
        "Day": "Day",
        "Hour": "Hour",
        "Minute": "Minute",
        "Second": "Second",
        "msg_connection_duration": "Connected to server for: %(time)s",
        "msg_no_object": "No %(type)s named %(name)s exists in current session.",
        "msg_no_global_object": "No %(type)s named %(name)s exists in global space.",
        "msg_object_value_setted": "Successfully set %(type)s %(name)s value to %(value)s.",
        "variable": "variable",
        "globalvar": "global variable",
        "msg_object_not_exists": "No %(type)s with key %(obj)s exists in current session, please confirm and try again.",
        "msg_object_enabled": "Object %(obj)s enabled status is now on.",
        "msg_object_disabled": "Object %(obj)s enabled status is now off.",
        "msg_object_deleted": "Object %(obj)s has been deleted from session.",
        "msg_group_objects_enabled": "%(count)s object(s) of Type %(type)s in group %(group)s has(have) been enabled.",
        "msg_group_objects_disabled": "%(count)s object(s) of Type %(type)s in group %(group)s has(have) been disabled.",
        "msg_group_objects_deleted": "%(count)s object(s) of Type %(type)s in group %(group)s has(have) been deleted.",
        "msg_object_param_invalid": "#%(command)s command's second parameter only accepts on/off/del",
        "msg_ignore_on": "All trigger enables are globally disabled.",
        "msg_ignore_off": "No longer globally disable all trigger enables.",
        "msg_T_plus_incorrect": "#T+ enable group usage incorrect, correct usage example: #t+ mygroup \nPlease use #help ignore for query.",
        "msg_T_minus_incorrect": "#T- disable group usage incorrect, correct usage example: #t- mygroup \nPlease use #help ignore for query.",
        "msg_group_enabled": "Group %(group)s: %(aliases)s aliases, %(triggers)s triggers, %(commands)s commands, %(timers)s timers, %(gmcptiggers)s GMCP triggers, %(watchers)s watchers are all enabled.",
        "msg_group_disabled": "Group %(group)s: %(aliases)s aliases, %(triggers)s triggers, %(commands)s commands, %(timers)s timers, %(gmcptiggers)s GMCP triggers, %(watchers)s watchers are all disabled.",
        "msg_watcher_create_unsupported": "Watchers cannot be created from the command line (a condition object is required, not a pattern + code). Use the @watcher(...) decorator or session.watch(condition, handler) in a script.",
        "msg_repeat_invalid": "Current session is not connected or no command has been entered, repeat invalid",
        "msg_window_title": "Message from session %(session)s",
        "msg_module_load_fail": "Module %(module)s load failed, exception: %(ex)s, type: %(type)s.",
        "msg_exception_traceback": "Exception traceback: %(traceback)s",
        "msg_all_module_reloaded": "All configuration modules reloaded successfully.",
        "msg_plugins_reloaded": "Plugin %(module)s reloaded successfully.",
        "msg_name_not_found": "Specified name %(name)s neither found as module nor plugin, reload failed...",
        "msg_no_module": "No modules loaded in current session.",
        "msg_module_list": "Current session has loaded %(count)s modules, including (in loading order): %(modules)s.",
        "msg_module_configurations": "Module %(module)s contains configurations: %(configurations)s.",
        "msg_submodule_no_config": "Module %(module)s is a submodule, contains no configurations.",
        "msg_module_not_loaded": "No module named %(module)s exists in this session, may not be loaded to this session yet.",
        "msg_variables_saved": "Session variable information saved to %(file)s.",
        "msg_alias_created": "Alias %(id)s created successfully: %(repr)s",
        "msg_trigger_created": "Trigger %(id)s created successfully: %(repr)s",
        "msg_timer_created": "Timer %(id)s created successfully: %(repr)s",
        "msg_tri_triggered": "    %(trigger)s triggered normally.",
        "msg_tri_wildcards": "      Captured: %(wildcards)s",
        "msg_tri_prevent": "      %(style)sThis trigger does not have keepEval enabled, will prevent subsequent triggers.%(end)s",
        "msg_tri_ignored": "    %(style)s%(trigger)s can trigger, but due to priority and keepEval settings, trigger will not activate.%(end)s",
        "msg_tri_matched": "    %(trigger)s can match trigger.",
        "msg_enabled_summary_0": "%(style)s  Among enabled triggers, none can trigger.",
        "msg_enabled_summary_1": "%(style)s  Among enabled triggers, %(count)s can trigger, actually triggered %(triggered)s, another %(prevented)s will not activate due to keepEval.",
        "msg_enabled_summary_2": "%(style)s  Among enabled triggers, all %(count)s can trigger normally.",
        "msg_disabled_summary_0": "%(style)s  Among disabled triggers, %(count)s can match.",
        "msg_disabled_summary_1": "%(style)s  Disabled triggers, none can match.",
        "msg_test_summary_0": "  Test content: %(line)s",
        "msg_test_summary_1": "  Test result: No matching triggers.",
        "msg_test_summary_2": "  Test result: %(triggered)s triggers can trigger normally, total %(matched)s satisfy matching requirements.",
        "msg_test_title": "Trigger Test - %(title)s",
        "msg_triggered_mode": "'Response Mode'",
        "msg_matched_mode": "'Test Mode'",
        "msg_no_plugins": "PYMUD currently has no plugins loaded.",
        "msg_plugins_list": "PYMUD currently has %(count)s plugins loaded, respectively:",
        "msg_plugins_info": "Author %(author)s Version %(version)s  Release Date %(release_date)s\n  Description: %(description)s",
        "msg_py_exception": "Python execution error: %(error)s",
        "title_msg": "Message",
        "title_warning": "Warning",
        "title_error": "Error",
        "title_info": "Info",
        "msg_log_title": "Logger status in this session:",
        "msg_log_title2": "Logger status in other sessions of this application:",
        "logger": "Logger",
        "enabled": "Enabled",
        "disabled": "Disabled",
        "logger_status": "Current Status",
        "file_mode": "File Mode",
        "logger_mode": "Log Mode",
        "ANSI": "ANSI",
        "plain_text": "Plain Text",
        "filemode_new": "New",
        "filemode_append": "Append",
        "filemode_overwrite": "Overwrite",
        "msg_logger_enabled": "%(time)s: Logger %(logger)s enabled with %(file_mode)s file mode and %(log_mode)s log mode.",
        "msg_logger_disabled": "%(time)s: Logger %(logger)s logging disabled.",
        "msg_logfile_not_exists": "Specified log file %(file)s does not exist.",
        "exception_logmode_error": "Invalid log mode: %(mode)s",
        "exception_plugin_file_not_found": "Specified plugin file %(file)s does not exist or format is incorrect.",
        "msg_mem_mode": "Memory monitoring mode switched to %(mode)s.",
        "msg_mem_start": "Memory monitoring started.",
        "msg_mem_stop": "Memory monitoring stopped.",
        "msg_mem_diff": "Top 5 changes in memory usage since last snapshot:",
        "msg_mem_top": "Top 5 locations by current memory usage:",
        "msg_mem_not_started": "Memory monitoring is not enabled, unable to show memory usage. Start it with the -m option at runtime, or run #mem on in the command line.",
        "msg_socks5_connect": "Socks5 proxy connection successful, server-side address port used: %(host)s:%(port)s",
        "msg_socks5_unknown_state": "Unknown SOCKS5 state: %(state)s",
        "msg_socks5_transport_closed_before_mud": "SOCKS5 connection closed before entering MUD protocol phase",
        "msg_socks5_transport_not_ready": "SOCKS5 connection is not established",
        "msg_socks5_handshake_failed": "SOCKS5 proxy handshake failed: %(ex)s",
        "msg_socks5_handshake_timeout": "SOCKS5 handshake timeout (%(timeout)ss): state=%(state)s",
        "msg_session_cmd_error": "Invalid #session command",
        "msg_invalid_ip_preset": "Invalid IP-preset index: %(preset)s",
        "msg_invalid_proxy_preset": "Invalid proxy-preset key: %(preset)s",
        "msg_invalid_ip_address": "Invalid IP address: %(address)s",
        "msg_invalid_connect_param": "Invalid connect parameter.",
        "cli.parser.description": "PyMUD command line options",
        "cli.parser.usage": "usage",
        "cli.parser.error": "argument error",
        "cli.parser.error.invalid_choice": "invalid choice",
        "cli.parser.error.required": "the following arguments are required",
        "cli.parser.error.unrecognized": "unrecognized arguments",
        "cli.parser.error.expected": "expected one argument",
        "cli.group.positional": "positional arguments",
        "cli.group.options": "options",
        "cli.group.commands": "commands",
        "cli.group.service_commands": "service commands",
        "cli.opt.debug": "run in debug mode (record every log record)",
        "cli.opt.logfile": "log file name used in debug mode",
        "cli.opt.appendmode": "append to the log file instead of truncating it (default: on)",
        "cli.opt.startup_dir": "startup directory (default: current directory)",
        "cli.opt.locale": "interface language (zh-CN / en-US)",
        "cli.opt.name": "name of the service to operate on",
        "cli.opt.venv": "virtual environment directory to run the service with",
        "cli.opt.startup_dir_service": "startup directory of the service (same as the -s runtime option)",
        "cli.opt.scope": "service scope (system = system service / user = user service)",
        "cli.opt.yes": "non-interactive mode: accept all defaults without asking",
        "cli.cmd.service": "manage the pymud backend service",
        "cli.cmd.service.install": "register the backend service",
        "cli.cmd.service.list": "list registered services",
        "cli.cmd.service.status": "show service status",
        "cli.cmd.service.uninstall": "remove registered services",
        "cli.cmd.service.enable": "enable the service at boot",
        "cli.cmd.service.disable": "disable the service at boot",
        "cli.cmd.service.start": "start the service",
        "cli.cmd.service.stop": "stop the service",
        "cli.cmd.service.restart": "restart the service",
        "cli.confirm.yes_default": "Y/n",
        "cli.confirm.no_default": "y/N",
        "cli.menu.choose": "please enter a number",
        "cli.menu.invalid": "invalid input, please enter a number again",
        "cli.service.unsupported": "Service management is not supported on this platform (%(platform)s). Supported platforms: Linux (systemd) and macOS (launchd).",
        "cli.service.usage": "usage: pymud service {install|list|status|uninstall|enable|disable|start|stop|restart}",
        "cli.service.scope.system": "system",
        "cli.service.scope.user": "user",
        "cli.service.state.enabled": "enabled",
        "cli.service.state.disabled": "disabled",
        "cli.service.state.static": "static",
        "cli.service.state.active": "running",
        "cli.service.state.inactive": "stopped",
        "cli.service.state.failed": "failed",
        "cli.service.state.unknown": "unknown",
        "cli.service.list.empty": "No pymud service has been registered yet.",
        "cli.service.list.header.name": "NAME",
        "cli.service.list.header.scope": "SCOPE",
        "cli.service.list.header.enabled": "ENABLED",
        "cli.service.list.header.active": "STATUS",
        "cli.service.list.header.pid": "PID",
        "cli.service.list.header.listen": "LISTEN",
        "cli.service.list.header.startup_dir": "STARTUP DIR",
        "cli.service.status.none": "Service %(name)s not found.",
        "cli.service.select.prompt": "please select a service",
        "cli.service.action.need_name": "Several services exist; use --name to pick one.",
        "cli.service.action.enable.done": "Service %(name)s is now enabled at boot.",
        "cli.service.action.disable.done": "Service %(name)s is now disabled at boot.",
        "cli.service.action.start.done": "Service %(name)s has been started.",
        "cli.service.action.stop.done": "Service %(name)s has been stopped.",
        "cli.service.action.restart.done": "Service %(name)s has been restarted.",
        "cli.service.action.failed": "Operation failed: %(detail)s",
        "cli.service.uninstall.select": "please select the service to remove (a number, or all)",
        "cli.service.uninstall.confirm": "Remove service %(name)s?",
        "cli.service.uninstall.need_confirm": "Removing service %(name)s needs confirmation; pass --yes to remove it non-interactively.",
        "cli.service.uninstall.done": "Service %(name)s has been removed.",
        "cli.service.uninstall.failed": "Failed to remove service %(name)s.",
        "cli.service.install.root.detected": "Running as root.",
        "cli.service.install.root.warning": "As a system service it runs as %(user)s and is visible to every user.",
        "cli.service.install.root.confirm": "Register it as a system service?",
        "cli.service.install.root.declined": "System service registration cancelled (a user service is not possible under sudo).",
        "cli.service.install.user.scope": "Registering it as a systemctl --user service for the current user.",
        "cli.service.install.user.linger.hint": "To let it start without logging in, enable linger: %(cmd)s",
        "cli.service.install.user.linger.hint": "To also start without a login, run this manually (requires administrator privileges): %(cmd)s",
        "cli.service.install.user.linger.enabled": "linger is enabled: the service will also start without a login.",
        "cli.service.install.user.linger.unknown": "Could not determine the linger state; to also start without a login, run this manually (requires administrator privileges): %(cmd)s",
        "cli.service.install.venv.detected": "Detected virtual environment: %(path)s",
        "cli.service.install.venv.confirm": "Use this virtual environment?",
        "cli.service.install.venv.prompt": "please enter the virtual environment directory",
        "cli.service.install.venv.invalid": "No Python interpreter found in %(path)s.",
        "cli.service.install.venv.retry": "Try again?",
        "cli.service.install.startup_dir.prompt": "please enter the startup directory (-s)",
        "cli.service.install.startup_dir.invalid": "Directory %(path)s does not exist.",
        "cli.service.install.startup_dir.no_config": "No pymud config file in the startup directory; default settings will be used.",
        "cli.service.install.endpoint": "Service will listen on %(host)s:%(port)s",
        "cli.service.install.multi.hint": "Other services already exist: several services may coexist, but their listen addresses and ports must not clash.",
        "cli.service.install.exists": "A service named %(name)s already exists.",
        "cli.service.install.exists.prompt": "please choose how to proceed",
        "cli.service.install.exists.option.create": "Create a new service (auto-renamed)",
        "cli.service.install.exists.option.replace": "Replace the existing service",
        "cli.service.install.exists.option.ignore": "Ignore and cancel",
        "cli.service.install.exists.auto_name": "New service name: %(name)s",
        "cli.service.install.exists.need_flag": "In non-interactive mode an existing service is not overwritten automatically: pass --name to pick another name, or add --yes to overwrite it explicitly.",
        "cli.service.install.conflict.detected": "Listen address clashes with service %(name)s (%(host)s:%(port)s).",
        "cli.service.install.conflict.confirm": "Continue registering anyway?",
        "cli.service.install.conflict.abort": "Listen address conflict detected; registration aborted.",
        "cli.service.install.conflict.port_busy": "Note: port %(port)s is currently in use.",
        "cli.service.install.done": "Service registered: %(name)s (%(scope)s service)",
        "cli.service.install.done.file": "Unit file: %(path)s",
        "cli.service.install.enable.confirm": "Enable it at boot?",
        "cli.service.install.enable.done": "Enabled at boot.",
        "cli.service.install.start.confirm": "Start the service now?",
        "cli.service.install.start.done": "Service started.",
        "cli.service.install.skip": "Installation skipped.",
        "cli.service.install.failed": "Failed to register the service: %(detail)s",
        "cli.opt.help": "show this help message and exit",
    },
    "docstring": {
        "PyMudApp": {
            "handle_session": """
        The execution function of the embedded command #session, used to create a remote connection session.
        This function should not be called directly in the code.

        Usage:
            - #session {name} {host} {port} {encoding} [>>#IP-preset|@proxy-preset|ip-address|proxy-address]
            - When Encoding is not specified, the default encoding is utf-8.
            - You can directly use #{name} to switch sessions and operate session commands.
            - You can add an IP preset or proxy preset starting with >> at the end of the parameters to specify the local IP address or proxy server for the session. The usage is the same as the #connect command. The only difference is that the network configuration created by the #session command will definitely be saved to the session configuration.
            - #session {group}.{name}
            - This is equivalent to directly clicking the {name} menu under the {group} menu to create a session. If the session already exists, switch to that session.

        Parameters:
            :name: Session name
            :host: Server domain name or IP address
            :port: Port number
            :encoding: Encoding format. If not specified, the default is utf8.

            :group: Group name, which is a keyword under the sessions field in the configuration file.
            :name: Shortcut name for the session, which is a keyword under the chars field of the above group keyword.

        Examples:
            ``#session {name} {host} {port} {encoding}``
                Create a remote connection session, connect to the specified port of the remote host using the specified encoding format, and save it as {name}. The encoding can be omitted, in which case the value of Settings.server["default_encoding"] will be used, with a default of utf8.
            ``#session newstart mud.pkuxkx.net 8080 GBK``
                Connect to port 8080 of mud.pkuxkx.net using GBK encoding, and name the session newstart.
            ``#session newstart mud.pkuxkx.net 8081``
                Connect to port 8081 of mud.pkuxkx.net using UTF8 encoding, and name the session newstart.
            ``#newstart``
                Switch the session named newstart to the current session.
            ``#newstart give miui gold``
                Make the session named newstart execute the "give miui gold" command without switching to that session.

            ``#session pkuxkx.newstart``
                Create a session through the specified shortcut configuration, which is equivalent to clicking the World -> pkuxkx -> newstart menu to create a session.

            ``#session pkuxkx.newstart >>socks5://localhost:1080``
                Create a session using socks5://localhost:1080 as the proxy server with the shortcut configuration pkuxkx.newstart.

        Related commands:
            - #connect
            - #close
            - #exit

        """,
        },
        "Session": {
            "handle_connect": """
        The execution function of the embedded command #connect / #con, used to connect to a remote server (only effective when the remote server is not connected).
        When the server is connected, this command will display the connection duration.
        This function should not be called directly in the code.

        Usage:
            - #con [[>>|>>>]#IP-preset|@proxy-preset|ip-address|proxy-address]

                - >>: Use the specified configuration to connect to the remote server directly, and overwrite the current session's network configuration with this configuration.
                - >>>: Use the specified configuration to connect to the remote server directly, but this configuration will not overwrite the current session's network configuration.
                - #IP-preset: The IP address preset saved in the configuration file or the sequence number of the automatically obtained IP address list (starting from 1), used to connect directly to the remote server at the specified IP address.
                - #0: When specifying #0, skip all IP or proxy presets and use the local default network to connect to the remote server.
                - @proxy-preset: The socks5 proxy server preset saved in the configuration file, used to connect to the remote server through a proxy server.
                - ip-address: The directly specified IP address, used to connect directly to the remote server at the specified IP address.
                - proxy-address: The directly specified socks5 proxy server address, used to connect to the remote server through a proxy server.
        
        Examples:
            - #con: Connect to the remote server using the saved network configuration (only effective when the remote server is not connected).
            - #con >>0: Use the local default network to connect to the remote server directly, and overwrite the current session's network configuration with this configuration.
            - #con >>#1: Use the 1st IP address as the local address to connect to the remote server, and overwrite the current session's network configuration with this configuration.
            - #con >>>#2: Use the 2nd IP address as the local address to connect to the remote server, this configuration will not overwrite the current session's network configuration.
            - #con >>@proxy1: Use proxy1 specified in the configuration file as the socks5 proxy server to connect to the remote server, and overwrite the current session's network configuration with this configuration.
            - #con >>>@proxy1: Use proxy1 specified in the configuration file as the socks5 proxy server to connect to the remote server, this configuration will not overwrite the current session's network configuration.
            - #con >>192.168.1.100: Use 192.168.1.100 directly as the local address to connect to the remote server, and overwrite the current session's network configuration with this configuration.
            - #con >>>192.168.1.100: Use 192.168.1.100 directly as the local address to connect to the remote server, this configuration will not overwrite the current session's network configuration.
            - #con >>socks5://localhost:1080: Use the socks5 proxy server localhost:1080 to connect to the remote server, and overwrite the current session's network configuration with this configuration.
            - #con >>>socks5://localhost:1080: Use the socks5 proxy server localhost:1080 to connect to the remote server, but this configuration will not overwrite the current session's network configuration.

        Related commands:
            - #disconnect
            - #close
            - #exit
        """,
            "handle_exit": """
        The execution function of the embedded command #exit, used to exit the `PyMudApp` application.
        This function should not be called directly in the code.

        *Note: When there are sessions still connected in the application, exiting the application with #exit will pop up dialog boxes one by one to confirm whether to close these sessions.*

        Related commands:
            - #close
            - #session
        """,
            "handle_close": """
        The execution function of the embedded command #close, used to close the current session and remove it from the session list of `PyMudApp`.
        This function should not be called directly in the code.

        Usage:
            - #close [-f|--force] [session_name]
            - When the -f|--force option is not specified, a confirmation dialog box appears to verify if the session should be closed while it is in a connected state.
            - When the -f|--force option is specified, the session is closed without displaying a confirmation dialog box, even if it is in a connected state.
            - If a session name [session_name] is not provided, the current session is closed; if a name is provided, the session with the specified name is closed.

        Related commands:
            - #exit
            - #session
        """,
            "handle_variable": """
        The execution function of the embedded command #variable / #var, used to operate session variables.
        This command can be used with no parameters, one parameter, or two parameters.
        This function should not be called directly in the code.

        Usage:
            - #var: List all variables in this session.
            - #var {name}: List the value of the variable named {name} in this session.
            - #var prefix*: List the values of the variables which names start with prefix.
            - #var *suffix: List the values of the variables which names end with suffix.
            - #var {name} {value}: Set the value of the variable named {name} in this session to {value}, create it if it does not exist.

        Parameters:
            :name: Variable name.
            :value: Variable value. Note: After assignment, this value will be of type str!

        Related commands:
            - #global
        """,
            "handle_global": """
        The execution function of the embedded command #global, used to operate global variables.
        This command can be used with no parameters, one parameter, or two parameters.
        This function should not be called directly in the code.

        Usage:
            - #global: List all global variables.
            - #global {name}: List the value of the global variable named {name}.
            - #global {name} {value}: Set the value of the global variable named {name} to {value}, create it if it does not exist.

        Parameters:
            :name: Variable name.
            :value: Variable value. Note: After assignment, this value will be of type str!

        Related commands:
            - #variable
        """,
            "handle_task": """
        The execution function of the embedded command #task, used to display all managed task lists (for debugging only).
        This function should not be called directly in the code.

        Note:
            When there are many managed tasks, this command will affect system response.
        """,
            "handle_ignore": """
        The execution function of the embedded commands #ignore / #ig, #t+ / #t-, used to handle enable/disable status.
        This function should not be called directly in the code.

        Usage:
            - #ig: Toggle the global enable/disable status of triggers.
            - #t+ [>=]{group}: Enable all objects in the {group} group, including aliases, triggers, commands, timers, GMCP triggers, etc.
            - #t- [>=]{group}: Disable all objects in the {group} group, including aliases, triggers, commands, timers, GMCP triggers, etc.

        Parameters:
            :group: Group name. There could be a '=' or '>' sign before groupname, to indicate only this group or this group and it's subgroups. If there is no sign, it is equavalant to use '='.

        Examples:
            - ``#ig``: Toggle the global enable/disable status of triggers. When disabled, "Global disabled" will be displayed in the lower right corner of the status bar.
            - ``#t+ mygroup``: Enable all objects in the group named mygroup, including aliases, triggers, commands, timers, GMCP triggers, etc.
            - ``#t- mygroup``: Disable all objects in the group named mygroup, including aliases, triggers, commands, timers, GMCP triggers, etc.
            - ``#t+ >mygroup``: Enable all objects in the group named mygroup and its subgroups (eg. mygroup.subgroup, etc.), including aliases, triggers, commands, timers, GMCP triggers, etc.

        Related commands:
            - #trigger
            - #alias
            - #timer
        """,
            "handle_help": """
        The execution function of the embedded command #help, used to display help information for the specified topic.
        This function should not be called directly in the code.

        Usage:
            - #help: Display a list of all available commands.
            - #help <topic>: Display help information for the specified topic.

        Examples:
            - #help alias: Display help information for the alias command.
            - #help trigger: Display help information for the trigger command.
        """,
            "handle_test": """
        The execution function of the embedded command #test/#show/#echo, trigger testing command. Similar to zmud's #show command.
        This function should not be called directly in the code.

        Usage:
            - #show {some_text}: Test trigger response when receives {some_text}. Triggers won't actually execute.
            - #test {some_text}: Difference from #show is that matched triggers will execute regardless of enabled status.
            - #echo {some_text}: Simulate receiving {some_text} from server, triggers will execute normally but won't display test results.

        Examples:
            - ``#show You take a deep breath and stand up.``: Simulate trigger testing when server receives "You take a deep breath and stand up." (display test results only)
            - ``#test %copy``: Copy a sentence and simulate trigger testing when server receives the copied content again
            - ``#test You take a deep breath and stand up.``: Actual trigger execution will occur even if disabled
            - ``#echo You take a deep breath and stand up.``: Simulate trigger testing when server receives "You take a deep breath and stand up." (won't display test results)

        Notes:
            - #show command only displays test results without actual trigger execution
            - #test command forces actual trigger execution regardless of enabled status
            - #echo command can be used to manually trigger triggers
        """,
            "handle_timer": """
        The execution function of embedded command #timer/#ti for timer operations. Can be used with 0-2 parameters.
        This function should not be called directly in the code.

        Usage:
            - #ti: Show all timers in current session
            - #ti {ti_id}: Show details of timer with ID {ti_id}
            - #ti {ti_id} {on/off/del}: Enable/disable/delete timer with ID {ti_id}
            - #ti {second} {code}: Create new timer with interval {second} seconds executing {code}
            - PyMUD supports multiple concurrent timers

        Parameters:
            :ti_id:   Timer ID
            :on:      Enable
            :off:     Disable
            :del:     Delete
            :second:  Interval in seconds for new timer
            :code:    Code to execute when timer triggers

        Examples:
            - ``#ti``: List all timers
            - ``#ti my_timer``: Show details of 'my_timer' timer
            - ``#ti my_timer on``: Enable 'my_timer' timer
            - ``#ti my_timer off``: Disable 'my_timer' timer
            - ``#ti my_timer del``: Delete 'my_timer' timer
            - ``#ti 100 {drink jiudai;#wa 200;eat liang}``: Create timer executing drink/eat commands every 100 seconds

        Related commands:
            - #alias
            - #trigger
            - #command
        """,
            "handle_command": """
        The execution function of the embedded command #command / #cmd for command operations. Can be used with 0-2 parameters.
        This function should not be called directly in the code.

        Usage:
            - #cmd: Show all commands in current session
            - #cmd {cmd_id}: Show details of command with ID {cmd_id}
            - #cmd {cmd_id} {on/off/del}: Enable/disable/delete command with ID {cmd_id}
            - Commands can only be created through script code due to their special nature

        Parameters:
            :cmd_id: Command ID
            :on: Enable
            :off: Disable
            :del: Delete

        Examples:
            - ``#cmd`` : No parameters, list all commands
            - ``#cmd my_cmd`` : Single parameter, show details of 'my_cmd' command
            - ``#cmd my_cmd on`` : Two parameters, enable 'my_cmd' command
            - ``#cmd my_cmd off`` : Two parameters, disable 'my_cmd' command
            - ``#cmd my_cmd del`` : Two parameters, delete 'my_cmd' command

        Related commands:
            - #alias
            - #trigger
            - #timer
        """,
            "handle_warning": """
        The execution function of the embedded command #warning, using session.warning to output messages for testing.
        This function should not be called directly in the code.

        Usage:
            - #warning {msg}

        Related commands:
            - #info
            - #error
        """,
            "handle_error": """
        The execution function of the embedded command #error, using session.error to output messages for testing.
        This function should not be called directly in the code.

        Usage:
            - #error {msg}

        Related commands:
            - #info
            - #warning
        """,
            "handle_log": """
        Execution function for the embedded command #log, controlling the logging status of the current session.
        This function should not be called directly in code.

        Usage:
            - #log : Display status of all loggers
            - #log start [logger-name] [-a|-w|-n] [-r] : Start a logger

                Parameters:
                    - :logger-name: Logger name. When unspecified, uses session name (default session logger)
                    - :-a|-w|-n: File mode selection.
                      -a Append mode (default), adds to end of existing log file
                      -w Overwrite mode, clears existing file and starts fresh
                      -n New mode, creates timestamped file in name.now.log format
                    - :-r: Enable raw logging mode

            - #log stop [logger-name] : Stop a logger

                Parameters:
                    - :logger-name: Logger name. When unspecified, uses session name (default session logger)

            - #log show [loggerFile]: Display all logs or specific log file

                Parameters:
                    - :loggerFile: Specific log file to display. Shows directory listing when unspecified

        Examples:
            - ``#log`` : List all logger statuses in current session
            - ``#log start`` : Start default session logger (using session name). Logs in plain text mode to log/name.log in append mode
            - ``#log start -r`` : Start default logger in raw mode
            - ``#log start chat`` : Start 'chat' logger for specific logging via .log() calls
            - ``#log stop`` : Stop default session logger

        Notes:
            - File mode changes (-a/-w/-n) only take effect on next logger start
            - Logging mode (-r) changes take effect immediately
        """,
            "handle_gmcp": """
        Execution function for the embedded command #gmcp, used to manage GMCPTriggers.
        This command can be used with no parameters, one parameter, or two parameters.
        This function should not be called directly in code.

        Usage:
            - #gmcp: Display all GMCPTriggers in this session
            - #gmcp {gmcp_key}: Show details of the GMCPTrigger named {gmcp_key} in this session
            - #gmcp {gmcp_key} {on/off/del}: Enable/disable/delete the GMCPTrigger named {gmcp_key} in this session
            - Note: GMCPTriggers can only be created through script code due to their special nature

        Parameters:
            :gmcp_key:  Name/identifier of the GMCPTrigger
            :on:       Enable
            :off:      Disable
            :del:      Delete

        Examples:
            - ``#gmcp`` : No parameters, list all GMCPTriggers in current session
            - ``#gmcp GMCP.Move`` : Single parameter, display details of GMCPTrigger named GMCP.Move
            - ``#gmcp GMCP.Move on`` : Two parameters, enable GMCPTrigger named GMCP.Move (enabled = True)
            - ``#gmcp GMCP.Move off`` : Two parameters, disable GMCPTrigger named GMCP.Move (enabled = False)
            - ``#gmcp GMCP.Move del`` : Two parameters, delete GMCPTrigger named GMCP.Move

        Related commands:
            - #alias
            - #trigger
            - #timer
        """,
            "handle_plugins": """
        Execution function for the embedded command #plugins, displays plugin information. Can be used with no parameters or one parameter.
        This function should not be called directly in code.

        Usage:
            - #plugins: Show list of all plugins loaded in current session
            - #plugins {myplug}: Show detailed information for plugin named myplug

        Related commands:
            - #modules
        """,
            "handle_replace": """
        Execution function for the embedded command #replace, modifies display content by replacing original line content with new message. No newline needed.
        This function should not be called directly in code.

        Usage:
            - #replace {new_display}: Replace current line display with {new_display}

        Parameters:
            - :new_display: Replacement display content (supports ANSI color codes)

        Example:
            - ``#replace %raw - Captured this line`` : Add annotation after captured line information

        Note:
            - Should be used in synchronous trigger processing. For multi-line triggers, replacement only affects last line.

        Related commands:
            - #gag
        """,
            "handle_all": """
        Execution function for embedded command #all, sends same command to all sessions.
        This function should not be called directly in code.

        Usage:
            - #all {command}: Broadcast specified command to all sessions in current application

        Parameters:
            :command: Command to broadcast

        Example:
            - #all look: Execute 'look' command in all sessions
            - #all #cls: Clear display content for all sessions
        """,
            "handle_save": """
        The execution function of the embedded command #save, which saves the current session variables (excluding system variables and temporary variables) to a file. This command does not take any parameters.
        System variables include %line, %copy, and %raw. Temporary variables refer to variables whose names start with an underscore.
        This function should not be called directly in the code.

        Usage:
            - #save: Save the current session variables.

        Notes:
            1. The file is saved in the current directory with the name {session_name}.mud.
            2. The Python pickle module is used to save variables, so all variables should be type introspective.
            3. Although variables support all Python types, it is still recommended to use only serializable types in variables.
            4. namedtuple is not recommended because type matching will fail after loading, and two namedtuples with the same definition will not be considered the same type.

        Related commands:
            - #variable
        """,
            "handle_reset": """
        The execution function of the embedded command #reset, which resets all scripts. This command does not take any parameters.
        The reset operation will reset all triggers, commands, and incomplete tasks, and clear all triggers, commands, aliases, and variables.
        This function should not be called directly in the code.

        Usage:
            - #reset: Reset all scripts.

        Related commands:
            - #load
            - #unload
            - #reload
        """,
            "handle_load": """
        The execution function of the embedded command #load, which performs module loading operations for the current session. When loading multiple modules, separate them with spaces or commas.
        This function should not be called directly in the code.

        Usage:
            - #load {mod1}: Load a module with the specified name.
            - #load {mod1} {mod2} ... {modn}: Load multiple modules with the specified names.
            - #load {mod1},{mod2},...{modn}: Load multiple modules with the specified names.
            - Note: When loading multiple modules, they will be loaded one by one in sequence. Therefore, if there are dependencies between modules, please pay attention to the order.

        Parameters:
            :modx: Module name.

        Examples:
            - ``#load myscript`` : Load the myscript module. First, it will look for the myscript.py file in the current directory where the PyMUD application is executed and load it.
            - ``#load pymud.pkuxkx`` : Load the pymud.pkuxkx module, which is equivalent to the import pymud.pkuxkx command in the script.
            - ``#load myscript1 myscript2`` : Load the myscript1 and myscript2 modules in sequence.
            - ``#load myscript1,myscript2`` : Multiple scripts can also be separated by commas.

        Related commands:
            - #unload
            - #reload
            - #module
        """,
            "handle_unload": """
        The execution function of the embedded command #unload, which unloads modules.
        This function should not be called directly in the code.

        Usage:
            - #unload {modname}: Unload a loaded module with the specified name.
            - #unload {mod1} {mod2} ... {modn}: Unload multiple modules/plugins with the specified names.
            - #unload {mod1},{mod2},...{modn}: Unload multiple modules/plugins with the specified names.
            - Note: When unloading a module, the objects created by the module will not be automatically cleaned up. Instead, the unload method of the Configuration class in the module will be called. If you need to clean up the objects created by the module, please explicitly put the cleanup code in this method.

        Parameters:
            :modname: Module name.
            :modn: Module name.

        Examples:
            - ``#unload mymodule``: Unload the module named mymodule (and call the unload method of the Configuration class in it if it exists).

        Related commands:
            - #load
            - #reload
            - #module
        """,
            "handle_modules": """
        The execution function of the embedded command #modules, used to manage loaded configuration modules.
        This function should not be called directly in the code.

        Usage:
            - #modules: List all loaded modules in the current session.
            - #modules <module>: Display the configuration details of the specified module.

        Parameters:
            :module: Module name (optional).
        """,
            "handle_reload": """
        The execution function of the embedded command #reload, used to reload modules/plugins.
        This function should not be called directly in the code.

        Usage:
            - #reload: Reload all loaded modules.
            - #reload {modname}: Reload the module named modname.
            - #reload {plugins}: Reload the plugin named plugins.
            - #reload {mod1} {mod2} ... {modn}: Reload multiple modules/plugins with specified names.
            - #reload {mod1},{mod2},...{modn}: Reload multiple modules/plugins with specified names.

        Parameters:
            :modname: Module name.
            :plugins: Plugin name.
            :modn:    Module name.

        Notes:
            1. #reload can only reload modules loaded via the #load method (including those specified in pymud.cfg), but cannot reload modules imported using import xxx.
            2. If there are syntax errors in the loaded module scripts, #reload may not take effect. In this case, you need to exit and reopen PyMUD.
            3. If different modules are loaded sequentially and there are dependencies between them, when reloading, you should reload them one by one in the original dependency order; otherwise, it is easy to encounter missing dependencies or dependency errors.

        Examples:
            - ``#reload`` : Reload all loaded modules.
            - ``#reload mymodule`` : Reload the module named mymodule.
            - ``#reload myplugins`` : Reload the plugin named myplugins.
            - ``#reload mymodule myplugins`` : Reload the module named mymodule and the plugin named myplugins.

        Related commands:
            - #load
            - #unload
            - #module
        """,
            "handle_gag": """
        The execution function of the embedded command #gag, used to prevent the current line from being displayed in the main window, usually used in triggers.
        This function should not be called directly in the code.

        Usage:
            - #gag

        Notes:
            - Once the current line is gagged, it will never be displayed again, but the corresponding trigger will still take effect.

        Related commands:
            - #replace
        """,
            "handle_py": """
        The execution function of the embedded command #py, used to execute Python statements.
        This function should not be called directly in the code.

        Usage:
            - #py {py_code}: Execute py_code in the current context.
            - The environment is the current context, where self represents the current session.

        Examples:
            - ``#py self.info("hello")`` : Equivalent to calling ``session.info("hello")`` in the current session.
            - ``#py self.enableGroup("group1", False)`` : Equivalent to calling ``session.enableGroup("group1", False)``.
        """,
            "handle_trigger": """
        The execution function of the embedded commands #trigger / #tri / #action, used to operate triggers. This command can be used with no parameters, one parameter, or two parameters.
        This function should not be called directly in the code.

        Usage:
            - #tri: Display all triggers in this session.
            - #tri {tri_id}: Display information about the trigger with id {tri_id} in this session.
            - #tri {tri_id} {on/off/del}: Enable/disable/delete the trigger with id {tri_id} in this session.
            - #tri [>=]{groupname}: Display all triggers in this session with group name {groupname} (when =), or all triggers in this session and its sub-groups (when >).
            - #tri [>=]{groupname} {on/off/del}: Enable/disable/delete all triggers in this session with group name {groupname} (when =), or all triggers in this session and its sub-groups (when >).
            - #tri {pattern} {code}: Create a new trigger with the matching pattern {pattern} and execute {code} when matched.
            - In the trigger's code, %line can be used to represent the line, and %1~%9 can be used to represent the captured information.

        Parameters:
            :tri_id:  The id of the Trigger.
            :[>=]:    Either = or >, indicating whether to include sub-groups. When =, only the specified group is included; when >, the specified group and its sub-groups are included.
            :groupname:  Group name, which is the group attribute of the trigger.
            :on:      Enable.
            :off:     Disable.
            :del:     Delete.
            :pattern: The matching pattern of the trigger, which should be a valid Python regular expression.
            :code:    The content to be executed when the trigger is successfully matched.

        Examples:
            - ``#tri``: Without parameters, print and list all triggers in the current session.
            - ``#tri =mygroup``: With one parameter, list all triggers in the current session with group name "mygroup".
            - ``#tri >mygroup``: With one parameter, list all triggers in the current session and its sub-groups with group name "mygroup".
            - ``#tri =mygroup on``: With two parameters, enable all triggers in the current session with group name "mygroup".
            - ``#tri >mygroup off``: With two parameters, disable all triggers in the current session with group name "mygroup" and its sub-groups.
            - ``#tri =mygroup``: With one parameter, list all triggers in the current session with group name "mygroup".
            - ``#tri >mygroup``: With one parameter, list all triggers in the current session with group name "mygroup" and its sub-groups.
            - ``#tri my_tri``: With one parameter, list detailed information about the Trigger object with id my_tri.
            - ``#tri my_tri on``: With two parameters, enable the Trigger object with id my_tri (enabled = True).
            - ``#tri my_tri off``: With two parameters, disable the Trigger object with id my_tri (enabled = False).
            - ``#tri my_tri del``: With two parameters, delete the Trigger object with id my_tri.
            - ``#tri {^[> ]*Duan Yu stumbles.+} {get duan}``: With two parameters, create a new Trigger object. Pick up Duan Yu when he is knocked down.

        Related commands:
            - #alias
            - #timer
            - #command
        """,
            "handle_wait": """
        The execution function of the embedded commands #wait / #wa, used for asynchronous delay waiting for a specified time, which is used for delay waiting between multiple commands.
        This function should not be called directly in the code.

        Usage:
            - #wa {ms}

        Parameters:
            - ms: Waiting time (milliseconds)

        Example:
            - ``eat liang;#wa 300;drink jiudai``
                Eat dry food, then execute "drink from the wine bag" after a 300-millisecond delay.

        Related commands:
            - #gag
            - #replace
        """,
            "handle_clear": """
        The execution function of the embedded commands #clear / #cls, used to clear the current session buffer and display.
        This function should not be called directly in the code.

        Usage:
            - #cls: Clear the current session buffer and display.
        """,
            "handle_message": """
        The execution function of the embedded commands #message / #mess, used to pop up a dialog box to display the given information.
        This function should not be called directly in the code.

        Usage:
            - #mess {msg}: Pop up a dialog box to display the information specified by {msg}.

        Parameters:
            :msg:  The information to be displayed in the pop-up window.

        Examples:
            - ``#mess This is a test line`` : Use a pop-up window to display "This is a test line".
            - ``#mess %line`` : Use a pop-up window to display the value of the system variable %line.
        """,
            "handle_disconnect": """
        The execution function of the embedded commands #disconnect / #dis, used to disconnect from the remote server (only effective when the remote server is already connected).
        This function should not be called directly in the code.

        Related commands:
            - #connect
            - #close
        """,
            "handle_memory": """
        Execution function for the embedded commands #memory / #mem, which shows
        the memory usage of the current session.
        This function should not be called directly from code.
        To see the full picture of memory usage, it is recommended to enable
        memory monitoring at startup with the -m option. If memory monitoring
        is started by running `#mem on` from the command line, allocations made
        before monitoring was enabled will not be shown.
        Note that memory monitoring introduces some performance overhead.
        In particular, enabling it with the -m option at runtime has even
        higher overhead, so you should balance the performance cost against
        the need to diagnose memory usage issues.

        Usage:
            - #mem on|start: start memory monitoring
            - #mem off|stop: stop memory monitoring
            - #mem filename|lineno: switch whether statistics are grouped by
            filename or by line number
            - #mem diff: show the difference between current memory usage and
            the previous snapshot
            - #mem: show the 5 locations with the highest current memory usage
        """,
        },
    },
    "pymud.sqlite.error.request.invalid": "Invalid SQLite request parameter",
    "pymud.sqlite.error.table.not.found": "SQLite table not found",
    "pymud.sqlite.error.database.invalid": "Database file not found or not a valid SQLite database",
    "pymud.sqlite.error.database.readonly": "The application database is read-only",
    "pymud.sqlite.error.database.busy": "Database is busy, please retry later",
    "pymud.sqlite.error.filter.invalid": "Invalid filter condition",
}
