@tool
extends EditorPlugin

const MENU_BAKE_ICONS := "BrewUp: Bake 3D Model Icons"


func _enter_tree() -> void:
	add_custom_type(
		"SquashStretch3D",
		"Node3D",
		preload("res://addons/brewup_assets/squash_stretch_3d.gd"),
		null
	)
	add_tool_menu_item(MENU_BAKE_ICONS, _on_bake_icons_pressed)


func _exit_tree() -> void:
	remove_tool_menu_item(MENU_BAKE_ICONS)
	remove_custom_type("SquashStretch3D")


func _on_bake_icons_pressed() -> void:
	print("[BrewUpAssets] Run tools/bake_icons.sh or icon_baker_cli.gd to batch-render GLB icons.")
