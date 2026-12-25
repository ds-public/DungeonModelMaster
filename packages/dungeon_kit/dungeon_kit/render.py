"""ModernGL による描画。画面のない環境でも画像として描け、呼び出し側の画面にも直接描ける。"""

import functools
from dataclasses import dataclass, field, replace

import moderngl
import numpy as np
from PIL import Image

# 同時に計算する点光源の数
LAMPS = 8
# 縁の透過を、アンチエイリアスの標本へ割り振る設定（GL_SAMPLE_ALPHA_TO_COVERAGE）
COVERAGE = 0x809E

VEIL = """// 背景の絵がある場所の、遠くの見え方。途中までは霞（mist）を重ねるだけにし、最後の 15% で、その向きの絵に溶かす。
// 全体を絵に溶かすと、手前の壁に奥の木が透けて見える
vec3 beyond(vec3 c, float keep, vec3 fogColor, vec3 P, vec3 eye) {
	vec3 plain = mix(fogColor, c, keep);
	if (veiled <= 0.0) return plain;
	vec4 back = texelFetch(veil, ivec2(gl_FragCoord.xy), 0);
	vec3 misty = mix(c, fogColor, (1.0 - keep) * mist);
	return mix(plain, mix(misty, back.rgb, smoothstep(0.85, 1.0, length(P.xz - eye.xz) / reach) * back.a), veiled);
}
"""
VERTEX = """
#version 330
uniform mat4 viewProj, model;
uniform vec2 drift;
in vec3 pos; in vec3 nrm; in vec4 tan; in vec2 uv; in float shade;
out vec3 P, N, T, B; out vec2 UV; out float S;
void main() {
	vec4 w = model * vec4(pos, 1.0);
	P = w.xyz; N = mat3(model) * nrm; T = mat3(model) * tan.xyz; B = cross(N, T) * tan.w;
	UV = uv - drift; S = shade; gl_Position = viewProj * w;
}
"""
# まとめて描くもの。カメラを向く板（ビルボード）と、風の揺れも扱う。行の並びは boards.row に示す
FIELD_VERTEX = """
#version 330
uniform mat4 viewProj;
uniform vec2 drift;
uniform vec3 eye;
uniform float time;
in vec3 pos; in vec3 nrm; in vec4 tan; in vec2 uv; in float shade;
in vec4 rowX, rowY, rowZ; in vec3 stand;
out vec3 P, N, T, B; out vec2 UV; out float S;
flat out float board;
void main() {
	vec4 q = vec4(pos, 1.0);
	mat3 turn = transpose(mat3(rowX.xyz, rowY.xyz, rowZ.xyz));
	vec3 base = vec3(rowX.w, rowY.w, rowZ.w), wind = vec3(0.8, 0.0, 0.6);
	float size = length(turn[1]);
	P = vec3(dot(rowX, q), dot(rowY, q), dot(rowZ, q)); N = turn * nrm; T = turn * tan.xyz; board = 0.0;
	if (stand.x > 0.5) {
		vec3 to = eye - base;
		if (stand.x < 1.5) to.y = 0.0;
		vec3 right = cross(vec3(0.0, 1.0, 0.0), to);
		// 真上から見るときも、向きを決められるようにする
		right = length(right) > 1e-4 ? normalize(right) : vec3(1.0, 0.0, 0.0);
		to = length(to) > 1e-4 ? normalize(to) : vec3(0.0, 0.0, 1.0);
		P = base + size * (right * pos.x + cross(to, right) * pos.y + to * pos.z);
		N = vec3(0.0, 1.0, 0.0); T = right; wind = right; board = 1.0;
	}
	if (stand.y > 0.0) {
		// 近くのものがまとまって揺れるよう、場所に応じて少しずつ遅らせる
		float a = 6.2831853 * (time / stand.z + dot(base.xz, vec2(0.031, 0.047)));
		P += wind * size * stand.y * pos.y * pos.y * (sin(a) + 0.35 * sin(a * 2.7 + 1.3)) / 1.35;
	}
	B = cross(N, T) * tan.w; UV = uv - drift; S = shade; gl_Position = viewProj * vec4(P, 1.0);
}
"""
FRAGMENT = """
#version 330
uniform sampler2D colorMap, normalMap, veil;
uniform vec3 eye, lightPos, lightColor, lightDir, ambientUp, ambientDown, sunDir, sunColor, fogColor;
uniform vec3 lampPos[LAMPS], lampColor[LAMPS];
uniform float lampRange[LAMPS];
uniform int lampCount, lampMask, clip;
uniform float glow, veiled, mist, reach;
uniform float range, fogStart, fogEnd, spotCos, bumps, darkStart, darkEnd, deepStart, deepEnd;
in vec3 P, N, T, B; in vec2 UV; in float S;
out vec4 result;
VEILvoid main() {
	vec4 image = texture(colorMap, UV);
	vec3 albedo = image.rgb;
	float alpha = image.a;
	if (clip == 1) {
		// 縁を 1 画素の幅に絞り、アンチエイリアスの標本へ割り振る
		alpha = clamp((alpha - 0.5) / max(fwidth(alpha), 1e-4) + 0.5, 0.0, 1.0);
	}
	if (alpha <= 0.0) discard;
	vec3 t = mix(vec3(0.0, 0.0, 1.0), texture(normalMap, UV).xyz * 2.0 - 1.0, bumps);
	vec3 n = normalize(normalize(T) * t.x + normalize(B) * t.y + normalize(N) * t.z);
	vec3 l = lightPos - P; float d = length(l); l /= d;
	float k = max(dot(n, l) * 0.85 + 0.15, 0.0) / (1.0 + d * d / (range * range));
	if (spotCos > -1.0) k *= smoothstep(spotCos, mix(spotCos, 1.0, 0.45), dot(-l, lightDir));
	vec3 lit = lightColor * k * mix(S, 1.0, 0.25) + mix(ambientDown, ambientUp, n.y * 0.5 + 0.5) * S;
	// 影を描かない代わりに、くぼみの陰を太陽の光にも掛ける
	lit += sunColor * clamp(dot(n, sunDir) * 0.8 + 0.2, 0.0, 1.0) * mix(S, 1.0, 0.25);
	for (int i = 0; i < lampCount; i++) {
		if ((lampMask >> i & 1) == 0) continue;
		vec3 to = lampPos[i] - P; float far = length(to), near = far / lampRange[i];
		// 届く距離でちょうど 0 になる。壁に付けた灯りの真横が明るくなりすぎないよう、近くは抑える
		float fade = clamp(1.0 - near * near * near * near, 0.0, 1.0);
		lit += lampColor[i] * max(dot(n, to / max(far, 1e-3)) * 0.85 + 0.15, 0.0) * fade * fade / (1.0 + 10.0 * near * near) * mix(S, 1.0, 0.25);
	}
	vec3 c = albedo * lit;
	// 明るい部分だけをなだらかに抑え、白飛びを防ぐ
	c = mix(c, 1.0 - exp(-c * 1.25), smoothstep(0.35, 1.0, max(c.r, max(c.g, c.b))));
	// 光る材質は、周りの光によらず絵の色のまま見せる。抑えると、炎の芯が灰色に見える
	if (glow > 0.0) c = min(albedo * glow, 1.0);
	// 穴の中を、下へ行くほど闇に溶かす。遠くではフォグの色に合わせるため、フォグより先に掛ける
	c *= 1.0 - smoothstep(deepStart, deepEnd, -P.y);
	float f = clamp((length(P - eye) - fogStart) / max(fogEnd - fogStart, 1e-3), 0.0, 1.0);
	float keep = pow(1.0 - f, 1.4);
	// 天井のない場所で、壁を上へ行くほど闇に溶かす
	keep *= 1.0 - smoothstep(darkStart, darkEnd, P.y);
	result = vec4(beyond(c, keep, fogColor, P, eye), alpha);
}
""".replace("LAMPS", str(LAMPS)).replace("VEIL", VEIL)
# カメラを向く板は、向きで明るさが変わらないよう、上向きの面とみなす。灯りは、向きによらず同じ割合で受ける
FIELD_FRAGMENT = (FRAGMENT.replace("in vec3 P, N, T, B;", "flat in float board;\nin vec3 P, N, T, B;")
	.replace("normalize(N) * t.z);", "normalize(N) * t.z);\n\tif (board > 0.5) n = vec3(0.0, 1.0, 0.0);")
	.replace("max(dot(n, l) * 0.85 + 0.15, 0.0)", "(board > 0.5 ? 0.55 : max(dot(n, l) * 0.85 + 0.15, 0.0))")
	.replace("max(dot(n, to / max(far, 1e-3)) * 0.85 + 0.15, 0.0)", "(board > 0.5 ? 0.55 : max(dot(n, to / max(far, 1e-3)) * 0.85 + 0.15, 0.0))"))
LINE_VERTEX = """
#version 330
uniform mat4 viewProj;
in vec3 pos; in vec3 color;
out vec3 tint;
void main() { tint = color; gl_Position = viewProj * vec4(pos, 1.0); }
"""
LINE_FRAGMENT = """
#version 330
in vec3 tint;
out vec4 result;
void main() { result = vec4(tint, 1.0); }
"""
SPRITE_VERTEX = """
#version 330
uniform mat4 viewProj;
uniform vec3 eye, camRight, camUp, lightPos, lightColor, lightDir;
uniform vec3 lampPos[LAMPS], lampColor[LAMPS];
uniform float lampRange[LAMPS];
uniform int lampCount;
uniform float range, spotCos;
in vec2 corner;
in vec3 center, axis; in vec2 size; in float angle, layer; in vec4 tint; in float add, glow, facing; in vec3 ambient; in float mask; in vec3 sun;
out vec3 UV, P, L; out vec4 C; out float A, G;
void main() {
	vec3 look = cross(camUp, camRight), up = camUp, right = camRight;
	if (facing > 1.5) {
		// 進む向きを画面に写した方向を、絵の上にする
		vec3 flat_ = axis - look * dot(axis, look);
		if (length(flat_) > 1e-4) { up = normalize(flat_); right = cross(look, up); }
	} else if (facing > 0.5) up = vec3(0.0, 1.0, 0.0);
	vec2 q = mat2(cos(angle), sin(angle), -sin(angle), cos(angle)) * (corner * size);
	P = center + right * q.x + up * q.y;
	gl_Position = viewProj * vec4(P, 1.0);
	// 壁に食い込んだ板が直線で切れないよう、深さだけを手前に寄せる
	vec3 to = eye - center; float far = length(to);
	vec4 near = viewProj * vec4(P + to / max(far, 1e-4) * min(min(max(size.x, size.y) * 0.5, 0.25), far * 0.5), 1.0);
	if (near.w > 0.05) gl_Position.z = near.z / near.w * gl_Position.w;
	UV = vec3(corner + 0.5, layer); A = add; G = glow;
	// 通り抜けるときに、画面を急に覆わない
	C = vec4(tint.rgb, tint.a * smoothstep(0.3, 1.0, far));
	// 厚みのない塊とみなし、向きによらず中心の明るさで照らす
	vec3 l = lightPos - center; float d = length(l);
	float k = 0.55 / (1.0 + d * d / (range * range));
	if (spotCos > -1.0) k *= smoothstep(spotCos, mix(spotCos, 1.0, 0.45), dot(-l / max(d, 1e-4), lightDir));
	L = lightColor * k + ambient;
	int bits = int(mask + 0.5);
	for (int i = 0; i < lampCount; i++) {
		if ((bits >> i & 1) == 0) continue;
		float part = length(lampPos[i] - center) / lampRange[i], fade = clamp(1.0 - part * part * part * part, 0.0, 1.0);
		L += lampColor[i] * 0.55 * fade * fade / (1.0 + 10.0 * part * part);
	}
}
""".replace("LAMPS", str(LAMPS))
SPRITE_FRAGMENT = """
#version 330
uniform sampler2DArray sheet;
uniform sampler2D veil;
uniform vec3 eye, fogColor;
uniform float veiled, mist, reach, fogStart, fogEnd, darkStart, darkEnd, deepStart, deepEnd;
in vec3 UV, P, L; in vec4 C; in float A, G;
out vec4 result;
VEILvoid main() {
	vec4 image = texture(sheet, UV) * C;
	if (image.a <= 0.002) discard;
	vec3 c = G > 0.0 ? min(image.rgb * G, 1.0) : image.rgb * L;
	if (G <= 0.0) c = mix(c, 1.0 - exp(-c * 1.25), smoothstep(0.35, 1.0, max(c.r, max(c.g, c.b))));
	c *= 1.0 - smoothstep(deepStart, deepEnd, -P.y);
	float keep = pow(1.0 - clamp((length(P - eye) - fogStart) / max(fogEnd - fogStart, 1e-3), 0.0, 1.0), 1.4) * (1.0 - smoothstep(darkStart, darkEnd, P.y));
	// 重ねるものはフォグの色に近づけ、足すものは光を弱める
	result = mix(vec4(beyond(c, keep, fogColor, P, eye) * image.a, image.a), vec4(c * keep * image.a, 0.0), A);
}
""".replace("VEIL", VEIL)
# 画面の最も手前に重ねる粒（overlay）
OVERLAY_VERTEX = """
#version 330
uniform float aspect;
in vec2 corner;
in vec2 center, size; in float angle, layer; in vec4 tint; in float glow;
out vec3 UV; out vec4 C; out float G;
void main() {
	vec2 q = mat2(cos(angle), sin(angle), -sin(angle), cos(angle)) * (corner * size);
	gl_Position = vec4((center.x + q.x) / aspect, center.y + q.y, 0.0, 1.0);
	UV = vec3(corner + 0.5, layer); C = tint; G = glow;
}
"""
OVERLAY_FRAGMENT = """
#version 330
uniform sampler2DArray sheet;
uniform vec3 around;
in vec3 UV; in vec4 C; in float G;
out vec4 result;
void main() {
	vec4 image = texture(sheet, UV) * C;
	if (image.a <= 0.002) discard;
	// 白い雪が昼の空の前でくすまないよう、白飛びは抑えない
	vec3 c = min(image.rgb * around, 1.0);
	result = vec4(max(c, min(image.rgb * G, 1.0)) * image.a, image.a);
}
"""
SKY_VERTEX = """
#version 330
in vec2 pos;
out vec2 screen;
void main() { screen = pos; gl_Position = vec4(pos, 1.0, 1.0); }
"""
SKY_FRAGMENT = """
#version 330
uniform vec3 look, right, up, top, horizon;
uniform vec2 scale;
in vec2 screen;
out vec4 result;
void main() {
	vec3 d = normalize(look + right * screen.x * scale.x + up * screen.y * scale.y);
	result = vec4(mix(horizon, top, pow(clamp(d.y, 0.0, 1.0), 0.6)), 1.0);
}
"""

# 背景の空。地平より下は、地面が溶ける色（ground）にする
GROUND_FRAGMENT = """
#version 330
uniform vec3 look, right, up, top, horizon, ground;
uniform vec2 scale;
uniform float height, radius, base;
in vec2 screen;
out vec4 result;
void main() {
	vec3 d = normalize(look + right * screen.x * scale.x + up * screen.y * scale.y);
	result = vec4(mix(ground, mix(horizon, top, pow(clamp(d.y, 0.0, 1.0), 0.6)), smoothstep(-0.02, 0.02, d.y)),
		// 背景の絵の足元より手前にある床は、溶かさずに、絵の足元まで続ける
		step(base, height + d.y / max(length(d.xz), 1e-4) * radius));
}
"""
# カメラを囲む筒に貼った絵
LAYER_FRAGMENT = """
#version 330
uniform sampler2D picture;
uniform vec3 look, right, up, tint, ground;
uniform vec2 scale;
uniform float height, radius, low, high, turns, turn, haze, opacity, foot;
uniform bool far;
in vec2 screen;
out vec4 result;
void main() {
	vec3 d = look + right * screen.x * scale.x + up * screen.y * scale.y;
	float slope = d.y / max(length(d.xz), 1e-4);
	float y = far ? degrees(atan(slope)) : height + slope * radius;
	vec2 uv = vec2((atan(d.x, -d.z) / 6.28318531 + turn / 360.0) * turns, (y - low) / (high - low));
	// 真南で角度が 1 周分とぶ所に、細い線が出ないようにする
	vec2 dx = dFdx(uv), dy = dFdy(uv);
	dx.x -= round(dx.x); dy.x -= round(dy.x);
	vec4 image = textureGrad(picture, uv, dx, dy);
	// 遠景は、手前の絵の足元まで下端の色で延ばす。手前の木の間に、空の色が覗かないようにする
	if (uv.y > 1.0 || uv.y < 0.0 && !(far && height + slope * radius >= foot)) discard;
	result = vec4(mix(image.rgb * tint, ground, haze), image.a * opacity);
}
"""
COPY_FRAGMENT = """
#version 330
uniform sampler2D picture;
out vec4 result;
void main() { result = texelFetch(picture, ivec2(gl_FragCoord.xy), 0); }
"""
# 描き終えた画面の色味
TONE_FRAGMENT = """
#version 330
uniform sampler2D picture;
uniform vec3 tint;
uniform float saturation, brightness, contrast;
out vec4 result;
void main() {
	vec3 c = (texelFetch(picture, ivec2(gl_FragCoord.xy), 0).rgb * tint * brightness - 0.5) * contrast + 0.5;
	result = vec4(clamp(mix(vec3(dot(c, vec3(0.3, 0.59, 0.11))), c, saturation), 0.0, 1.0), 1.0);
}
"""


@dataclass
class Camera:
	eye: np.ndarray
	look: np.ndarray
	fov: float = 60.0

	def axes(self):
		look = np.asarray(self.look, float) / np.linalg.norm(self.look)
		# 真上や真下を向いたときも、右の向きを決められるようにする
		right = np.cross(look, (0, 1, 0)) if abs(look[1]) < 0.999 else np.array([1.0, 0, 0])
		right /= np.linalg.norm(right)
		return right, np.cross(right, look), look

	def matrix(self, aspect, near=0.05, far=200.0):
		right, up, look = self.axes()
		view = np.eye(4)
		view[0, :3], view[1, :3], view[2, :3] = right, up, -look
		view[:3, 3] = -view[:3, :3] @ np.asarray(self.eye, float)
		f = 1 / np.tan(np.radians(self.fov) / 2)
		return np.array([[f / aspect, 0, 0, 0], [0, f, 0, 0], [0, 0, -(far + near) / (far - near), -2 * far * near / (far - near)], [0, 0, -1, 0]]) @ view


@dataclass
class Lamp:
	"""場所の決まった点光源。range で光が 0 になる。"""

	position: np.ndarray
	color: tuple
	range: float


@dataclass(frozen=True)
class Finish:
	"""材質の見え方。alpha は空なら不透明、clip は縁で切り抜き、blend は半透明。glow が 0 より大きければ、周りの光によらず、この明るさで光る。

	flow は、絵が流れる速さ。1 秒に、絵の幅と高さの何枚分だけ右と上へ動くか。
	"""

	alpha: str = ""
	glow: float = 0.0
	flow: tuple = (0.0, 0.0)


def flowing(textures, flow):
	"""流れる速さを加えた、材質名 → テクスチャ。flow は 材質名 → Finish の flow。"""
	if not flow:
		return textures
	out = dict(textures)
	for name, rate in flow.items():
		color, normal, *rest = out[name]
		out[name] = color, normal, replace(rest[0] if rest else SOLID, flow=rate)
	return out


@dataclass(frozen=True)
class Look:
	"""置いたものごとに変える光。環境光を省くと Lighting の値を使う。lamps は、当たる点光源の番号のビット。"""

	ambient_up: tuple | None = None
	ambient_down: tuple | None = None
	lamps: int = -1
	# 太陽の光（来る向き, 色）
	sun: tuple | None = None


@dataclass(frozen=True)
class Layer:
	"""背景の絵の 1 枚。カメラを囲む筒に貼る。low と high は床からの高さ（m）で、far なら地平からの角度（度）。

	turns は 1 周で繰り返す数、turn は回す角度（度）、haze は地面の色を重ねる割合。
	"""

	picture: object
	low: float
	high: float
	turns: int = 4
	turn: float = 0.0
	color: tuple = (1, 1, 1)
	haze: float = 0.0
	far: bool = False
	opacity: float = 1.0


@dataclass(frozen=True)
class Sky:
	"""背景の絵のある空。layers は奥から順に並べる。radius は、筒の半径（m）。mist は、遠くのものにフォグの色を重ねる割合の上限。

	veil は、遠くのものを背景の絵に溶かす度合い。0 なら、これまでどおりフォグの色に溶かす。
	"""

	top: tuple
	horizon: tuple
	ground: tuple
	layers: tuple = ()
	radius: float = 200.0
	mist: float = 0.4
	veil: float = 1.0


@dataclass(frozen=True)
class Tone:
	"""画面全体の色味。"""

	saturation: float = 1.0
	brightness: float = 1.0
	contrast: float = 1.0
	tint: tuple = (1.0, 1.0, 1.0)


SOLID, PLAIN = Finish(), Look()


@dataclass
class Lighting:
	position: np.ndarray = field(default_factory=lambda: np.zeros(3))
	color: tuple = (1.95, 1.7, 1.3)
	range: float = 8.0
	direction: np.ndarray = field(default_factory=lambda: np.array([0, 0, -1.0]))
	spot: float = 0.0
	ambient_up: tuple = (0.24, 0.30, 0.36)
	ambient_down: tuple = (0.22, 0.24, 0.20)
	fog: tuple = (1e6, 2e6)
	fog_color: tuple = (0, 0, 0)
	# 闇に溶け始める高さと、溶けきる高さ
	dark: tuple = (1e6, 2e6)
	# 床より下で、闇に溶け始める深さと、溶けきる深さ
	deep: tuple = (1e6, 2e6)
	# 点光源（Lamp）。LAMPS 個まで
	lamps: list = field(default_factory=list)
	# 太陽や月の光（来る向き, 色）
	sun: tuple = ((0, 1, 0), (0, 0, 0))


def _active(method):
	"""同じプロセスにほかの描画環境があっても、自分の環境で実行する。"""
	@functools.wraps(method)
	def run(self, *args, **options):
		with self.ctx:
			self.ctx.gc()
			return method(self, *args, **options)
	return run


class Renderer:
	"""描画の環境と、描画先。

	context を省くと、画面のない環境を作り、close で解放する。画面に直接描くには、画面側の環境を選んだ状態で
	moderngl.create_context() を呼び、その結果を渡す。この場合、環境そのものは解放しない。
	"""

	# 切り替えに備えて残しておく、描画先の数
	KEEP = 4

	def __init__(self, size, samples=8, context=None):
		self.owned = context is None
		self.ctx = moderngl.create_standalone_context() if self.owned else context
		# 不要になった資源は、自分の環境に切り替えてから解放する。即時に解放すると、ほかの環境の同じ番号の資源を消してしまう
		self.ctx.gc_mode = "context_gc"
		self._prepare(samples)
		self.resize(size)

	@_active
	def _prepare(self, samples):
		self.program = self.ctx.program(vertex_shader=VERTEX, fragment_shader=FRAGMENT)
		self.field = self.ctx.program(vertex_shader=FIELD_VERTEX, fragment_shader=FIELD_FRAGMENT)
		self.sky = self.ctx.program(vertex_shader=SKY_VERTEX, fragment_shader=SKY_FRAGMENT)
		corners = self.ctx.buffer(np.array([-1, -1, 3, -1, -1, 3], "f4").tobytes())
		self.screen = self.ctx.vertex_array(self.sky, [(corners, "2f", "pos")])
		# 画面全体を塗るもの。名前 → (プログラム, 頂点)
		self.passes = {}
		for name, code in (("ground", GROUND_FRAGMENT), ("layer", LAYER_FRAGMENT), ("copy", COPY_FRAGMENT), ("tone", TONE_FRAGMENT)):
			program = self.ctx.program(vertex_shader=SKY_VERTEX, fragment_shader=code)
			self.passes[name] = program, self.ctx.vertex_array(program, [(corners, "2f", "pos")])
		self.lines = self.ctx.program(vertex_shader=LINE_VERTEX, fragment_shader=LINE_FRAGMENT)
		self.sprite = self.ctx.program(vertex_shader=SPRITE_VERTEX, fragment_shader=SPRITE_FRAGMENT)
		self.overlay = self.ctx.program(vertex_shader=OVERLAY_VERTEX, fragment_shader=OVERLAY_FRAGMENT)
		self.corners = self.ctx.buffer(np.array([(-.5, -.5), (.5, -.5), (-.5, .5), (.5, .5)], "f4").tobytes())
		self.samples = min(samples, self.ctx.max_samples)
		self.buffers = {}

	@_active
	def resize(self, size):
		"""描く大きさを変える。"""
		size = (max(1, int(size[0])), max(1, int(size[1])))
		found = self.buffers.pop(size, None)
		if found is None:
			found = (self.ctx.framebuffer([self.ctx.renderbuffer(size, 3, samples=self.samples)], self.ctx.depth_renderbuffer(size, samples=self.samples)),
				self.ctx.framebuffer([self.ctx.renderbuffer(size, 3)]), {})
		self.buffers[size] = found
		while len(self.buffers) > self.KEEP:
			del self.buffers[next(iter(self.buffers))]
		self.size, (self.multi, self.target, self.extra) = size, found

	def _extra(self, name):
		"""読み返せる描画先。背景や色味を使うときにだけ作る。"""
		if name not in self.extra:
			texture = self.ctx.texture(self.size, 4)
			texture.filter = moderngl.NEAREST, moderngl.NEAREST
			self.extra[name] = self.ctx.framebuffer([texture]), texture
		return self.extra[name]

	def _fill(self, name, texture=None, **values):
		"""画面全体を塗る。"""
		program, vertices = self.passes[name]
		if texture is not None:
			texture.use(0)
			program["picture"].value = 0
		for k, v in values.items():
			if k in program:
				program[k].value = v
		vertices.render()

	def _backdrop(self, sky, camera):
		"""背景を描き、遠くのものを溶かすときに読み返せるよう残す。"""
		right, up, look = camera.axes()
		tall = np.tan(np.radians(camera.fov) / 2)
		view = {"look": tuple(map(float, look)), "right": tuple(map(float, right)), "up": tuple(map(float, up)), "scale": (float(tall * self.size[0] / self.size[1]), float(tall))}
		buffer, texture = self._extra("backdrop")
		buffer.use()
		self.ctx.disable(moderngl.DEPTH_TEST)
		near = [v.low for v in sky.layers if not v.far]
		self._fill("ground", top=sky.top, horizon=sky.horizon, ground=sky.ground, height=float(camera.eye[1]), radius=float(sky.radius), base=float(min(near, default=-1e9)), **view)
		self.ctx.enable(moderngl.BLEND)
		self.ctx.blend_func = moderngl.SRC_ALPHA, moderngl.ONE_MINUS_SRC_ALPHA, moderngl.ONE, moderngl.ONE_MINUS_SRC_ALPHA
		for v in sky.layers:
			self._fill("layer", v.picture, tint=v.color, ground=sky.ground, height=float(camera.eye[1]), radius=float(sky.radius), low=float(v.low), high=float(v.high),
				turns=float(v.turns), turn=float(v.turn), haze=float(v.haze), opacity=float(v.opacity), far=bool(v.far), foot=float(min(near, default=1e9)), **view)
		self.ctx.disable(moderngl.BLEND)
		self.multi.use()
		self._fill("copy", texture)
		self.ctx.enable(moderngl.DEPTH_TEST)
		texture.use(2)

	def close(self):
		if self.owned:
			self.ctx.release()
			return
		with self.ctx:
			self.multi = self.target = self.extra = self.passes = self.program = self.field = self.sky = self.screen = self.lines = self.sprite = self.overlay = self.corners = None
			self.buffers = {}
			self.ctx.gc()

	def __enter__(self):
		return self

	def __exit__(self, *_):
		self.close()

	@_active
	def texture(self, image, sharp=False, around=False, tile=False):
		"""sharp は、近くで見たときに画素の形を残す。around は、横にだけ並べる背景の絵とする。tile は、切り抜いた絵も並べて使う（流れる絵）。"""
		image = image.convert("RGBA" if image.mode in ("RGBA", "LA", "PA") else "RGB").transpose(Image.Transpose.FLIP_TOP_BOTTOM)
		out = self.ctx.texture(image.size, len(image.getbands()), image.tobytes(), alignment=1)
		# 切り抜いた絵は並べないため、反対側の端の色がにじまないようにする
		out.repeat_x = out.repeat_y = tile or len(image.getbands()) == 3
		if around:
			out.repeat_x, out.repeat_y = True, False
		out.build_mipmaps()
		out.filter = (moderngl.LINEAR_MIPMAP_LINEAR, moderngl.NEAREST if sharp else moderngl.LINEAR)
		out.anisotropy = 8.0
		return out

	@_active
	def sheet(self, images, sharp=False):
		"""粒子の絵を 1 つにまとめる。並べた順が、絵の番号になる。大きさは最も大きいものに揃える。"""
		size = max(i.width for i in images), max(i.height for i in images)
		data = b"".join(i.convert("RGBA").resize(size, Image.Resampling.BICUBIC if i.size != size else None).transpose(Image.Transpose.FLIP_TOP_BOTTOM).tobytes() for i in images)
		out = self.ctx.texture_array((*size, len(images)), 4, data, alignment=1)
		out.repeat_x = out.repeat_y = False
		out.build_mipmaps()
		out.filter = (moderngl.LINEAR_MIPMAP_LINEAR, moderngl.NEAREST if sharp else moderngl.LINEAR)
		return out

	@_active
	def upload(self, mesh):
		"""材質名 → 描画用のデータ。"""
		return {m: self.ctx.vertex_array(self.program, [(self.ctx.buffer(rows), "3f 3f 4f 2f 1f", "pos", "nrm", "tan", "uv", "shade")]) for m, rows in self._rows(mesh)}

	@_active
	def plant(self, mesh):
		"""まとめて描くもの（draw の fields）に使う、材質名 → 描画用のデータ。"""
		return {m: self.ctx.buffer(rows) for m, rows in self._rows(mesh)}

	def _rows(self, mesh):
		rows = np.hstack([mesh.position, mesh.normal, mesh.tangents()[0], mesh.uv, mesh.shade[:, None]]).astype("f4")
		slot = np.repeat(mesh.slot, 3)
		return [(m, rows[slot == i].tobytes()) for i, m in enumerate(mesh.materials) if (slot == i).any()]

	@_active
	def bake(self, items):
		"""動かないパーツを、テクスチャごとに 1 つへまとめる。items は (Mesh, 行列, 材質名 → テクスチャの名前)。"""
		groups = {}
		cache = {}
		for mesh, matrix, names in items:
			if id(mesh) not in cache:
				rows = np.hstack([mesh.position, mesh.normal, mesh.tangents()[0], mesh.uv, mesh.shade[:, None]])
				slot = np.repeat(mesh.slot, 3)
				cache[id(mesh)] = [(m, rows[slot == i]) for i, m in enumerate(mesh.materials)]
			turn = matrix[:3, :3].T
			for material, rows in cache[id(mesh)]:
				v = rows.copy()
				v[:, :3] = v[:, :3] @ turn + matrix[:3, 3]
				v[:, 3:6], v[:, 6:9] = v[:, 3:6] @ turn, v[:, 6:9] @ turn
				groups.setdefault(names[material], []).append(v)
		return {k: self.ctx.vertex_array(self.program, [(self.ctx.buffer(np.concatenate(v).astype("f4").tobytes()), "3f 3f 4f 2f 1f", "pos", "nrm", "tan", "uv", "shade")])
			for k, v in groups.items()}

	def _surface(self, vao, textures, look, light, p=None, instances=1):
		"""1 つの材質を描く。設定は、直前と違うものだけを送る。"""
		p, (color, normal, *rest) = p or self.program, textures
		finish = rest[0] if rest else SOLID
		old_finish, old_look = self.state[p]
		cut = finish.alpha == "clip"
		if cut != self.cut:
			(self.ctx.enable_direct if cut else self.ctx.disable_direct)(COVERAGE)
			self.cut = cut
		if finish != old_finish:
			if cut != (old_finish.alpha == "clip"):
				p["clip"].value = int(cut)
			p["glow"].value = float(finish.glow)
			if finish.flow != old_finish.flow:
				# 長く動かしても粗くならないよう、1 枚分を超えた量は捨ててから渡す
				p["drift"].value = tuple(float(v * self.time % 1.0) for v in finish.flow)
		if look is not old_look and look != old_look:
			p["ambientUp"].value = tuple(map(float, light.ambient_up if look.ambient_up is None else look.ambient_up))
			p["ambientDown"].value = tuple(map(float, light.ambient_down if look.ambient_down is None else look.ambient_down))
			p["lampMask"].value = look.lamps
			p["sunDir"].value, p["sunColor"].value = light.sun if look.sun is None else look.sun
		self.state[p] = finish, look
		color.use(0)
		normal.use(1)
		vao.render(instances=instances)

	def _field(self, data, rows, textures, look, light):
		"""同じ形と材質のものを、1 度にまとめて描く。"""
		rows = np.ascontiguousarray(rows, "f4")
		vao = self.ctx.vertex_array(self.field, [(data, "3f 3f 4f 2f 1f", "pos", "nrm", "tan", "uv", "shade"), (self.ctx.buffer(rows.tobytes()), "4f 4f 4f 3f/i", "rowX", "rowY", "rowZ", "stand")])
		self._surface(vao, textures, look, light, self.field, len(rows))

	def _sprites(self, sheet, rows, camera, projection, shared):
		"""粒子を、奥から順に描く。色に不透明度を掛けておき、重ねるものと足すものを、同じ設定で混ぜて描く。"""
		p = self.sprite
		right, up, look = camera.axes()
		rows = rows[np.argsort(-((rows[:, :3] - camera.eye) @ look), kind="stable")]
		p["viewProj"].write(projection)
		for k, v in {**shared, "camRight": tuple(map(float, right)), "camUp": tuple(map(float, up)), "sheet": 0, "veil": 2}.items():
			if k in p:
				p[k].value = v
		sheet.use(0)
		self.ctx.disable(moderngl.CULL_FACE)
		self.ctx.enable(moderngl.BLEND)
		self.ctx.blend_func = moderngl.ONE, moderngl.ONE_MINUS_SRC_ALPHA
		self.multi.depth_mask = False
		names = "center", "axis", "size", "angle", "layer", "tint", "add", "glow", "facing", "ambient", "mask"
		self.ctx.vertex_array(p, [(self.corners, "2f", "corner"), (self.ctx.buffer(np.asarray(rows, "f4").tobytes()), "3f 3f 2f 1f 1f 4f 1f 1f 1f 3f 1f/i", *names)]).render(moderngl.TRIANGLE_STRIP, 4, instances=len(rows))
		self.multi.depth_mask = True
		self.ctx.disable(moderngl.BLEND)

	def _overlay(self, sheet, rows, around):
		"""画面に直接重ねる粒を、並べた順に描く。"""
		p = self.overlay
		p["aspect"].value, p["around"].value, p["sheet"].value = self.size[0] / self.size[1], tuple(map(float, around)), 0
		sheet.use(0)
		self.ctx.disable(moderngl.CULL_FACE | moderngl.DEPTH_TEST)
		self.ctx.enable(moderngl.BLEND)
		self.ctx.blend_func = moderngl.ONE, moderngl.ONE_MINUS_SRC_ALPHA
		self.ctx.vertex_array(p, [(self.corners, "2f", "corner"), (self.ctx.buffer(np.asarray(rows, "f4").tobytes()), "2f 2f 1f 1f 4f 1f/i", "center", "size", "angle", "layer", "tint", "glow")]).render(moderngl.TRIANGLE_STRIP, 4, instances=len(rows))
		self.ctx.disable(moderngl.BLEND)
		self.ctx.enable(moderngl.DEPTH_TEST)

	@_active
	def draw(self, items, camera, light, background=(0, 0, 0), bumps=True, sky=None, wire=False, lines=None, output=None, sprites=None, tone=None, time=0.0, fields=(), overlay=None):
		"""items は (upload か bake の結果, 配置の行列, 名前 → (色, 法線) のテクスチャ) の一覧。

		テクスチャの組に、3 つ目として Finish を加えると、透過と発光を指定できる。
		items の 4 つ目に Look を加えると、そのものに当たる光を変えられる。
		半透明のものは、不透明なものの後に、遠いものから順に描く。
		sky は (天頂の色, 地平の色) か Sky。指定すると background の代わりに空を描く。
		tone は、描き終えた画面に掛ける色味（Tone）。
		time は、流れる絵（Finish の flow）の時刻（秒）。
		fields は、同じ形をまとめて描くものの一覧。(plant の結果, boards.row の行の配列, 名前 → テクスチャ, Look)。
		sprites は (sheet の結果, particle.sprites の行の配列)。半透明のものの後に描く。
		overlay は (sheet の結果, Overlay.rows の行の配列, 周りの明るさ)。フォグを受けず、すべての手前に描く。色味は掛かる。
		wire は面を線で描く。lines は (位置, 色) の行の配列で、2 行で 1 本の線になる。
		output を省くと、描いた内容を Pillow の画像で返す。output に、画面側の描画先（framebuffer）の番号を指定すると、
		画像を読み戻さずにそこへ写し、None を返す。描画先の大きさは、resize で指定した大きさと同じにする。
		"""
		p = self.program
		self.multi.use()
		# 画面側が変えた設定（半透明など）を引き継がない
		self.ctx.enable_only(moderngl.DEPTH_TEST | moderngl.CULL_FACE)
		self.ctx.clear(*background)
		if isinstance(sky, Sky):
			self._backdrop(sky, camera)
		elif sky is not None:
			right, up, look = camera.axes()
			high = np.tan(np.radians(camera.fov) / 2)
			for k, v in {"look": look, "right": right, "up": up, "top": sky[0], "horizon": sky[1], "scale": (high * self.size[0] / self.size[1], high)}.items():
				self.sky[k].value = tuple(float(q) for q in v)
			self.ctx.disable(moderngl.DEPTH_TEST)
			self.screen.render()
			self.ctx.enable(moderngl.DEPTH_TEST)
		projection = camera.matrix(self.size[0] / self.size[1]).T.astype("f4").tobytes()
		programs = (self.program, self.field) if fields else (self.program,)
		vectors = {"eye": camera.eye, "lightPos": light.position, "lightColor": light.color, "lightDir": light.direction,
			"ambientUp": light.ambient_up, "ambientDown": light.ambient_down, "sunDir": light.sun[0], "sunColor": light.sun[1], "fogColor": light.fog_color}
		vectors = {k: tuple(float(q) for q in v) for k, v in vectors.items()}
		numbers = {"range": light.range, "fogStart": light.fog[0], "fogEnd": light.fog[1], "bumps": float(bumps), "darkStart": light.dark[0], "darkEnd": light.dark[1],
			"deepStart": light.deep[0], "deepEnd": light.deep[1], **({"veiled": sky.veil, "mist": sky.mist, "reach": sky.radius} if isinstance(sky, Sky) else {"veiled": 0.0, "mist": 0.0, "reach": 1.0}),
			"spotCos": np.cos(np.radians(light.spot)) if light.spot else -1.0}
		numbers = {k: float(v) for k, v in numbers.items()}
		lamps = light.lamps[:LAMPS]
		rows, rest = {"lampCount": len(lamps)}, LAMPS - len(lamps)
		if lamps:
			rows["lampPos"] = [tuple(map(float, v.position)) for v in lamps] + [(0.0,) * 3] * rest
			rows["lampColor"] = [tuple(map(float, v.color)) for v in lamps] + [(0.0,) * 3] * rest
			rows["lampRange"] = [float(v.range) for v in lamps] + [1.0] * rest
		for q in programs:
			q["viewProj"].write(projection)
			for k, v in {**vectors, **numbers, **rows, "colorMap": 0, "normalMap": 1, "veil": 2, "clip": 0, "glow": 0.0, "lampMask": -1, "drift": (0.0, 0.0)}.items():
				q[k].value = v
		self.ctx.wireframe = wire
		self.state, self.cut, later, eye = dict.fromkeys(programs, (SOLID, PLAIN)), False, [], np.asarray(camera.eye, float)
		self.time = time
		for parts, matrix, textures, *look in items:
			placed = False
			for material, vao in parts.items():
				if len(textures[material]) > 2 and textures[material][2].alpha == "blend":
					later.append((-np.linalg.norm(np.asarray(matrix)[:3, 3] - eye), len(later), matrix, vao, textures[material], look[0] if look else PLAIN, None))
					continue
				if not placed:
					p["model"].write(np.asarray(matrix).T.astype("f4").tobytes())
					placed = True
				self._surface(vao, textures[material], look[0] if look else PLAIN, light)
		if fields:
			self.field["time"].value = float(time)
		for parts, places, textures, look in fields:
			for material, data in parts.items():
				if len(textures[material]) > 2 and textures[material][2].alpha == "blend":
					# 半透明の板は、奥から順に重ねるため、1 枚ずつ描く
					later += [(-np.linalg.norm(r[[3, 7, 11]] - eye), len(later) + i, None, data, textures[material], look, r[None]) for i, r in enumerate(places)]
				else:
					self._field(data, places, textures[material], look, light)
		if later:
			self.ctx.enable(moderngl.BLEND)
			self.ctx.blend_func = moderngl.SRC_ALPHA, moderngl.ONE_MINUS_SRC_ALPHA
			self.multi.depth_mask = False
			for _, _, matrix, vao, textures, look, places in sorted(later, key=lambda v: v[:2]):
				if places is not None:
					self._field(vao, places, textures, look, light)
					continue
				p["model"].write(np.asarray(matrix).T.astype("f4").tobytes())
				self._surface(vao, textures, look, light)
			self.multi.depth_mask = True
			self.ctx.disable(moderngl.BLEND)
		self.ctx.disable_direct(COVERAGE)
		self.ctx.wireframe = False
		if sprites is not None and len(sprites[1]):
			self._sprites(*sprites, camera, projection, {**vectors, **numbers, **rows})
		if lines is not None and len(lines):
			self.lines["viewProj"].write(projection)
			self.ctx.vertex_array(self.lines, [(self.ctx.buffer(np.asarray(lines, "f4").tobytes()), "3f 3f", "pos", "color")]).render(moderngl.LINES)
		if overlay is not None and len(overlay[1]):
			self._overlay(*overlay)
		target = self.target
		if tone is not None and tone != Tone():
			flat, texture = self._extra("flat")
			self.ctx.copy_framebuffer(flat, self.multi)
			target = self._extra("toned")[0]
			target.use()
			self.ctx.disable(moderngl.DEPTH_TEST | moderngl.CULL_FACE)
			self._fill("tone", texture, tint=tuple(map(float, tone.tint)), saturation=tone.saturation, brightness=tone.brightness, contrast=tone.contrast)
		else:
			self.ctx.copy_framebuffer(target, self.multi)
		if output is not None:
			self.ctx.copy_framebuffer(self.ctx.detect_framebuffer(output), target)
			return None
		return Image.frombytes("RGB", self.size, target.read(components=3, alignment=1)).transpose(Image.Transpose.FLIP_TOP_BOTTOM)
