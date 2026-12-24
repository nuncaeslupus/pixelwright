// A flat drawing in the light of the room, in the colours of the room.
shader_type canvas_item;
#include "colour.gdshaderinc"

uniform sampler2D reach : filter_nearest;  // of each group, on the drawing with some relief
uniform sampler2D distances : filter_nearest;  // metres, from distance.png
uniform float metres;  // where the character stands
uniform vec3 around;  // light from no lamp in particular: fire, candles, moon
uniform vec3 weights;
uniform vec3 moon_lab;  // the moon's colour
uniform vec3 warm_lab;

varying vec2 place;

void vertex() {
	place = (MODEL_MATRIX * vec4(VERTEX, 0.0, 1.0)).xy;
}

void fragment() {
	ivec2 at = ivec2(floor(place));
	vec4 drawn = texture(TEXTURE, UV);
	if (drawn.a < 0.5 || texelFetch(distances, at, 0).r < metres) {
		discard;  // something of the room is in front
	}
	vec3 light = texelFetch(reach, at, 0).rgb;
	float warm = dot(light.rg * weights.rg + around.rg, vec2(1.0));
	float gain = gain_of(warm);
	float moon = smoothstep(0.08, 0.25, light.b);
	vec3 lab = to_lab(drawn.rgb);
	lab.x = min(97.0, lab.x * mix(gain, max(gain, 1.05), moon) + moon * 16.0);
	float seen = min(1.0, lab.x / 30.0);
	lab.yz += seen * (1.0 - moon) * 0.12 * warm_lab.yz * gain;
	lab.yz = mix(lab.yz, lab.yz * 0.45 + moon_lab.yz * 0.55, moon * seen);
	COLOR = vec4(nearest(lab), 1.0);
}
