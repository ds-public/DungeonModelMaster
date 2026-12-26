"""パーツの形状を、JSON の指定から計算する。"""

from . import generators, primitives

MAKE = {
	"wall": generators.wall, "doorWall": generators.wall, "doorLeaf": generators.door_leaf, "portcullis": generators.portcullis,
	"openingArch": generators.opening_arch, "slab": generators.slab, "vault": generators.vault,
	"side": generators.side, "stairsUp": generators.stairs_up, "stairsDown": generators.stairs_down,
	"decal": generators.decal, "mound": generators.mound,
}
# 絵の大きさも使うもの
SIZED = {"pillar": generators.pillar, "trunk": generators.trunk, "bank": generators.bank, "cards": generators.cards}


def build(name, part, sizes):
	"""part は既定値を補ったパーツ。sizes はテクスチャ名 → 絵の幅と高さ（m）。"""
	shape, materials = part["shape"], part["materials"]
	slot_sizes = {slot: sizes[texture] for slot, texture in materials.items()}
	kind = shape["generator"]
	if kind in SIZED:
		b = SIZED[kind](shape, slot_sizes)
	elif kind == "primitives":
		b = primitives.build(shape, slot_sizes)
		if part["kind"] == "object":
			primitives.ground_shade(b)
	else:
		b = MAKE[kind](shape)
	return b.mesh(name, materials, sizes)
