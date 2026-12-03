"""桌面工作站的统一算法登记表。

登记表只描述算法对用户意味着什么：专业中文名称、能力说明、需要的输入角色、
网格要求、是否需要辐射定标、结果类型、是否依赖 6S，以及实际复用的已注册
工具函数名。它不导入 Qt、不执行处理，也不把窗口代码塞进 ``tools``。

窗口侧栏、处理菜单、算法向导和报告都从这里取中文说明，避免界面只罗列
``compute_ndvi`` 这类英文函数名。智能体上下文仍可额外列出工具名。
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

from rs_agent.desktop.tasks import Layer

# 输入角色类型：栅格按文件路径和波段选择，目录/文件用于产品目录与元数据。
ROLE_KIND_RASTER = "raster"
ROLE_KIND_DIRECTORY = "directory"
ROLE_KIND_FILE = "file"
ROLE_KIND_TEXT = "text"

GRID_MUST_MATCH = "must_match"
GRID_PROVIDER_HANDLES = "provider_handles"
GRID_NOT_APPLICABLE = "not_applicable"

RESULT_RASTER = "raster"
RESULT_REPORT = "report"

CATEGORY_INDEX = "index"
CATEGORY_ORTHO = "ortho"
CATEGORY_REGISTRATION = "registration"
CATEGORY_ATMOSPHERE = "atmosphere"
CATEGORY_OTHER = "other"

GRID_REQUIREMENT_LABELS = {
    GRID_MUST_MATCH: "输入必须同一网格；不一致时先预检并由用户确认重采样。",
    GRID_PROVIDER_HANDLES: "由算法自身按 RPC、DEM 或参考影像处理网格，不直接逐像元比较。",
    GRID_NOT_APPLICABLE: "本算法不要求多幅栅格共用同一网格。",
}

RESULT_TYPE_LABELS = {
    RESULT_RASTER: "栅格新图层",
    RESULT_REPORT: "文字 / 报告",
}


@dataclass(frozen=True)
class AlgorithmRole:
    """算法需要的一个输入角色。"""

    role_id: str
    label: str
    description: str
    kind: str = ROLE_KIND_RASTER
    optional: bool = False
    band_required: bool = False

    def __post_init__(self) -> None:
        if not self.role_id.strip():
            raise ValueError("算法输入角色标识不能为空")
        if self.kind not in {
            ROLE_KIND_RASTER,
            ROLE_KIND_DIRECTORY,
            ROLE_KIND_FILE,
            ROLE_KIND_TEXT,
        }:
            raise ValueError(f"不支持的输入角色类型：{self.kind}")

    @property
    def id(self) -> str:
        """角色标识的短别名，便于测试和界面读取。"""
        return self.role_id

    @property
    def key(self) -> str:
        """角色标识的另一个短别名。"""
        return self.role_id

    @property
    def name(self) -> str:
        """角色中文名称的短别名。"""
        return self.label

    @property
    def text(self) -> str:
        """角色说明的短别名。"""
        return self.description


@dataclass(frozen=True)
class AlgorithmSpec:
    """一个可在桌面工作站说明或启动的算法。"""

    algorithm_id: str
    name: str
    summary: str
    roles: tuple[AlgorithmRole, ...]
    category: str
    grid_requirement: str = GRID_NOT_APPLICABLE
    requires_calibration: bool = False
    result_type: str = RESULT_RASTER
    requires_sixs: bool = False
    tools: tuple[str, ...] = ()
    note: str = ""

    def __post_init__(self) -> None:
        if not self.algorithm_id.strip():
            raise ValueError("算法标识不能为空")
        if self.grid_requirement not in GRID_REQUIREMENT_LABELS:
            raise ValueError(f"不支持的网格要求：{self.grid_requirement}")
        if self.result_type not in RESULT_TYPE_LABELS:
            raise ValueError(f"不支持的结果类型：{self.result_type}")

    @property
    def id(self) -> str:
        """算法标识的短别名。"""
        return self.algorithm_id

    @property
    def title(self) -> str:
        """专业中文名称的短别名。"""
        return self.name

    @property
    def description(self) -> str:
        """能力说明的短别名。"""
        return self.summary

    @property
    def requires_grid_match(self) -> bool:
        """是否要求所有输入严格同网格。"""
        return self.grid_requirement == GRID_MUST_MATCH

    @property
    def grid_text(self) -> str:
        """网格要求的中文说明。"""
        return GRID_REQUIREMENT_LABELS[self.grid_requirement]

    @property
    def result_text(self) -> str:
        """结果类型的中文说明。"""
        return RESULT_TYPE_LABELS[self.result_type]

    @property
    def calibration_text(self) -> str:
        """定标要求的中文说明。"""
        return (
            "整数 DN 必须先辐射定标，或显式确认 scale/offset。"
            if self.requires_calibration
            else "不需要额外辐射定标。"
        )

    @property
    def sixs_text(self) -> str:
        """6S 依赖的中文说明。"""
        return "依赖 6S；当前平台不可用 / 需自备 6S。" if self.requires_sixs else "不依赖 6S。"

    @property
    def tool_names(self) -> str:
        """工具名的可读拼接；只用于智能体上下文或诊断。"""
        return "、".join(self.tools) if self.tools else "无"

    def role(self, role_id: str) -> AlgorithmRole:
        """按角色标识取输入定义。"""
        for item in self.roles:
            if item.role_id == role_id:
                return item
        raise KeyError(role_id)

    @property
    def required_roles(self) -> tuple[AlgorithmRole, ...]:
        """返回所有必填角色。"""
        return tuple(role for role in self.roles if not role.optional)

    @property
    def raster_roles(self) -> tuple[AlgorithmRole, ...]:
        """返回所有栅格角色。"""
        return tuple(role for role in self.roles if role.kind == ROLE_KIND_RASTER)

    def to_dict(self) -> dict[str, Any]:
        """转换成报告或测试用的普通字典。"""
        return {
            "algorithm_id": self.algorithm_id,
            "name": self.name,
            "summary": self.summary,
            "category": self.category,
            "grid_requirement": self.grid_requirement,
            "grid_text": self.grid_text,
            "requires_calibration": self.requires_calibration,
            "calibration_text": self.calibration_text,
            "result_type": self.result_type,
            "result_text": self.result_text,
            "requires_sixs": self.requires_sixs,
            "tools": list(self.tools),
            "roles": [
                {
                    "role_id": role.role_id,
                    "label": role.label,
                    "description": role.description,
                    "kind": role.kind,
                    "optional": role.optional,
                    "band_required": role.band_required,
                }
                for role in self.roles
            ],
        }


def _role(
    role_id: str,
    label: str,
    description: str,
    *,
    kind: str = ROLE_KIND_RASTER,
    optional: bool = False,
    band_required: bool = False,
) -> AlgorithmRole:
    return AlgorithmRole(
        role_id=role_id,
        label=label,
        description=description,
        kind=kind,
        optional=optional,
        band_required=band_required,
    )


_INDEX_ROLES = {
    "red": _role("red", "红光", "叶绿素吸收最强的可见光波段，用于植被指数。", band_required=True),
    "nir": _role("nir", "近红外", "叶片结构反射最强的波段，用于植被与水体的光谱差异。", band_required=True),
    "green": _role("green", "绿光", "水体与植被的共同敏感波段，用于归一化水体指数。", band_required=True),
    "blue": _role("blue", "蓝光", "短波可见光波段，用于增强型植被指数的气溶胶项。", band_required=True),
}


ALGORITHMS: dict[str, AlgorithmSpec] = {
    "ndvi": AlgorithmSpec(
        algorithm_id="ndvi",
        name="归一化植被指数（NDVI）",
        summary="用红光与近红外的反射率差异表征植被覆盖与长势，输出单波段指数栅格。",
        roles=(_INDEX_ROLES["red"], _INDEX_ROLES["nir"]),
        category=CATEGORY_INDEX,
        grid_requirement=GRID_MUST_MATCH,
        requires_calibration=True,
        result_type=RESULT_RASTER,
        tools=("compute_ndvi",),
    ),
    "ndwi": AlgorithmSpec(
        algorithm_id="ndwi",
        name="归一化水体指数（NDWI）",
        summary="用绿光与近红外的差异突出水体，输出单波段指数栅格。",
        roles=(_INDEX_ROLES["green"], _INDEX_ROLES["nir"]),
        category=CATEGORY_INDEX,
        grid_requirement=GRID_MUST_MATCH,
        requires_calibration=True,
        result_type=RESULT_RASTER,
        tools=("compute_ndwi",),
    ),
    "evi": AlgorithmSpec(
        algorithm_id="evi",
        name="增强型植被指数（EVI）",
        summary="加入蓝光气溶胶项和土壤调节项，减轻大气与背景影响，输出单波段指数栅格。",
        roles=(_INDEX_ROLES["blue"], _INDEX_ROLES["red"], _INDEX_ROLES["nir"]),
        category=CATEGORY_INDEX,
        grid_requirement=GRID_MUST_MATCH,
        requires_calibration=True,
        result_type=RESULT_RASTER,
        tools=("compute_evi",),
    ),
    "savi": AlgorithmSpec(
        algorithm_id="savi",
        name="土壤调节植被指数（SAVI）",
        summary="在 NDVI 基础上加入土壤调节系数 L，降低稀疏植被区土壤背景影响。",
        roles=(_INDEX_ROLES["red"], _INDEX_ROLES["nir"]),
        category=CATEGORY_INDEX,
        grid_requirement=GRID_MUST_MATCH,
        requires_calibration=True,
        result_type=RESULT_RASTER,
        tools=("compute_savi",),
    ),
    "ortho": AlgorithmSpec(
        algorithm_id="ortho",
        name="RPC 正射校正",
        summary="用 RPC 与 DEM 消除地形和传感器姿态引起的几何变形，输出正射栅格。",
        roles=(
            _role("input", "待校正影像", "带 RPC 的原始影像。", band_required=False),
            _role("dem", "DEM", "用于地形改正的高程栅格。"),
            _role(
                "reference",
                "参考影像（可选）",
                "只提供输出坐标系与分辨率，不参与自动匹配。",
                optional=True,
            ),
        ),
        category=CATEGORY_ORTHO,
        grid_requirement=GRID_PROVIDER_HANDLES,
        result_type=RESULT_RASTER,
        tools=("orthorectify", "orthorectify_and_register"),
    ),
    "registration": AlgorithmSpec(
        algorithm_id="registration",
        name="自动配准与地理参考精化",
        summary="在基准影像与参考影像之间匹配同名点；提供 GCP 或 DEM 时可进一步精化或正射后配准。",
        roles=(
            _role("baseline", "基准 / 待配准影像", "第一阶段正射结果或待精化的基准影像。"),
            _role("reference", "参考影像", "提供稳定纹理与目标地理参考的影像。"),
            _role("dem", "DEM（可选）", "提供时执行正射后自动配准。", optional=True),
            _role(
                "gcp_csv",
                "控制点 CSV（可选）",
                "提供时按平移、相似或仿射模型精化地理参考。",
                kind=ROLE_KIND_FILE,
                optional=True,
            ),
        ),
        category=CATEGORY_REGISTRATION,
        grid_requirement=GRID_PROVIDER_HANDLES,
        result_type=RESULT_RASTER,
        tools=("match_reference_image", "refine_with_gcps", "orthorectify_and_register"),
    ),
    "atmospheric_landsat8": AlgorithmSpec(
        algorithm_id="atmospheric_landsat8",
        name="Landsat-8 大气校正",
        summary="解析 Landsat-8 产品目录与 MTL，运行 6S 并输出各波段地表反射率。",
        roles=(
            _role(
                "product_dir",
                "Landsat-8 产品目录",
                "包含 MTL.txt 与 _B1.TIF 至 _B7.TIF 的产品文件夹。",
                kind=ROLE_KIND_DIRECTORY,
            ),
            _role(
                "executable",
                "自备 6S 程序（可选）",
                "仅在当前平台没有捆绑 6S 时需要。",
                kind=ROLE_KIND_FILE,
                optional=True,
            ),
        ),
        category=CATEGORY_ATMOSPHERE,
        grid_requirement=GRID_PROVIDER_HANDLES,
        result_type=RESULT_RASTER,
        requires_sixs=True,
        tools=("atmospheric_correction_landsat8", "run_sixs_landsat8"),
    ),
    "atmospheric_sentinel2": AlgorithmSpec(
        algorithm_id="atmospheric_sentinel2",
        name="哨兵-2 大气校正",
        summary="读取哨兵-2 瓦片与元数据 XML，运行 6S 并输出地表反射率波段。",
        roles=(
            _role(
                "tile_dir",
                "哨兵-2 瓦片目录",
                "包含 IMG_DATA 与各 JP2 波段的瓦片目录。",
                kind=ROLE_KIND_DIRECTORY,
            ),
            _role("xml", "元数据 XML", "哨兵-2 的 MTD_MSIL1C 或对应元数据文件。", kind=ROLE_KIND_FILE),
            _role(
                "executable",
                "自备 6S 程序（可选）",
                "仅在当前平台没有捆绑 6S 时需要。",
                kind=ROLE_KIND_FILE,
                optional=True,
            ),
        ),
        category=CATEGORY_ATMOSPHERE,
        grid_requirement=GRID_PROVIDER_HANDLES,
        result_type=RESULT_RASTER,
        requires_sixs=True,
        tools=("atmospheric_correction_sentinel2", "run_sixs"),
    ),
    "atmospheric_gf": AlgorithmSpec(
        algorithm_id="atmospheric_gf",
        name="高分影像大气校正",
        summary="读取高分 TIFF 与 XML 辐射参数，运行 6S 并输出地表反射率。",
        roles=(
            _role("tiff", "高分影像", "待校正的高分 GeoTIFF。"),
            _role("xml", "配套 XML", "包含成像参数的高分元数据 XML。", kind=ROLE_KIND_FILE),
            _role(
                "config",
                "辐射参数 JSON（可选）",
                "覆盖仓库默认 RadiometricCorrectionParameter.json。",
                kind=ROLE_KIND_FILE,
                optional=True,
            ),
            _role(
                "executable",
                "自备 6S 程序（可选）",
                "仅在当前平台没有捆绑 6S 时需要。",
                kind=ROLE_KIND_FILE,
                optional=True,
            ),
        ),
        category=CATEGORY_ATMOSPHERE,
        grid_requirement=GRID_PROVIDER_HANDLES,
        result_type=RESULT_RASTER,
        requires_sixs=True,
        tools=("atmospheric_correction_gf", "run_sixs"),
    ),
    "sixs": AlgorithmSpec(
        algorithm_id="sixs",
        name="6S 大气系数计算",
        summary="运行 6SV 并读取 xa、xb、xc；只返回系数，不伪造地表反射率。",
        roles=(
            _role("input_text", "6S 输入文本", "完整 6S 输入文本。", kind=ROLE_KIND_TEXT),
            _role(
                "executable",
                "自备 6S 程序（可选）",
                "仅在当前平台没有捆绑 6S 时需要。",
                kind=ROLE_KIND_FILE,
                optional=True,
            ),
        ),
        category=CATEGORY_ATMOSPHERE,
        grid_requirement=GRID_NOT_APPLICABLE,
        result_type=RESULT_REPORT,
        requires_sixs=True,
        tools=("run_sixs",),
    ),
    "radiometric_calibration": AlgorithmSpec(
        algorithm_id="radiometric_calibration",
        name="辐射定标",
        summary="把整数 DN 按 value × gain + offset 转成 float32 反射率或辐射亮度。",
        roles=(
            _role("input", "输入影像", "待定标的单波段或多波段栅格。"),
            _role("gain_offset", "增益与偏移", "以 gain,offset 形式给出定标系数。", kind=ROLE_KIND_TEXT),
        ),
        category=CATEGORY_OTHER,
        grid_requirement=GRID_NOT_APPLICABLE,
        result_type=RESULT_RASTER,
        tools=("radiometric_calibration",),
    ),
    "band_math": AlgorithmSpec(
        algorithm_id="band_math",
        name="波段运算",
        summary="按表达式对多波段栅格逐像元计算，B1 表示第 1 波段，输出新栅格。",
        roles=(
            _role("input", "输入影像", "多波段输入栅格。"),
            _role("expression", "波段表达式", "例如 (B4-B3)/(B4+B3)。", kind=ROLE_KIND_TEXT),
        ),
        category=CATEGORY_OTHER,
        grid_requirement=GRID_NOT_APPLICABLE,
        result_type=RESULT_RASTER,
        tools=("band_math",),
    ),
    "clip": AlgorithmSpec(
        algorithm_id="clip",
        name="栅格裁剪",
        summary="按像元窗口裁剪栅格，保持地理参考并输出新文件。",
        roles=(
            _role("input", "输入影像", "待裁剪的栅格。"),
            _role("window", "像元窗口", "以 x, y, width, height 形式给出窗口。", kind=ROLE_KIND_TEXT),
        ),
        category=CATEGORY_OTHER,
        grid_requirement=GRID_NOT_APPLICABLE,
        result_type=RESULT_RASTER,
        tools=("clip_raster",),
    ),
    "mosaic": AlgorithmSpec(
        algorithm_id="mosaic",
        name="栅格镶嵌",
        summary="把同一网格上的多幅栅格按顺序拼接，并可选择羽化过渡。",
        roles=(
            _role(
                "input_dir",
                "待镶嵌影像目录",
                "目录中放同一网格的 GeoTIFF。",
                kind=ROLE_KIND_DIRECTORY,
            ),
        ),
        category=CATEGORY_OTHER,
        grid_requirement=GRID_MUST_MATCH,
        result_type=RESULT_RASTER,
        tools=("mosaic_rasters", "feather_rasters"),
    ),
    "stats": AlgorithmSpec(
        algorithm_id="stats",
        name="栅格统计",
        summary="统计均值、标准差、分位数与直方图，不写新栅格。",
        roles=(_role("input", "输入影像", "需要统计的栅格。"),),
        category=CATEGORY_OTHER,
        grid_requirement=GRID_NOT_APPLICABLE,
        result_type=RESULT_REPORT,
        tools=("raster_stats", "raster_percentile", "raster_histogram"),
    ),
    "classification": AlgorithmSpec(
        algorithm_id="classification",
        name="遥感影像分类",
        summary="用最大似然、SVM、K 均值或 ISODATA 生成分类栅格，并可做后处理。",
        roles=(_role("input", "输入影像", "用于分类的多波段栅格。"),),
        category=CATEGORY_OTHER,
        grid_requirement=GRID_NOT_APPLICABLE,
        result_type=RESULT_RASTER,
        tools=("mlc_train", "mlc_predict", "kmeans_classify", "isodata_classify"),
    ),
    "color_stretch": AlgorithmSpec(
        algorithm_id="color_stretch",
        name="彩色拉伸",
        summary="按分位区间把多波段栅格拉伸成更适合显示的彩色结果。",
        roles=(_role("input", "输入影像", "用于拉伸的多波段栅格。"),),
        category=CATEGORY_OTHER,
        grid_requirement=GRID_NOT_APPLICABLE,
        result_type=RESULT_RASTER,
        tools=("color_stretch",),
    ),
}

# 供不同调用方使用的稳定别名。
REGISTRY = ALGORITHMS
ALGORITHM_REGISTRY = ALGORITHMS
Algorithm = AlgorithmSpec
AlgorithmInput = AlgorithmRole
INDEX_ALGORITHM_IDS = ("ndvi", "ndwi", "evi", "savi")
ATMOSPHERE_ALGORITHM_IDS = (
    "atmospheric_landsat8",
    "atmospheric_sentinel2",
    "atmospheric_gf",
)
CORE_CAPABILITY_IDS = (
    "ndvi",
    "ndwi",
    "evi",
    "savi",
    "ortho",
    "registration",
    "atmospheric_landsat8",
    "atmospheric_sentinel2",
    "atmospheric_gf",
)


def get_algorithm(algorithm_id: str) -> AlgorithmSpec:
    """按稳定标识取算法定义，未知标识给出明确错误。"""
    try:
        return ALGORITHMS[algorithm_id]
    except KeyError as exc:
        raise KeyError(f"未登记的算法：{algorithm_id}") from exc


def get_spec(algorithm_id: str) -> AlgorithmSpec:
    """``get_algorithm`` 的短别名。"""
    return get_algorithm(algorithm_id)


def all_algorithms() -> tuple[AlgorithmSpec, ...]:
    """按登记顺序返回所有算法。"""
    return tuple(ALGORITHMS.values())


def algorithm_ids() -> tuple[str, ...]:
    """返回所有稳定算法标识。"""
    return tuple(ALGORITHMS)


def algorithm_names() -> tuple[str, ...]:
    """返回所有专业中文名称。"""
    return tuple(spec.name for spec in ALGORITHMS.values())


# 便于调用方使用的短别名。
list_algorithms = all_algorithms


def algorithms_in_category(category: str) -> tuple[AlgorithmSpec, ...]:
    """返回某一类算法，例如指数、正射、配准或大气校正。"""
    return tuple(spec for spec in ALGORITHMS.values() if spec.category == category)


def index_algorithms() -> tuple[AlgorithmSpec, ...]:
    """返回桌面侧栏与指数入口使用的指数算法。"""
    return tuple(ALGORITHMS[item] for item in INDEX_ALGORITHM_IDS)


def _short_summary(text: str, limit: int = 46) -> str:
    cleaned = " ".join(text.split())
    return cleaned if len(cleaned) <= limit else cleaned[: limit - 1] + "…"


def capability_text(
    layers: Sequence[Layer],
    *,
    tool_names: Sequence[str] | None = None,
) -> str:
    """生成侧栏「对已挂上的文件能做什么」的中文能力说明。

    以算法登记表为主，先解释用户能完成什么，再在末尾附上智能体可调用的
    工具名。它不执行任何计算，也不读取影像像元。
    """
    if layers:
        prefix = f"当前任务已挂上 {len(layers)} 个文件。"
    else:
        prefix = "当前任务还没有挂上文件。"
    core_entries = [
        f"{spec.name}：{_short_summary(spec.summary).rstrip('。')}"
        for spec in (ALGORITHMS[item] for item in CORE_CAPABILITY_IDS)
    ]
    other_entries = [
        spec.name
        for spec in ALGORITHMS.values()
        if spec.algorithm_id not in CORE_CAPABILITY_IDS
    ]
    text = (
        prefix
        + "指数与其它处理会先做网格预检，整数影像先引导辐射定标。"
        + "可用处理："
        + "；".join(core_entries)
        + "。其它已登记能力："
        + "、".join(other_entries)
        + "。"
    )
    if tool_names:
        text += "可调用工具：" + "、".join(str(name) for name in tool_names) + "。"
    return text


def registry_summary_lines() -> tuple[str, ...]:
    """返回报告或帮助页可用的中文算法清单。"""
    return tuple(
        f"{spec.name}：{spec.summary}（{spec.grid_text} {spec.calibration_text}）"
        for spec in ALGORITHMS.values()
    )
