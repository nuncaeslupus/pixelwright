// Lab colour, the light curve of the manifest, and the nearest colour of the scene's palette.
uniform sampler2D palette : filter_nearest;  // Lab, one colour per pixel
uniform int colours = 256;
uniform vec4 curve;  // dark, bright, floor, gain

vec3 to_lab(vec3 c) {
	vec3 v = mix(c / 12.92, pow((c + 0.055) / 1.055, vec3(2.4)), step(0.04045, c));
	vec3 xyz = vec3(dot(v, vec3(0.412453, 0.357580, 0.180423)) / 0.950456,
			dot(v, vec3(0.212671, 0.715160, 0.072169)),
			dot(v, vec3(0.019334, 0.119193, 0.950227)) / 1.088754);
	vec3 f = mix(7.787 * xyz + 16.0 / 116.0, pow(xyz, vec3(1.0 / 3.0)), step(0.008856, xyz));
	return vec3(116.0 * f.y - 16.0, 500.0 * (f.x - f.y), 200.0 * (f.y - f.z));
}

vec3 to_rgb(vec3 lab) {
	float y = (lab.x + 16.0) / 116.0;
	vec3 f = vec3(y + lab.y / 500.0, y, y - lab.z / 200.0);
	vec3 xyz = mix((f - 16.0 / 116.0) / 7.787, f * f * f, step(0.206893, f))
			* vec3(0.950456, 1.0, 1.088754);
	vec3 v = clamp(vec3(dot(xyz, vec3(3.240479, -1.537150, -0.498535)),
			dot(xyz, vec3(-0.969256, 1.875991, 0.041556)),
			dot(xyz, vec3(0.055648, -0.204043, 1.057311))), 0.0, 1.0);
	return mix(v * 12.92, 1.055 * pow(v, vec3(1.0 / 2.4)) - 0.055, step(0.0031308, v));
}

vec3 nearest(vec3 lab) {
	float best = 1e9;
	vec3 found = lab;
	for (int i = 0; i < colours; i++) {
		vec3 c = texelFetch(palette, ivec2(i, 0), 0).rgb;
		vec3 d = (c - lab) * vec3(1.0, 2.0, 2.0);
		float away = dot(d, d);
		if (away < best) {
			best = away;
			found = c;
		}
	}
	return to_rgb(found);
}

float gain_of(float light) {
	float t = clamp(log(max(light, 1e-5) / curve.x) / log(curve.y / curve.x), 0.0, 1.0);
	return curve.z + (curve.w - curve.z) * t * t * (3.0 - 2.0 * t);
}
