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

	var actions_row := HBoxContainer.new()
	_panel.add_child(actions_row)

	_scan_button = Button.new()
	_scan_button.text = "Scan"
	_scan_button.tooltip_text = "Audit the current project against asset-ledger.json."
	actions_row.add_child(_scan_button)

	_report_button = Button.new()
	_report_button.text = "Report"
	_report_button.tooltip_text = "Generate STEAM_AI_DISCLOSURE.md, CREDITS.md, and AUDIT.md in the project root."
	actions_row.add_child(_report_button)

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


func _on_setting_submitted(_new_text: String) -> void:
	_save_settings()


func _run_command(command: String) -> void:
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
		return

	var python_path := _python_edit.text.strip_edges()
	if python_path.is_empty():
		python_path = _default_python_path()

	var project_path := ProjectSettings.globalize_path("res://")
	var arguments := PackedStringArray([script_path, command, project_path])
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


func _append_output(text: String) -> void:
	_output.append_text(text)
