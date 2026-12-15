"""群系：权重直方图与斑块尺寸。"""

from __future__ import annotations


from pathlib import Path
from ...model import WorldStat
from .model import (
    BIOME_BLOCK_DENSITY_FILE,
    BIOME_FILE,
    BIOME_PATCH_FILE,
    ImportResult,
    _provenance,
    _read,
    _require_dimension,
    _round,
    confidence_for,
)




def _import_biomes(
    doc: dict, result: ImportResult, pack: str, dimension: str, run_dir: Path
) -> None:
    payload = _require_dimension(doc, dimension, BIOME_FILE)
    chunks = int(payload.get("chunks") or 0)
    surface = payload.get("surface") or {}
    underground = payload.get("underground") or {}
    provenance = _provenance(run_dir, BIOME_FILE)

    weights = {item["id"]: _round(item["share"] / 100.0) for item in surface.get("biomes", [])}
    if not weights:
        return

    value: dict = {"biome_weights": weights}
    underground_weights = {
        item["id"]: _round(item["share"] / 100.0) for item in underground.get("biomes", [])
    }
    if underground_weights:
        value["underground_biome_weights"] = underground_weights

    result.rows.append(
        WorldStat(
            pack_version=pack,
            scope_level="dimension",
            dimension=dimension,
            biome="",
            stat_type="spawn_distribution",
            subject="",
            condition="",
            value=value,
            sample_size=chunks,
            confidence=confidence_for(chunks),
            derived_from=("surface.biomes.share",),
            provenance=provenance,
            note="权重为地表面积占比，用作出生点分布代理；不是出生点实测分布",
        )
    )
    result.imported["spawn_distribution"] = 1




def _import_biome_patches(
    doc: dict, result: ImportResult, pack: str, dimension: str, run_dir: Path
) -> None:
    """群系斑块规模：连成多大一片、地表开不开放、邻接哪些群系。"""
    payload = _require_dimension(doc, dimension, BIOME_PATCH_FILE)
    provenance = _provenance(run_dir, BIOME_PATCH_FILE)

    for biome in payload.get("biomes") or []:
        biome_id = biome.get("id")
        patches = biome.get("patches") or {}
        if not isinstance(biome_id, str) or not patches.get("count"):
            result.gaps["unmapped_provenance"].append(f"斑块条目不可用：{biome.get('id')}")
            continue

        columns = int(biome.get("columns") or 0)
        equivalent = columns / 256 if columns else 0.0
        value: dict = {
            # 每等效区块的斑块数。用「等效区块」而不是列数，避免与其它密度量纲混淆。
            "patch_density": _round(patches["count"] / equivalent, 6) if equivalent else 0.0,
            "mean_area": _round(patches.get("meanAreaBlocks", 0)),
            "area_variance": _round(patches.get("areaVariance", 0)),
            "area_fraction": _round(biome.get("areaFraction", 0), 6),
            # 地表开放性：该群系真正可走过去的地表比例。
            "vertical_condition_prob": _round(biome.get("openSurfaceShare", 0)),
        }
        if patches.get("medianAreaBlocks") is not None:
            value["median_area"] = _round(patches["medianAreaBlocks"])
        if patches.get("maxAreaBlocks") is not None:
            value["max_area"] = _round(patches["maxAreaBlocks"])
        if patches.get("edgeTouchCount") is not None:
            # 触及扫描边界的斑块会让 mean_area 系统性偏低，标出来供下游判断。
            value["edge_touch"] = int(patches["edgeTouchCount"])
        if biome.get("neighbors"):
            value["neighbors"] = {
                key: _round(share) for key, share in (biome["neighbors"] or {}).items()
            }
        value["patches"] = int(patches["count"])

        # 采集侧没有单独给自相关档位；由斑块面积变异系数推导，档位边界见文档。
        value["autocorr_tier"] = _autocorr_tier(value["area_variance"])

        result.rows.append(
            WorldStat(
                pack_version=pack,
                scope_level="biome",
                dimension=dimension,
                biome=biome_id,
                stat_type="biome_patch",
                subject="",
                condition="",
                value=value,
                sample_size=int(equivalent) or 1,
                confidence="low" if patches["count"] < 10 else "medium",
                derived_from=("patches.count", "patches.areaVariance", "openSurfaceShare"),
                provenance=provenance,
                note=(
                    "patch_density 单位为「每等效区块的斑块数」；"
                    "area_variance 是变异系数平方；edge_touch>0 表示有斑块被扫描边界截断"
                ),
            )
        )
        result.imported["biome_patch"] = result.imported.get("biome_patch", 0) + 1




def _autocorr_tier(area_variance: float) -> str:
    """由面积变异系数平方分档。斑块大小越不均，空间自相关越弱。"""
    if area_variance < 1.0:
        return "high"
    if area_variance < 4.0:
        return "medium"
    return "low"


def _load_biome_density_payloads(run_dir: Path) -> dict[str, dict]:
    """读 `biome-block-density` 的按维度拆分产物：`{维度: 载荷}`。

    该分析器 `splitByDimension: true`：主文件只有 `resultFiles` 映射，
    真正的数据在 `biome-block-density.<维度>.json` 里（与 `ore-stats` 同形）。
    索引自身的内联 `result` 也收（向前兼容）。
    """
    index = _read(run_dir, BIOME_BLOCK_DENSITY_FILE)
    if index is None:
        return {}
    payloads: dict[str, dict] = {}

    def absorb(doc: dict) -> None:
        for dimension, payload in (doc.get("result") or {}).items():
            if isinstance(payload, dict) and payload:
                payloads[dimension] = payload

    absorb(index)
    for name in (index.get("resultFiles") or {}).values():
        if not isinstance(name, str):
            continue
        if not (run_dir / name).exists():
            continue
        child = _read(run_dir, name)
        if child is not None:
            absorb(child)
    return payloads


def _import_biome_profiles(
    payloads: dict[str, dict],
    result: ImportResult,
    pack: str,
    dimension: str,
    run_dir: Path,
) -> None:
    """群系纵段轮廓 → `biome_profile`（群系级一行）。

    `sections[].blocks` 是该群系在该 16 格区段的可挖固体数（in-situ 口径下
    就是该群系自己的体量）。`mean_y` / `median_y` 是按 `blocks` 加权的重心与
    中位高度，下游据此算「地下群系要打洞/下潜多少格」。

    没有 `sections` 的群系跳过（旧产物或空群系）；不编高度。
    """
    payload = payloads.get(dimension)
    if payload is None:
        result.gaps["unmapped_provenance"].append(
            f"{BIOME_BLOCK_DENSITY_FILE} 没有维度 {dimension!r} 的结果；现有 {sorted(payloads)}"
        )
        return
    provenance = _provenance(run_dir, BIOME_BLOCK_DENSITY_FILE)
    basis = str(payload.get("biomeBasis") or "")
    top_chunks = int(payload.get("chunks") or 0)

    for biome in payload.get("biomes") or []:
        biome_id = biome.get("id")
        if not isinstance(biome_id, str) or not biome_id:
            result.gaps["unmapped_provenance"].append(f"群系轮廓条目缺 id：{biome}")
            continue
        sections: dict[str, dict] = {}
        weighted = 0.0
        total = 0.0
        for section in biome.get("sections") or []:
            if not isinstance(section, dict):
                continue
            y_range = section.get("yRange") or []
            if len(y_range) != 2:
                continue
            blocks = section.get("blocks")
            if not isinstance(blocks, (int, float)) or blocks <= 0:
                continue
            low, high = int(y_range[0]), int(y_range[1])
            sections[str(low)] = {"y_range": [low, high], "blocks": int(blocks)}
            weighted += float(blocks) * (low + high) / 2.0
            total += float(blocks)
        if not sections or total <= 0:
            continue

        ordered = sorted(sections.values(), key=lambda item: item["y_range"][0])
        mean_y = weighted / total
        cumulative = 0.0
        median_y = (ordered[0]["y_range"][0] + ordered[0]["y_range"][1]) / 2.0
        for section in ordered:
            cumulative += float(section["blocks"])
            if cumulative >= total / 2.0:
                median_y = (section["y_range"][0] + section["y_range"][1]) / 2.0
                break

        value: dict = {
            "mean_y": _round(mean_y, 2),
            "median_y": _round(median_y, 2),
            "min_y": ordered[0]["y_range"][0],
            "max_y": ordered[-1]["y_range"][1],
            "sections": dict(sorted(sections.items(), key=lambda kv: int(kv[0]))),
        }
        if isinstance(biome.get("chunkEquivalent"), (int, float)):
            value["equivalent_chunks"] = _round(biome["chunkEquivalent"], 2)
        if isinstance(biome.get("volumeFraction"), (int, float)):
            value["volume_fraction"] = _round(biome["volumeFraction"], 6)
        if basis:
            value["biome_basis"] = basis
        chunks = int(biome.get("chunks") or 0)
        if chunks:
            value["chunks"] = chunks
        sample = chunks or top_chunks
        result.rows.append(
            WorldStat(
                pack_version=pack,
                scope_level="biome",
                dimension=dimension,
                biome=biome_id,
                stat_type="biome_profile",
                subject="",
                condition="",
                value=value,
                sample_size=sample,
                confidence=confidence_for(sample),
                derived_from=("biomes[].sections",),
                provenance=provenance,
                note=(
                    "群系纵段轮廓：sections 的 blocks 是该群系该 16 格区段的可挖固体数；"
                    "mean_y / median_y 按 blocks 加权，供地下群系计算打洞深度"
                ),
            )
        )
        result.imported["biome_profile"] = result.imported.get("biome_profile", 0) + 1


def _import_biome_block_density(
    payloads: dict[str, dict],
    result: ImportResult,
    pack: str,
    dimension: str,
    run_dir: Path,
) -> None:
    """`biome-block-density` → 群系级 `block_density`（每个「群系 × 方块」一行）。

    上游只存原始计数：`biomes[].blocks[id]` 与 `sections[].items[id]`。
    这里换算成下游统一的口径：

    - `per_chunk_density = count / chunkEquivalent`（与 `ore_density` 同分母）
    - `by_section[段] = {y_range, count, per_chunk = 段内数量 / chunkEquivalent}`

    `equivalent_chunks` 一并写入：`mining.merge_across_biomes` 要靠它把多个
    群系按等效区块加权合并成「就地挖」的总密度。

    `ore-stats` 的 `bulk` 群系行（黑曜石、紫颂类）是旧 `surface` 口径且含零值，
    在这里被整批替换成本分析器的全量三维行；维度级 `block_density`
    （`section-block-histogram`）没有群系轴、不带 `equivalent_chunks`，保留给
    「全维度平均」的消费方，读取它的一方必须显式排除 `row.biome`。
    """
    payload = payloads.get(dimension)
    if payload is None:
        # 缺维度的缺口由 `_import_biome_profiles` 记一次，避免重复刷屏。
        return
    provenance = _provenance(run_dir, BIOME_BLOCK_DENSITY_FILE)
    basis = str(payload.get("biomeBasis") or "")
    top_chunks = int(payload.get("chunks") or 0)
    imported = 0
    # `ore-stats` 的 `bulk` 也会给一小批群系级 `block_density` 行（黑曜石、紫颂类），
    # 但那是旧 `surface` 口径、且包含大量零值行。本分析器覆盖全部方块并给了三维
    # 纵段，口径更新更细，直接**整批替换**该维度的群系级行（维度级行保留）。
    before = len(result.rows)
    result.rows[:] = [
        row
        for row in result.rows
        if not (
            row.stat_type == "block_density"
            and row.scope_level == "biome"
            and row.dimension == dimension
        )
    ]
    removed = before - len(result.rows)
    if removed:
        result.imported["block_density"] = max(
            0, result.imported.get("block_density", 0) - removed
        )

    for biome in payload.get("biomes") or []:
        biome_id = biome.get("id")
        if not isinstance(biome_id, str) or not biome_id:
            continue
        equivalent = biome.get("chunkEquivalent")
        if not isinstance(equivalent, (int, float)) or equivalent <= 0:
            continue
        equivalent = float(equivalent)
        chunks = int(biome.get("chunks") or 0)
        reliable = biome.get("reliable")
        sample = chunks or top_chunks
        confidence = confidence_for(sample)
        if reliable is False:
            confidence = "low"

        # 每方块在哪些区段出现：先建索引，避免每个方块都扫全部区段。
        sections = biome.get("sections") or []
        section_index: dict[str, list[tuple[int, int, int, float]]] = {}
        for section in sections:
            if not isinstance(section, dict):
                continue
            y_range = section.get("yRange") or []
            if len(y_range) != 2:
                continue
            items = section.get("items") or {}
            if not isinstance(items, dict):
                continue
            low, high = int(y_range[0]), int(y_range[1])
            for block_id, count in items.items():
                if not isinstance(block_id, str) or not isinstance(count, (int, float)):
                    continue
                if count < 0:
                    continue
                section_index.setdefault(block_id, []).append(
                    (low, high, int(count), float(count) / equivalent)
                )

        for block_id, count in (biome.get("blocks") or {}).items():
            if not isinstance(block_id, str) or not isinstance(count, (int, float)):
                continue
            count = int(count)
            if count <= 0:
                continue
            value: dict = {
                "per_chunk_density": _round(count / equivalent, 6),
                "equivalent_chunks": _round(equivalent, 2),
                "chunks": chunks,
                "total_blocks": count,
            }
            if isinstance(reliable, bool):
                value["reliable"] = reliable
            if basis:
                value["biome_basis"] = basis
            cells = section_index.get(block_id)
            if cells:
                value["by_section"] = {
                    str(low): {
                        "y_range": [low, high],
                        "count": section_count,
                        "per_chunk": _round(per_chunk, 6),
                    }
                    for low, high, section_count, per_chunk in sorted(cells)
                }
            result.rows.append(
                WorldStat(
                    pack_version=pack,
                    scope_level="biome",
                    dimension=dimension,
                    biome=biome_id,
                    stat_type="block_density",
                    subject=block_id,
                    condition="",
                    value=value,
                    sample_size=sample,
                    confidence=confidence,
                    derived_from=("biomes[].blocks", "biomes[].sections[].items"),
                    provenance=provenance,
                    note=(
                        "群系级方块密度（biome-block-density）；分母为该群系等效区块数"
                        "（in-situ 为等效满固体区块、surface 为地表列数/256）。"
                        "仅含非零方块，未列出的方块按 0 计"
                    ),
                )
            )
            imported += 1
    result.imported["block_density"] = result.imported.get("block_density", 0) + imported
