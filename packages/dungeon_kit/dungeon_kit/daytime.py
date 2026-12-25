"""時間帯ごとの、光、フォグ、空、色味。標準ライブラリだけで動く。

設定は {組: {項目: 値}} とする。時間帯を選ぶと、設定に時間帯の値を重ね、その上に、利用者が時間帯ごとに変えた値を重ねる。
"""

import copy

TIMES = ("morning", "day", "evening", "night")
# time に指定できるもの。custom は時刻によらない。clock は、ゲームの時刻に従う
CHOICES = ("custom", "clock", *TIMES)
# 時刻が決まっていないときに使う時間帯
DEFAULT = "day"
GROUPS = ("light", "ambient", "sun", "fog", "sky", "tone")

PRESETS = {
	"morning": {
		"light": {"power": 0},
		"ambient": {"color": "#C8DCF0", "power": 0.66},
		"sun": {"on": True, "color": "#FFE6B8", "power": 0.7, "yaw": 80, "pitch": 24},
		"fog": {"color": "#BCD3DC", "reach": 1},
		"sky": {"top": "#5E9CD0", "horizon": "#E6EEE4", "mist": 0.2, "tint": "#CCDCE6"},
		"tone": {"saturation": 0.95, "brightness": 1, "contrast": 1.06, "tint": "#F0F9FF"},
	},
	"day": {
		"light": {"power": 0},
		"ambient": {"color": "#E4F0FF", "power": 0.66},
		"sun": {"on": True, "color": "#FFF8E6", "power": 0.85, "yaw": 150, "pitch": 58},
		"fog": {"color": "#A9D3EC", "reach": 1},
		"sky": {"top": "#2F86D6", "horizon": "#BFE2F4", "mist": 0.22, "tint": "#FFFFFF"},
		"tone": {"saturation": 1.22, "brightness": 1.04, "contrast": 1.04, "tint": "#FFFFFF"},
	},
	"evening": {
		"light": {"power": 0},
		"ambient": {"color": "#D09AA6", "power": 0.5},
		"sun": {"on": True, "color": "#FF7040", "power": 1.2, "yaw": 285, "pitch": 16},
		"fog": {"color": "#D8694A", "reach": 1},
		"sky": {"top": "#5A4A86", "horizon": "#FF9258", "mist": 0.32, "tint": "#DC8068"},
		"tone": {"saturation": 1.12, "brightness": 1, "contrast": 1.06, "tint": "#FFE0D2"},
	},
	"night": {
		"light": {"power": 0.45},
		"ambient": {"color": "#7E9BE0", "power": 0.5},
		"sun": {"on": True, "color": "#90AEF0", "power": 0.45, "yaw": 200, "pitch": 50},
		"fog": {"color": "#111C40", "reach": 0.6},
		"sky": {"top": "#070C20", "horizon": "#22305C", "mist": 0.6, "tint": "#46567E"},
		"tone": {"saturation": 0.78, "brightness": 1, "contrast": 1, "tint": "#DCE6FF"},
	},
}


def chosen(time, clock=None):
	"""いま使う時間帯。時刻によらなければ None。clock は、ゲームの時刻が指す時間帯。"""
	return None if time == "custom" else (clock or DEFAULT) if time == "clock" else time


def settings(values, time=None, own=None):
	"""時間帯を重ねた設定。time は時間帯の名前で、None なら重ねない。own は {時間帯: {組: {項目: 値}}}。

	見える距離の倍率（fog.reach）は、フォグの始まりと終わりに掛けておく。
	"""
	out = {g: copy.deepcopy(values[g]) for g in GROUPS}
	if time is not None:
		if out["sky"]["kind"] == "dark":
			# 昼夜のある場所の上は、闇ではなく空とする
			out["sky"]["kind"] = "backdrop"
		for source in (PRESETS[time], (own or {}).get(time, {})):
			for group, items in source.items():
				out[group].update(copy.deepcopy(items))
	fog = out["fog"]
	fog["start"], fog["end"], fog["reach"] = fog["start"] * fog["reach"], fog["end"] * fog["reach"], 1
	return out
