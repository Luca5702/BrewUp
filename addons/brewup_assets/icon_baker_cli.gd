extends SceneTree
## Headless / Virtual-Framebuffer 3D-to-2D Isometric Icon Baker for Godot 4.
##
## Loads `.glb` models, frames their exact 3D AABB under a 45-degree isometric
## orthographic camera with warm tavern key + cool arcane rim lights on a
## transparent SubViewport, and saves crisp transparent PNG UI icons.
##
## Usage:
##   xvfb-run -a godot --rendering-driver opengl3 --path . \
##     -s res://addons/brewup_assets/icon_baker_cli.gd -- \
##     --input res://assets/models --output res://assets/icons/baked --size 256


func _initialize() -> void:
	call_deferred("_run_baker")


func _run_baker() -> void:
	var args := OS.get_cmdline_user_args()
	var in_dir := "res://assets/models"
	var out_dir := "res://assets/icons/baked"
	var icon_size := 256

	var i := 0
	while i < args.size():
		match args[i]:
			"--input":
				i += 1
				in_dir = args[i]
			"--output":
				i += 1
				out_dir = args[i]
			"--size":
				i += 1
				icon_size = int(args[i])
		i += 1

	DirAccess.make_dir_recursive_absolute(ProjectSettings.globalize_path(out_dir))

	# Build studio SubViewport
	var vp := SubViewport.new()
	vp.size = Vector2i(icon_size, icon_size)
	vp.transparent_bg = true
	vp.own_world_3d = true
	vp.world_3d = World3D.new()
	vp.msaa_3d = Viewport.MSAA_4X
	vp.render_target_update_mode = SubViewport.UPDATE_ALWAYS
	root.add_child(vp)

	var env := Environment.new()
	env.background_mode = Environment.BG_CLEAR_COLOR
	env.ambient_light_source = Environment.AMBIENT_SOURCE_COLOR
	env.ambient_light_color = Color(0.92, 0.88, 0.85)
	env.ambient_light_energy = 0.42
	var world_env := WorldEnvironment.new()
	world_env.environment = env
	vp.add_child(world_env)

	var key_light := DirectionalLight3D.new()
	key_light.rotation_degrees = Vector3(-52.0, -35.0, 0.0)
	key_light.light_color = Color(1.0, 0.96, 0.90)
	key_light.light_energy = 1.05
	vp.add_child(key_light)

	var rim_light := DirectionalLight3D.new()
	rim_light.rotation_degrees = Vector3(-25.0, 145.0, 0.0)
	rim_light.light_color = Color(0.68, 0.82, 1.0)
	rim_light.light_energy = 0.45
	vp.add_child(rim_light)

	var cam := Camera3D.new()
	cam.projection = Camera3D.PROJECTION_ORTHOGONAL
	cam.current = true
	vp.add_child(cam)

	var stage := Node3D.new()
	vp.add_child(stage)

	var files := _list_glb_files(in_dir)
	if files.is_empty():
		printerr("[icon_baker] No .glb files found in ", in_dir)
		quit(1)
		return

	for glb_res_path in files:
		var inst := _load_glb_instance(glb_res_path)
		if inst == null:
			printerr("[icon_baker] Failed to load ", glb_res_path)
			continue
		stage.add_child(inst)
		await process_frame

		var aabb := _compute_world_aabb(inst)
		var center := aabb.get_center()
		var max_span := maxf(maxf(aabb.size.x, aabb.size.y), maxf(aabb.size.z, 0.1))

		# 45-degree isometric studio angle
		var view_dir := Vector3(1.0, 0.95, 1.0).normalized()
		cam.look_at_from_position(center + view_dir * (max_span * 4.0), center, Vector3.UP)
		cam.size = max_span * 1.28

		# Wait frames for pipeline flush
		await process_frame
		await process_frame
		await process_frame

		var img := vp.get_texture().get_image()
		var stem := glb_res_path.get_file().get_basename()
		var out_abs := ProjectSettings.globalize_path(out_dir.path_join(stem + "_icon.png"))
		var err := img.save_png(out_abs)
		if err == OK:
			print("[icon_baker] Baked 3D icon -> ", out_abs)
		else:
			printerr("[icon_baker] Save failed (", err, "): ", out_abs)

		stage.remove_child(inst)
		inst.free()

	quit(0)


func _load_glb_instance(res_path: String) -> Node3D:
	var abs_path := ProjectSettings.globalize_path(res_path)
	var doc := GLTFDocument.new()
	var state := GLTFState.new()
	var err := doc.append_from_file(abs_path, state)
	if err != OK:
		return null
	return doc.generate_scene(state) as Node3D


func _list_glb_files(dir_path: String) -> Array[String]:
	var result: Array[String] = []
	var da := DirAccess.open(dir_path)
	if da == null:
		return result
	da.list_dir_begin()
	var fname := da.get_next()
	while fname != "":
		if not da.current_is_dir() and fname.to_lower().ends_with(".glb"):
			result.append(dir_path.path_join(fname))
		fname = da.get_next()
	da.list_dir_end()
	result.sort()
	return result


func _compute_world_aabb(node: Node3D) -> AABB:
	var meshes: Array[MeshInstance3D] = []
	_gather_meshes(node, meshes)
	if meshes.is_empty():
		return AABB(Vector3(-0.5, 0.0, -0.5), Vector3(1.0, 1.0, 1.0))
	var combined := AABB()
	var first := true
	for mi in meshes:
		if mi.mesh == null:
			continue
		var xf := node.global_transform.affine_inverse() * mi.global_transform
		var box := xf * mi.mesh.get_aabb()
		if first:
			combined = box
			first = false
		else:
			combined = combined.merge(box)
	return combined


func _gather_meshes(n: Node, out: Array[MeshInstance3D]) -> void:
	if n is MeshInstance3D:
		out.append(n as MeshInstance3D)
	for c in n.get_children():
		_gather_meshes(c, out)
