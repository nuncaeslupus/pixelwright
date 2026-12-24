extends Node
## Loads what `pw scene export` wrote and moves a flat drawing through its light.
## godot --path . -- <export folder> <where to write> [film]

const SIZE := Vector2i(320, 180)
const LAMP := 0.55 / (4.0 * PI * PI)  ## light of one watt on a pale surface, one metre away
const DIRECT := 0.5  ## of a lamp's light, what a person can stop; the rest comes off the walls

var metres := 7.2  ## how far the character stands
var folder: String
var told: Dictionary
var eye: Vector3
var focal: float
var horizon: float
var art: Image
var weight := {}
var on_character: SubViewport
var with: SubViewport
var without: SubViewport
var screen: SubViewport
var body: MeshInstance3D
var card: MeshInstance3D
var sprite: Sprite2D
var flames: Array[Dictionary] = []


func _ready() -> void:
	var words := OS.get_cmdline_user_args()
	folder = words[0]
	told = JSON.parse_string(FileAccess.get_file_as_string(folder.path_join("manifest.json")))
	eye = godot(told.camera.eye)
	focal = told.camera.focal_px
	horizon = told.camera.horizon
	art = Image.load_from_file("res://character.png")
	for light: Dictionary in told.lights:
		weight[light.group] = light.weight
	on_character = hidden_world(true)
	with = hidden_world(false)
	without = hidden_world(false)
	body = MeshInstance3D.new()
	body.cast_shadow = GeometryInstance3D.SHADOW_CASTING_SETTING_OFF
	body.material_override = reach_material(false)
	on_character.add_child(body)
	card = MeshInstance3D.new()
	card.cast_shadow = GeometryInstance3D.SHADOW_CASTING_SETTING_SHADOWS_ONLY
	card.material_override = reach_material(true)
	with.add_child(card)
	make_screen()
	if words.size() > 2:
		await film(words[1])
	else:
		await stills(words[1])
	get_tree().quit()


# --- the hidden 3D --------------------------------------------------------------------------


func godot(p: Array) -> Vector3:
	return Vector3(p[0], p[2], -p[1])


func reach_material(any_side: bool) -> ShaderMaterial:
	var material := ShaderMaterial.new()
	material.shader = load("res://reach.gdshader")
	material.set_shader_parameter("any_side", any_side)
	return material


## The model with its lamps. Either the room only stops light (for the character), or it only
## receives it (to see what the character takes away).
func hidden_world(room_stops: bool) -> SubViewport:
	var view := SubViewport.new()
	view.size = SIZE
	view.own_world_3d = true
	view.use_hdr_2d = true
	view.transparent_bg = room_stops
	view.render_target_update_mode = SubViewport.UPDATE_ALWAYS
	view.positional_shadow_atlas_size = 4096
	view.positional_shadow_atlas_16_bits = false
	for quarter in 4:
		view.set_positional_shadow_atlas_quadrant_subdiv(
				quarter, Viewport.SHADOW_ATLAS_QUADRANT_SUBDIV_4)
	add_child(view)
	var reader := GLTFDocument.new()
	var state := GLTFState.new()
	reader.append_from_file(folder.path_join(told.model), state)
	var room := reader.generate_scene(state)
	view.add_child(room)
	for node: Node in room.find_children("*", "", true, false):
		if node is Light3D or node is Camera3D:
			node.get_parent().remove_child(node)
			node.queue_free()
		elif node is MeshInstance3D:
			node.material_override = reach_material(true)
			if not room_stops:
				node.cast_shadow = GeometryInstance3D.SHADOW_CASTING_SETTING_OFF
			elif String(node.name) in told.no_shadow:
				node.visible = false
			else:
				node.cast_shadow = GeometryInstance3D.SHADOW_CASTING_SETTING_SHADOWS_ONLY
	var channel := {"fire": Color.RED, "candles": Color.GREEN, "moon": Color.BLUE}
	for light: Dictionary in told.lights:
		for lamp: Dictionary in light.lamps:
			var node: Light3D
			if lamp.kind == "sun":
				node = DirectionalLight3D.new()
				node.directional_shadow_mode = DirectionalLight3D.SHADOW_ORTHOGONAL
				node.directional_shadow_max_distance = 14.0
				node.light_energy = 1.0
				var way := godot(light.falls if light.falls else lamp.direction)
				node.basis = Basis.looking_at(way)
			else:
				node = OmniLight3D.new()
				node.position = godot(lamp.position)
				node.omni_range = 25.0
				node.omni_attenuation = 2.0
				node.light_energy = lamp.power * LAMP
			node.light_color = channel[light.group]
			node.shadow_enabled = true
			node.shadow_bias = 0.02
			node.shadow_normal_bias = 0.2
			node.shadow_blur = 0.4
			view.add_child(node)
	var camera := Camera3D.new()
	view.add_child(camera)
	camera.position = eye
	var near := 0.5
	camera.set_frustum(near * SIZE.y / focal,
			Vector2(0, near * (horizon - SIZE.y / 2.0) / focal), near, 40.0)
	camera.current = true
	return view


## The drawing upright at its place, one small square per pixel; each row is half a cylinder.
func relief(left: int, top: int, round_body: bool) -> ArrayMesh:
	var points := PackedVector3Array()
	var normals := PackedVector3Array()
	for y in art.get_height():
		var x := 0
		while x < art.get_width():
			if art.get_pixel(x, y).a < 0.5:
				x += 1
				continue
			var end := x
			while end < art.get_width() and art.get_pixel(end, y).a >= 0.5:
				end += 1
			var middle := (x + end) / 2.0
			var half := (end - x) / 2.0
			for i in range(x, end):
				var side := (i + 0.5 - middle) / half
				var out := sqrt(1.0 - side * side)
				var near := metres - (out * half * metres / focal if round_body else 0.0)
				var corners := [Vector2(0, 0), Vector2(1, 0), Vector2(1, 1),
						Vector2(0, 0), Vector2(1, 1), Vector2(0, 1)]
				for c: Vector2 in corners:
					points.append(eye + Vector3(
							(left + i + c.x - SIZE.x / 2.0) * near / focal,
							(horizon - top - y - c.y) * near / focal, -near))
					normals.append(Vector3(side, 0, out))
			x = end
	var arrays := []
	arrays.resize(Mesh.ARRAY_MAX)
	arrays[Mesh.ARRAY_VERTEX] = points
	arrays[Mesh.ARRAY_NORMAL] = normals
	var mesh := ArrayMesh.new()
	mesh.add_surface_from_arrays(Mesh.PRIMITIVE_TRIANGLES, arrays)
	return mesh


# --- the picture ----------------------------------------------------------------------------


func picture(name: String) -> ImageTexture:
	return ImageTexture.create_from_image(Image.load_from_file(folder.path_join(name)))


func light_of(group: String) -> Dictionary:
	return told.lights.filter(func(l: Dictionary) -> bool: return l.group == group)[0]


func lab_of(c: Color) -> Vector3:
	var v := c.srgb_to_linear()
	var f := [0.412453 * v.r + 0.357580 * v.g + 0.180423 * v.b,
			0.212671 * v.r + 0.715160 * v.g + 0.072169 * v.b,
			0.019334 * v.r + 0.119193 * v.g + 0.950227 * v.b]
	f = [f[0] / 0.950456, f[1], f[2] / 1.088754].map(func(t: float) -> float:
		return pow(t, 1.0 / 3.0) if t > 0.008856 else 7.787 * t + 16.0 / 116.0)
	return Vector3(116 * f[1] - 16, 500 * (f[0] - f[1]), 200 * (f[1] - f[2]))


func palette() -> ImageTexture:
	var found: Array[Vector3] = []
	for line in FileAccess.get_file_as_string(folder.path_join(told.palette)).split("\n"):
		var words := line.replace("\t", " ").split(" ", false)
		if words.size() >= 3 and words[0].is_valid_int():
			found.append(lab_of(Color8(int(words[0]), int(words[1]), int(words[2]))))
	var image := Image.create_empty(found.size(), 1, false, Image.FORMAT_RGBAF)
	for i in found.size():
		image.set_pixel(i, 0, Color(found[i].x, found[i].y, found[i].z))
	return ImageTexture.create_from_image(image)


## 16 bits per pixel: the engine reads a PNG as 8, so the file is opened here.
func distances() -> Image:
	var png := FileAccess.get_file_as_bytes(folder.path_join(told.distance.file))
	var packed := PackedByteArray()
	var at := 8
	while at < png.size():
		var length := (png[at] << 24) | (png[at + 1] << 16) | (png[at + 2] << 8) | png[at + 3]
		if png.slice(at + 4, at + 8).get_string_from_ascii() == "IDAT":
			packed.append_array(png.slice(at + 8, at + 8 + length))
		at += length + 12
	var stride := SIZE.x * 2
	var raw := packed.decompress((stride + 1) * SIZE.y, FileAccess.COMPRESSION_DEFLATE)
	var out := Image.create_empty(SIZE.x, SIZE.y, false, Image.FORMAT_RF)
	var above := PackedByteArray()
	above.resize(stride)
	for y in SIZE.y:
		var kind := raw[y * (stride + 1)]
		var row := raw.slice(y * (stride + 1) + 1, (y + 1) * (stride + 1))
		for i in stride:
			var a := row[i - 2] if i > 1 else 0
			var b := above[i]
			var c := above[i - 2] if i > 1 else 0
			var guess := 0
			match kind:
				1: guess = a
				2: guess = b
				3: guess = (a + b) >> 1
				4:
					var p := a + b - c
					var pa := absi(p - a)
					var pb := absi(p - b)
					var pc := absi(p - c)
					guess = a if pa <= pb and pa <= pc else (b if pb <= pc else c)
			row[i] = (row[i] + guess) & 255
		for x in SIZE.x:
			var steps := (row[2 * x] << 8) | row[2 * x + 1]
			out.set_pixel(x, y, Color(steps * float(told.distance.metres_per_step), 0, 0))
		above = row
	return out


func make_screen() -> void:
	screen = SubViewport.new()
	screen.size = SIZE
	screen.render_target_update_mode = SubViewport.UPDATE_ALWAYS
	screen.canvas_item_default_texture_filter = \
			Viewport.DEFAULT_CANVAS_ITEM_TEXTURE_FILTER_NEAREST
	add_child(screen)
	var c: Dictionary = told.light_curve
	var both := {"palette": palette(), "curve": Vector4(c.dark, c.bright, c.floor, c.gain)}
	both["colours"] = both.palette.get_width()
	var room := Sprite2D.new()
	room.centered = false
	room.texture = picture(told.background)
	var fire: Dictionary = light_of("fire")
	var candles: Dictionary = light_of("candles")
	room.material = canvas("room", both.merged({
		"shade": picture(told.shade),
		"light_fire": picture(fire.masks[0].file),
		"light_candles": picture(candles.masks[0].file),
		"reach_with": with.get_texture(),
		"reach_without": without.get_texture(),
		"weights": Vector4(fire.weight * fire.masks[0].most,
				candles.weight * candles.masks[0].most, DIRECT, 0),
	}))
	screen.add_child(room)
	var away := distances()
	for flame: Dictionary in told.flames:
		var strip := Sprite2D.new()
		strip.centered = false
		strip.texture = picture(flame.file)
		strip.hframes = int(flame.frames)
		strip.position = Vector2(flame.at[0], flame.at[1])
		var foot := Vector2i(int(flame.at[0] + flame.size[0] / 2), int(flame.at[1] + flame.size[1] - 1))
		screen.add_child(strip)
		flames.append({"away": away.get_pixelv(foot).r, "node": strip, "fps": flame.fps, "frames": int(flame.frames)})
	sprite = Sprite2D.new()
	sprite.centered = false
	sprite.z_index = 1
	sprite.texture = ImageTexture.create_from_image(art)
	sprite.material = canvas("character", both.merged({
		"reach": on_character.get_texture(),
		"distances": ImageTexture.create_from_image(away),
		"weights": Vector3(fire.weight, candles.weight, 1),
		"moon_lab": lab_of(Color(light_of("moon").lamps[0].colour)),
		"warm_lab": lab_of(Color(fire.lamps[0].colour)),
	}))
	screen.add_child(sprite)


func canvas(name: String, values: Dictionary) -> ShaderMaterial:
	var material := ShaderMaterial.new()
	material.shader = load("res://%s.gdshader" % name)
	for key: String in values:
		material.set_shader_parameter(key, values[key])
	return material


# --- what it writes -------------------------------------------------------------------------


## At a column of the picture: past the window, then nearer, between the bench and the table.
func stand(column: int, moon := true) -> Vector2i:
	metres = lerpf(7.2, 6.55, smoothstep(58, 88, column))
	sprite.material.set_shader_parameter("metres", metres - 0.05)
	for flame in flames:
		flame.node.z_index = 0 if flame.away > metres else 2
	var foot := roundi(horizon + focal * eye.y / metres)
	var at := Vector2i(column - art.get_width() / 2, foot - art.get_height())
	sprite.position = at
	body.mesh = relief(at.x, at.y, true)
	card.mesh = relief(at.x, at.y, false)
	for view: SubViewport in [on_character, with]:
		for node in view.get_children():
			if node is DirectionalLight3D:
				node.shadow_enabled = moon or view == on_character
				node.visible = moon or view == with
	# what comes off the walls: a part of what the maps have at the feet
	var around := Vector3.ZERO
	for i in 2:
		var light := light_of(["fire", "candles"][i])
		var map := Image.load_from_file(folder.path_join(light.masks[0].file))
		var value := map.get_pixel(clampi(column, 0, SIZE.x - 1), mini(foot, SIZE.y - 1)).r
		around[i] = (1 - DIRECT) * light.weight * light.masks[0].most * value * value
	sprite.material.set_shader_parameter("around", around)
	return at


func shot() -> Image:
	for i in 3:  # the hidden pictures first, then the one that uses them
		await RenderingServer.frame_post_draw
	return screen.get_texture().get_image()


func stills(out: String) -> void:
	var where := {}
	sprite.visible = false
	card.visible = false
	(await shot()).save_png(out.path_join("empty.png"))
	sprite.visible = true
	card.visible = true
	for name: String in ["moon-off", "moon-on", "bench"]:
		var at := stand(104 if name == "bench" else 47, name != "moon-off")
		where[name] = [at.x, at.y]
		(await shot()).save_png(out.path_join(name + ".png"))
	var file := FileAccess.open(out.path_join("where.json"), FileAccess.WRITE)
	file.store_string(JSON.stringify(where) + "\n")


## One walk from the door to the bench and back, ten pictures a second.
func film(out: String) -> void:
	var steps := 48
	for i in steps:
		stand(roundi(lerpf(30, 116, i / (steps - 1.0))))
		for flame in flames:
			flame.node.frame = int(i * flame.fps / 10.0) % flame.frames
		(await shot()).save_png(out.path_join("film-%03d.png" % i))
