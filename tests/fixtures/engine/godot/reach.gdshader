// How much of each group of lamps reaches a surface: the red, green and blue of the lamps say
// which group they are (main.gd), so one picture answers for all of them.
shader_type spatial;
render_mode cull_disabled, ambient_light_disabled, specular_disabled, fog_disabled;

uniform bool any_side = false;  // the floor asks only if the light arrives, not from where

void fragment() {
	ALBEDO = vec3(1.0);
}

void light() {
	float faces = 1.0;
	if (!any_side) {
		// a drawing has little relief, so light goes a bit around its edge
		float wrap = LIGHT_IS_DIRECTIONAL ? 0.7 : 0.45;
		faces = clamp((dot(NORMAL, LIGHT) + wrap) / (1.0 + wrap), 0.0, 1.0);
	}
	DIFFUSE_LIGHT += faces * ATTENUATION * LIGHT_COLOR / PI;
}
