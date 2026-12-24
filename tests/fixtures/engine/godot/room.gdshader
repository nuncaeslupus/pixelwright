// The picture, with the shadow that the character takes out of each group of lamps.
shader_type canvas_item;
#include "colour.gdshaderinc"

uniform sampler2D shade : filter_nearest;  // the picture without sun or moon on the ground
uniform sampler2D light_fire : filter_nearest;
uniform sampler2D light_candles : filter_nearest;
uniform sampler2D reach_with : filter_nearest;
uniform sampler2D reach_without : filter_nearest;
uniform vec4 weights;  // weight times `most` of fire and of candles, and how much is direct

void fragment() {
	vec3 was = texture(TEXTURE, UV).rgb;
	vec3 left = vec3(0.0);  // the mean of nine: no lone pixels in or beside a shadow
	for (int i = 0; i < 9; i++) {
		vec2 at = UV + vec2(float(i % 3 - 1), float(i / 3 - 1)) * TEXTURE_PIXEL_SIZE;
		vec3 all = texture(reach_without, at).rgb;
		vec3 one = clamp(texture(reach_with, at).rgb / max(all, vec3(1e-5)), 0.0, 1.0);
		left += mix(vec3(1.0), one, step(vec3(1e-5), all)) / 9.0;
	}
	vec3 lab = to_lab(was);
	vec3 under = texture(shade, UV).rgb;
	bool moonlit = distance(under, was) > 0.02;
	bool moonless = moonlit && left.b < 0.5;
	if (moonless) {
		lab = to_lab(under);
	}
	float fire = weights.x * pow(texture(light_fire, UV).r, 2.0);
	float candles = weights.y * pow(texture(light_candles, UV).r, 2.0);
	float now = fire * mix(1.0, left.r, weights.z) + candles * mix(1.0, left.g, weights.z);
	float ratio = gain_of(now) / gain_of(fire + candles);
	if (ratio < 0.985 && (moonless || !moonlit)) {  // the moon outshines the lamps
		lab.x *= ratio;
		COLOR.rgb = nearest(lab);
	} else {
		COLOR.rgb = moonless ? under : was;
	}
}
