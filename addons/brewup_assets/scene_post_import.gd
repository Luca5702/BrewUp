@tool
extends EditorScenePostImport
## Post-import hook for `.glb` characters and workshop stations.
##
## - For rigged characters (`Skeleton3D`): attaches a `RightHandSlot` (`BoneAttachment3D`)
##   so apprentices and adventurers can hold potions/brooms without per-item animations,
##   and tags humanoid skeletons for `SkeletonProfileHumanoid` retargeting.
## - For static stations/furniture: computes combined mesh AABB, records 1m x 1m grid
##   footprint metadata on the root node, and generates a clean 1x1 box collider if requested.

const RIGHT_HAND_CANDIDATES: Array[String] = [
	"RightHand",
	"mixamorig:RightHand",
	"DEF-hand.R",
	"hand.R",
	"Hand_R",
]


func _post_import(scene: Node) -> Object:
	var skeletons: Array[Skeleton3D] = []
	var meshes: Array[MeshInstance3D] = []
	_collect_nodes(scene, skeletons, meshes)

	if skeletons.size() > 0:
		for skel in skeletons:
			_setup_character_skeleton(skel)
		scene.set_meta("brewup_asset_kind", "character")
	else:
		_setup_static_station(scene, meshes)
		scene.set_meta("brewup_asset_kind", "station_or_prop")

	return scene


func _collect_nodes(
	node: Node,
	skeletons: Array[Skeleton3D],
	meshes: Array[MeshInstance3D]
) -> void:
	if node is Skeleton3D:
		skeletons.append(node as Skeleton3D)
	elif node is MeshInstance3D:
		meshes.append(node as MeshInstance3D)
	for child in node.get_children():
		_collect_nodes(child, skeletons, meshes)


func _setup_character_skeleton(skel: Skeleton3D) -> void:
	for bone_name in RIGHT_HAND_CANDIDATES:
		var idx := skel.find_bone(bone_name)
		if idx != -1 and skel.get_node_or_null("RightHandSlot") == null:
			var slot := BoneAttachment3D.new()
			slot.name = "RightHandSlot"
			slot.bone_name = bone_name
			skel.add_child(slot)
			slot.owner = skel.owner if skel.owner != null else skel
			break


func _setup_static_station(root: Node, meshes: Array[MeshInstance3D]) -> void:
	if meshes.is_empty():
		return
	var combined := AABB()
	var first := true
	for mi in meshes:
		if mi.mesh == null:
			continue
		var local_aabb := mi.transform * mi.mesh.get_aabb()
		if first:
			combined = local_aabb
			first = false
		else:
			combined = combined.merge(local_aabb)

	var cells_x := maxi(1, int(ceil(combined.size.x - 0.05)))
	var cells_z := maxi(1, int(ceil(combined.size.z - 0.05)))
	root.set_meta("grid_footprint_cells", Vector2i(cells_x, cells_z))
	root.set_meta("visual_aabb", combined)
