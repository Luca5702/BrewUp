@tool
class_name SquashStretch3D
extends Node3D
## Zero-rig procedural animation component for alchemy stations, items, and slimes.
##
## Drives scale, subtle tilt, and high-frequency overbrew warning jitter so static
## Low-Poly meshes feel alive like Overcooked! and PlateUp! with zero skeletal overhead.

enum AnimMode {
	NONE,
	IDLE_BREATHE,
	WORKING_BOIL,
	REFINE_JITTER,
	SLIME_HOP,
}

@export var target_node: Node3D
@export var mode: AnimMode = AnimMode.NONE
@export_range(0.0, 2.0, 0.05) var intensity: float = 1.0

var _time: float = 0.0
var _base_scale: Vector3 = Vector3.ONE
var _base_pos: Vector3 = Vector3.ZERO
var _pop_tween: Tween


func _ready() -> void:
	var tgt := _get_target()
	if tgt != null:
		_base_scale = tgt.scale
		_base_pos = tgt.position


func _process(delta: float) -> void:
	var tgt := _get_target()
	if tgt == null:
		return

	_time += delta
	match mode:
		AnimMode.NONE:
			tgt.scale = tgt.scale.lerp(_base_scale, minf(1.0, delta * 12.0))
			tgt.position = tgt.position.lerp(_base_pos, minf(1.0, delta * 12.0))
		AnimMode.IDLE_BREATHE:
			var s := sin(_time * 2.6) * 0.03 * intensity
			tgt.scale = _base_scale * Vector3(1.0 - s * 0.5, 1.0 + s, 1.0 - s * 0.5)
		AnimMode.WORKING_BOIL:
			# Rhythmic cauldron bubbling squash & stretch (volume-preserving)
			var w := sin(_time * 9.5) * 0.075 * intensity
			tgt.scale = _base_scale * Vector3(1.0 - w * 0.5, 1.0 + w, 1.0 - w * 0.5)
			tgt.position = _base_pos
		AnimMode.REFINE_JITTER:
			# 125%-149% High-Purity / Overbrew warning: fast boil + horizontal rattle
			var w := sin(_time * 16.0) * 0.10 * intensity
			var jx := sin(_time * 47.0) * 0.025 * intensity
			var jz := cos(_time * 53.0) * 0.025 * intensity
			tgt.scale = _base_scale * Vector3(1.0 - w * 0.5, 1.0 + w, 1.0 - w * 0.5)
			tgt.position = _base_pos + Vector3(jx, 0.0, jz)
		AnimMode.SLIME_HOP:
			var phase := fmod(_time * 2.2, 1.0)
			var hop := maxf(0.0, sin(phase * PI))
			var squash := cos(phase * TAU) * 0.14 * intensity
			tgt.scale = _base_scale * Vector3(1.0 + squash, 1.0 - squash, 1.0 + squash)
			tgt.position = _base_pos + Vector3(0.0, hop * 0.22 * intensity, 0.0)


## Plays a snappy elastic pop when an item is picked up, placed, or bottled.
func play_pop(peak_stretch: float = 1.22, duration: float = 0.16) -> void:
	var tgt := _get_target()
	if tgt == null:
		return
	if _pop_tween != null and _pop_tween.is_running():
		_pop_tween.kill()
	tgt.scale = _base_scale * Vector3(1.0 / sqrt(peak_stretch), peak_stretch, 1.0 / sqrt(peak_stretch))
	_pop_tween = create_tween().set_trans(Tween.TRANS_ELASTIC).set_ease(Tween.EASE_OUT)
	_pop_tween.tween_property(tgt, "scale", _base_scale, duration)


func _get_target() -> Node3D:
	if target_node != null:
		return target_node
	return get_parent() as Node3D
