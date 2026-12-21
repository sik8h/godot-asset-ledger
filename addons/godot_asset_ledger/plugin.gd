@tool
extends EditorPlugin

const PANEL_TITLE := "Asset Ledger"
const PYTHON_SETTING := "godot_asset_ledger/python_path"
const SCRIPT_SETTING := "godot_asset_ledger/script_path"
const SCRIPT_CANDIDATES: Array[String] = [
	"res://addons/godot_asset_ledger/asset_ledger.py",
	"res://asset_ledger.py",
	"res://addons/asset_ledger.py",
]

var _panel: VBoxContainer
var _python_edit: LineEdit
var _script_edit: LineEdit
var _scan_button: Button
var _report_button: Button
var _html_report_button: Button
var _open_html_button: Button
var _stats_button: Button
var _list_button: Button
var _last_html_report_path := ""
var _path_edit: LineEdit
var _origin_option: OptionButton
var _license_edit: LineEdit
var _add_button: Button
var _status_label: Label
var _output: RichTextLabel


func _enter_tree() -> void:
	_panel = VBoxContainer.new()
	_panel.name = "GodotAssetLedgerPanel"
	_panel.custom_minimum_size = Vector2(0.0, 240.0)

	var settings_row := HBoxContainer.new()
	_panel.add_child(settings_row)

	var python_label := Label.new()
	python_label.text = "Python:"
	settings_row.add_child(python_label)

	_python_edit = LineEdit.new()
	_python_edit.placeholder_text = _default_python_path()
	_python_edit.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	_python_edit.tooltip_text = "Python executable name or absolute path. Leave empty to use the platform default."
	settings_row.add_child(_python_edit)

	var script_label := Label.new()
	script_label.text = "Script:"
	settings_row.add_child(script_label)

	_script_edit = LineEdit.new()
	_script_edit.placeholder_text = "Auto-detect asset_ledger.py"
	_script_edit.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	_script_edit.tooltip_text = "Optional res:// or absolute path to asset_ledger.py. Leave empty to auto-detect it."
	settings_row.add_child(_script_edit)

	var add_row := HBoxContainer.new()
	_panel.add_child(add_row)

	var path_label := Label.new()
	path_label.text = "Path:"
	add_row.add_child(path_label)

	_path_edit = LineEdit.new()
	_path_edit.placeholder_text = "assets/textures/hero.png or assets/ui/**"
	_path_edit.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	_path_edit.tooltip_text = "Project-relative file, folder, or glob to record. A res:// prefix is accepted and stripped."
	add_row.add_child(_path_edit)

	var origin_label := Label.new()
	origin_label.text = "Origin:"
	add_row.add_child(origin_label)

	_origin_option = OptionButton.new()
	for origin in ["ai-generated", "ai-assisted", "self-made", "third-party"]:
		_origin_option.add_item(origin)
	_origin_option.selected = 2
	_origin_option.tooltip_text = "Where the asset came from."
	add_row.add_child(_origin_option)

	var license_label := Label.new()
	license_label.text = "License:"
	add_row.add_child(license_label)

	_license_edit = LineEdit.new()
	_license_edit.placeholder_text = "CC-BY 4.0"
	_license_edit.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	_license_edit.tooltip_text = "License name recorded for the asset. Scan flags entries with an empty license."
	add_row.add_child(_license_edit)

	_add_button = Button.new()
	_add_button.text = "Add"
	_add_button.tooltip_text = "Record the path in asset-ledger.json with the chosen origin and license."
	add_row.add_child(_add_button)

	var actions_row := HBoxContainer.new()
	_panel.add_child(actions_row)

	_scan_button = Button.new()
	_scan_button.text = "Scan"
	_scan_button.tooltip_text = "Audit the current project against asset-ledger.json."
	actions_row.add_child(_scan_button)

	_report_button = Button.new()
	_report_button.text = "Report"
	_report_button.tooltip_text = "Generate STEAM_AI_DISCLOSURE.md, ITCH_AI_DISCLOSURE.md, CREDITS.md, and AUDIT.md in the project root."
	actions_row.add_child(_report_button)

	_html_report_button = Button.new()
	_html_report_button.text = "HTML Report"
	_html_report_button.tooltip_text = "Generate ASSET_LEDGER_REPORT.html in the project root."
	actions_row.add_child(_html_report_button)

	_open_html_button = Button.new()
	_open_html_button.text = "Open HTML"
	_open_html_button.tooltip_text = "Open the last generated ASSET_LEDGER_REPORT.html in your browser."
	_open_html_button.disabled = true
	actions_row.add_child(_open_html_button)

	_stats_button = Button.new()
	_stats_button.text = "Stats"
	_stats_button.tooltip_text = "Show ledger statistics: entry counts, origin/kind/tool/license breakdown, AI share, and file coverage."
	actions_row.add_child(_stats_button)

	_list_button = Button.new()
	_list_button.text = "List"
	_list_button.tooltip_text = "List every ledger entry: path, kind, origin, tool, and license."
	actions_row.add_child(_list_button)

	_status_label = Label.new()
	_status_label.text = "Ready. The CLI remains the canonical interface; this panel is a prototype wrapper."
	_status_label.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	actions_row.add_child(_status_label)

	_output = RichTextLabel.new()
	_output.custom_minimum_size = Vector2(0.0, 160.0)
	_output.size_flags_vertical = Control.SIZE_EXPAND_FILL
	_output.selection_enabled = true
	_output.scroll_following = true
	_output.text = "Copy asset_ledger.py to the project root or this addon folder, then run Scan or Report.\n"
	_panel.add_child(_output)

	_load_settings()
	_scan_button.pressed.connect(_on_scan_pressed)
	_report_button.pressed.connect(_on_report_pressed)
	_html_report_button.pressed.connect(_on_html_report_pressed)
	_open_html_button.pressed.connect(_on_open_html_pressed)
	_stats_button.pressed.connect(_on_stats_pressed)
	_list_button.pressed.connect(_on_list_pressed)
	_add_button.pressed.connect(_on_add_pressed)
	_path_edit.text_submitted.connect(_on_add_submitted)
	_license_edit.text_submitted.connect(_on_add_submitted)
	_python_edit.text_submitted.connect(_on_setting_submitted)
	_script_edit.text_submitted.connect(_on_setting_submitted)
	_python_edit.focus_exited.connect(_save_settings)
	_script_edit.focus_exited.connect(_save_settings)

	add_control_to_bottom_panel(_panel, PANEL_TITLE)


func _exit_tree() -> void:
	_save_settings()
	if is_instance_valid(_panel):
		remove_control_from_bottom_panel(_panel)
		_panel.queue_free()
	_panel = null


func _on_scan_pressed() -> void:
	_run_command("scan")


func _on_report_pressed() -> void:
	_run_command("report")


func _on_html_report_pressed() -> void:
	var project_path := ProjectSettings.globalize_path("res://")
	_last_html_report_path = project_path.path_join("ASSET_LEDGER_REPORT.html")
	var exit_code := _run_command("report", PackedStringArray([
		project_path, "--format", "html",
	]))
	if FileAccess.file_exists(_last_html_report_path):
		_open_html_button.disabled = false
		_status_label.text = "HTML report written to %s (exit code %d)." % [_last_html_report_path, exit_code]
		_append_output("HTML report: %s\n" % _last_html_report_path)
	else:
		_open_html_button.disabled = true
		_append_output("ERROR: HTML report was not created at %s\n" % _last_html_report_path)


func _on_open_html_pressed() -> void:
	if _last_html_report_path.is_empty() or not FileAccess.file_exists(_last_html_report_path):
		_status_label.text = "Generate the HTML report first."
		_open_html_button.disabled = true
		return
	var error := OS.shell_open(_last_html_report_path)
	if error != OK:
		_status_label.text = "Could not open the HTML report (error %d)." % error
		_append_output("ERROR: OS.shell_open failed with error %d for %s\n" % [error, _last_html_report_path])
	else:
		_status_label.text = "Opened %s" % _last_html_report_path


func _on_stats_pressed() -> void:
	_run_command("stats")


func _on_list_pressed() -> void:
	_run_command("list")


func _on_add_submitted(_new_text: String) -> void:
	_on_add_pressed()


func _on_add_pressed() -> void:
	var target := _path_edit.text.strip_edges()
	if target.begins_with("res://"):
		target = target.trim_prefix("res://")
	if target.is_empty():
		_status_label.text = "Enter a path to record first."
		_append_output("ERROR: path is empty; nothing was recorded.\n")
		return
	var origin := _origin_option.get_item_text(_origin_option.selected)
	var extra := PackedStringArray([
		target,
		"--project", ProjectSettings.globalize_path("res://"),
		"--origin", origin,
	])
	var license_name := _license_edit.text.strip_edges()
	if not license_name.is_empty():
		extra.append_array(PackedStringArray(["--license", license_name]))
	_run_command("add", extra)


func _on_setting_submitted(_new_text: String) -> void:
	_save_settings()


func _run_command(command: String, extra_arguments := PackedStringArray()) -> int:
	_save_settings()

	var script_path := _resolve_script_path()
	if script_path.is_empty():
		_status_label.text = "asset_ledger.py was not found."
		_append_output(
			"ERROR: asset_ledger.py was not found.\n"
			+ "Copy it to res://asset_ledger.py or "
			+ "res://addons/godot_asset_ledger/asset_ledger.py, "
			+ "or set the Script field to its res:// or absolute path.\n"
		)
		return -1

	var python_path := _python_edit.text.strip_edges()
	if python_path.is_empty():
		python_path = _default_python_path()

	var arguments := PackedStringArray([script_path, command])
	if extra_arguments.is_empty():
		arguments.append(ProjectSettings.globalize_path("res://"))
	else:
		arguments.append_array(extra_arguments)
	var command_line := "%s %s" % [python_path, " ".join(arguments)]

	_set_buttons_disabled(true)
	_status_label.text = "Running %s... (the editor waits for the CLI to finish)" % command
	_append_output("\n$ %s\n" % command_line)

	var output: Array = []
	var exit_code := OS.execute(python_path, arguments, output, true)
	for chunk in output:
		_append_output(str(chunk))

	_set_buttons_disabled(false)
	_status_label.text = "%s finished with exit code %d." % [command.capitalize(), exit_code]
	_append_output("[exit code %d]\n" % exit_code)
	return exit_code


func _resolve_script_path() -> String:
	var configured := _script_edit.text.strip_edges()
	if not configured.is_empty():
		if configured.begins_with("res://") or configured.begins_with("user://"):
			return ProjectSettings.globalize_path(configured)
		return configured

	for candidate in SCRIPT_CANDIDATES:
		if FileAccess.file_exists(candidate):
			return ProjectSettings.globalize_path(candidate)
	return ""


func _default_python_path() -> String:
	if OS.has_feature("windows"):
		return "python"
	return "python3"


func _editor_settings() -> EditorSettings:
	return EditorInterface.get_editor_settings()


func _register_setting(settings: EditorSettings, key: String, hint_string: String) -> void:
	if not settings.has_setting(key):
		settings.set_setting(key, "")
	settings.set_initial_value(key, "", false)
	settings.add_property_info({
		"name": key,
		"type": TYPE_STRING,
		"hint": PROPERTY_HINT_GLOBAL_FILE,
		"hint_string": hint_string,
	})


func _load_settings() -> void:
	var settings := _editor_settings()
	_register_setting(settings, PYTHON_SETTING, "")
	_register_setting(settings, SCRIPT_SETTING, "*.py")
	if settings.has_setting(PYTHON_SETTING):
		_python_edit.text = str(settings.get_setting(PYTHON_SETTING))
	if settings.has_setting(SCRIPT_SETTING):
		_script_edit.text = str(settings.get_setting(SCRIPT_SETTING))


func _save_settings() -> void:
	if not is_instance_valid(_python_edit) or not is_instance_valid(_script_edit):
		return
	var settings := _editor_settings()
	settings.set_setting(PYTHON_SETTING, _python_edit.text.strip_edges())
	settings.set_setting(SCRIPT_SETTING, _script_edit.text.strip_edges())


func _set_buttons_disabled(disabled: bool) -> void:
	_scan_button.disabled = disabled
	_report_button.disabled = disabled
	_html_report_button.disabled = disabled
	_stats_button.disabled = disabled
	_list_button.disabled = disabled
	_add_button.disabled = disabled


func _append_output(text: String) -> void:
	_output.append_text(text)
