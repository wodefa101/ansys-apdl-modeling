#!/usr/bin/env python3
"""gen_apdl.py —— 由一份 JSON 规格生成整套可运行的 APDL 宏。

输入：spec.json（字段见 references/spec-schema.md）
输出：outdir/ 下
    params.mac        参数（只改这里）
    01_model.mac      建模：索 + 覆冰集中质量 + 悬垂串 + 约束 + 自重 + 初张力
    02_static.mac     静力基准 + 支反力/自重对账
    03_transient.mac  瞬态 + 按区段卸载（EKILL），仅 type=transient 时生成
    04_post.mac       时程导出 CSV
    run.mac           顺序 *USE 的入口
    spec_used.json    本次实际使用的规格（留档用）

规格里的每个数字都可以写成三种形式之一：
    235.0                                  未标出处（UNMARKED，--strict 下拒绝）
    {"value":235.0,"state":"GIVEN","source":"图1 标注","locator":"图1 尺寸链②"}
    {"value":0.03,"state":"ASSUMED","source":"工程惯例 3%","confirmed":true}

state 只允许 GIVEN / DERIVED / ASSUMED / UNKNOWN。
UNKNOWN 一律拒绝生成（要求补资料）；ASSUMED 未 confirmed 时告警，--strict 下拒绝。

用法:
    python3 gen_apdl.py spec.json -o run/case1
    python3 gen_apdl.py spec.json -o run/case1 --check    # 生成后自动跑 apdl_lint
    python3 gen_apdl.py spec.json -o run/case1 --strict    # 出处不全就不生成
"""
import argparse
import json
import math
import re
import subprocess
import sys
from pathlib import Path

G = 9.80665


class Buf:
    """逐行累积 APDL 文本。"""

    def __init__(self, header=None):
        self.lines = []
        if header:
            self.lines.append(header)

    def __call__(self, line=""):
        self.lines.append(line)

    def text(self):
        return "\n".join(self.lines).rstrip() + "\n"


STATES = ("EXPLICIT", "GIVEN", "DERIVED", "INFERRED", "ASSUMED", "UNKNOWN")
STATE_ALIAS = {"GIVEN": "EXPLICIT"}
NEED_CONFIRM = ("ASSUMED", "INFERRED")


def _auto_conf(state):
    return {"EXPLICIT": "high", "DERIVED": "high", "INFERRED": "medium",
            "ASSUMED": "not_applicable", "UNKNOWN": "low"}.get(state, "not_applicable")


def flatten(obj, ledger, path=""):
    """把 {"value":..,"state":..} 展平成裸值，同时记账；裸值记为 UNMARKED。"""
    if isinstance(obj, dict):
        if "value" in obj and set(obj) & {"state", "source", "locator", "unit", "confirmed"}:
            val = obj["value"]
            state = obj.get("state")
            if state is None:
                state = "ASSUMED"
            if state not in STATES:
                raise SystemExit(f"{path}: state='{state}' 非法，只能是 {'/'.join(STATES)}")
            state = STATE_ALIAS.get(state, state)
            ledger.append({"path": path, "state": state, "value": val,
                           "unit": obj.get("unit", ""), "source": obj.get("source", ""),
                           "locator": obj.get("locator", ""),
                           "confidence": obj.get("confidence") or _auto_conf(state),
                           "rationale": obj.get("rationale", ""),
                           "impact": obj.get("impact_if_wrong", ""),
                           "confirmed": bool(obj.get("confirmed", False))})
            return flatten(val, ledger, path) if isinstance(val, (dict, list)) else val
        return {k: flatten(v, ledger, f"{path}.{k}" if path else k) for k, v in obj.items()}
    if isinstance(obj, list):
        return [flatten(v, ledger, f"{path}[{i}]") for i, v in enumerate(obj)]
    if isinstance(obj, bool):          # bool 是 int 的子类，别当数值记账
        return obj
    if isinstance(obj, (int, float)):
        ledger.append({"path": path, "state": "UNMARKED", "value": obj, "unit": "",
                       "source": "", "locator": "", "confidence": "not_applicable",
                       "rationale": "", "impact": "", "confirmed": False})
    return obj


def gate_provenance(ledger, strict):
    """出处门：UNKNOWN 拒绝；ASSUMED 未确认告警（strict 下拒绝）；UNMARKED 计数。"""
    unknown = [r for r in ledger if r["state"] == "UNKNOWN"]
    if unknown:
        lines = "\n".join(f"  - {r['path']}（{r['locator'] or '图上未给出'}）" for r in unknown)
        raise SystemExit("以下字段标记为 UNKNOWN，图上没有也推不出，必须先补资料：\n" + lines)
    assumed = [r for r in ledger if r["state"] in NEED_CONFIRM and not r["confirmed"]]
    if strict and assumed:
        lines = "\n".join(f"  - [{r['state']}] {r['path']} = {r['value']}  ← {r['source'] or '无出处'}"
                          for r in assumed)
        raise SystemExit("--strict：以下 ASSUMED/INFERRED 字段未确认"
                         "（spec 里加 \"confirmed\": true 或补资料）：\n" + lines)
    unmarked = [r for r in ledger if r["state"] == "UNMARKED"]
    if strict and unmarked:
        lines = "\n".join(f"  - {r['path']} = {r['value']}" for r in unmarked[:20])
        raise SystemExit(f"--strict：{len(unmarked)} 个字段未标出处（写成 "
                         '{"value":..., "state":"GIVEN|DERIVED|ASSUMED", "source":"..."}）：\n' + lines)
    return assumed, unmarked


def _dflt(node, ledger, key, value, note, prefix="", block=True):
    """取 node[key]；缺失就补默认值并**记一条 ASSUMED 台账**。

    v2.5.0 起默认值不再在台账之外静默补入：写台账后 `--strict` 会自动
    拒绝未确认的 ASSUMED，等价于"缺参数不许出模型"。
    """
    path = f"{prefix}.{key}" if prefix else key
    # block=True：--strict 会拒（受力/边界/初张力等关键项）
    # block=False：仅记账放行（网格步长、泊松比、导出间隔、直线段方位等非受力项）
    if key not in node or node[key] is None:
        node[key] = value
        ledger.append({"path": path, "state": "ASSUMED", "value": value, "unit": "",
                       "source": f"生成器默认值（规格里未给）：{note}", "locator": "",
                       "confidence": "low", "rationale": "缺该参数无法建模，取通用工程默认值",
                       "impact": ("该值直接参与计算，必须按实际材料/图纸/规程改写" if block
                                  else "不改变受力结果，仅影响网格/输出"),
                       "confirmed": not block})
    return node[key]


def load_spec(path, ledger=None):
    try:
        raw = json.loads(Path(path).read_text(encoding="utf-8-sig"))
    except json.JSONDecodeError as e:
        raise SystemExit(f"规格不是合法 JSON：{path} 第 {e.lineno} 行第 {e.colno} 列 —— {e.msg}\n"
                         f"常见原因：记事本另存时带了 BOM（已兼容）、少逗号、用了中文引号。")
    ledger = ledger if ledger is not None else []
    spec = flatten(raw, ledger)
    geo = spec.setdefault("geometry", {})
    if "spans" not in geo:
        geo["spans"] = [geo.get("span", 200.0)]
    geo["spans"] = [float(s) for s in geo["spans"]]
    if not geo["spans"] or min(geo["spans"]) <= 0:
        raise SystemExit(f"geometry.spans 必须全为正数，当前 {geo['spans']}")
    if float(_dflt(geo, ledger, "dx", 0.5, "单元名义长度 0.5 m", prefix="geometry", block=False)) <= 0:
        raise SystemExit(f"geometry.dx 必须为正，当前 {geo['dx']}")

    sy = _dflt(geo, ledger, "supports_y", [0.0] * (len(geo["spans"]) + 1),
               "各支点横担挂点高程；全 0 = 无高差", prefix="geometry", block=False)
    if len(sy) != len(geo["spans"]) + 1:
        raise SystemExit("geometry.supports_y 的长度必须等于 spans 数 + 1（每个支点一个）")

    bear = geo.pop("bearings", geo.pop("bearing", None))
    if bear is None:
        bear = [0.0] * len(geo["spans"])
        ledger.append({"path": "geometry.bearings", "state": "ASSUMED", "value": bear,
                       "unit": "deg", "source": "生成器默认值（规格里未给）：按直线段",
                       "locator": "", "confidence": "low",
                       "rationale": "未给方位角时按直线段建模",
                       "impact": "漏转角会让平面位置偏（要建转角必须显式给 bearings）",
                       "confirmed": True})
    if isinstance(bear, (int, float)):
        bear = [float(bear)] * len(geo["spans"])
    else:
        bear = [float(b) for b in bear]
    if len(bear) != len(geo["spans"]):
        raise SystemExit("geometry.bearings 的个数必须等于 spans 数（每档一个方位角）")
    geo["bearings"] = bear

    mat = spec.setdefault("material", {})
    for k, v, note in (("E", 7.0e10, "70 GPa（铝绞线量级）"), ("rho", 3200.0, "钢芯铝绞线等效密度"),
                       ("alpha", 1.2e-5, "1.2e-5 /K"), ("area", 6.0e-4, "600 mm²"),
                       ("nu", 0.3, "泊松比")):
        _dflt(mat, ledger, k, v, note, prefix="material",
               block=(k != "nu"))
    for k in ("E", "rho", "area"):
        if float(mat[k]) <= 0:
            raise SystemExit(f"material.{k} 必须为正，当前 {mat[k]}")

    if geo.get("sag") is None:
        ratio = _dflt(geo, ledger, "sag_ratio", 0.03, "垂度比 3%", prefix="geometry")
        sag = ([float(ratio) * s for s in geo["spans"]]
               if isinstance(ratio, (int, float)) else list(ratio))
    else:
        sag = geo["sag"]
        if isinstance(sag, (int, float)):
            sag = [float(sag)] * len(geo["spans"])
    if len(sag) != len(geo["spans"]):
        raise SystemExit("geometry.sag 的个数必须等于 spans 数")
    if min(sag) <= 0:
        raise SystemExit(f"geometry.sag 必须为正，当前 {sag}")
    geo["sag"] = [float(s) for s in sag]

    it = spec.setdefault("initial_tension", {})
    meth = _dflt(it, ledger, "method", "temperature", "温度法施加初张力", prefix="initial_tension")
    if meth not in ("temperature", "strain"):
        raise SystemExit(f"initial_tension.method='{meth}' 不支持，只能是 temperature/strain")
    # 默认 dT=0 与 model_check 一致（v2.4.0 前此处 25 K、model_check 0，两处口径不一致）
    _dflt(it, ledger, "dT", 0.0, "初始温差；0 = 不预张", prefix="initial_tension")

    ice = spec.setdefault("ice", {"enabled": False, "kg_per_m": 0.0})
    if ice.get("enabled") and float(ice.get("kg_per_m") or 0.0) <= 0:
        raise SystemExit("ice.enabled=true 但 ice.kg_per_m 缺失或非正")
    spec.setdefault("insulators", [])
    an = spec.setdefault("analysis", {})
    typ = _dflt(an, ledger, "type", "static", "静力", prefix="analysis")
    if typ not in ("static", "transient"):
        raise SystemExit(f"analysis.type='{typ}' 不支持，只能是 static/transient")
    dmp = spec.setdefault("damping", {})
    # 静力不需要阻尼，不阻断；瞬态时 α 直接决定 ζ，必须显式给
    _dflt(dmp, ledger, "alpha", 0.05, "Rayleigh α；ζ 需按试验/规范另定",
          prefix="damping", block=(typ == "transient"))
    _dflt(spec.setdefault("output", {}), ledger, "support", 1, "导出步数间隔",
          prefix="output", block=False)
    name = _dflt(spec, ledger, "name", "apdl_case", "jobname/文件名", block=False)
    check_name(name)
    return spec


SAFE_NAME = re.compile(r"^[A-Za-z0-9_]{1,40}$")


def check_name(name):
    """模型名会直接拼进 /FILNAME 与文件名，必须白名单，禁止换行/逗号/斜杠注入。"""
    if not isinstance(name, str) or not SAFE_NAME.match(name):
        raise SystemExit(
            f"name='{name}' 不合法：只允许字母、数字、下划线，长度 1~40。"
            "该值会写进 /FILNAME 与输出文件名，含换行、逗号、空格、斜杠会改变 APDL 行为。")


TARGETS = ("ice", "cable")
UNLOAD_KEYS = {"target", "s_from", "s_to", "stages", "note"}
UNLOAD_ALIAS = {"x_from": "s_from", "x_to": "s_to"}   # 旧名，仍接受但告警


def assert_target(tgt):
    """卸载目标必须白名单。v2.5.0 前 target 拼错会静默落到 E_CABLE（杀导线）。"""
    if tgt not in TARGETS:
        raise SystemExit(
            f"analysis.unload.target='{tgt}' 不合法，只能是 {'/'.join(TARGETS)}。"
            "（拼错时旧版本会静默变成卸载导线，模型还在跑但物理意义已错）")


def check_unload(un, Ltot):
    """卸载段落整体校验：未知字段、目标、区间、方向。"""
    if not un:
        return
    old = set(un) & set(UNLOAD_ALIAS)
    if old:
        print(f"WARN: analysis.unload 用了旧字段名 {sorted(old)}，请改成 "
              f"{sorted(UNLOAD_ALIAS[k] for k in old)}（三维折线上按 x 取区间会串档）",
              file=sys.stderr)
    bad = set(un) - UNLOAD_KEYS - set(UNLOAD_ALIAS)
    if bad:
        raise SystemExit(
            f"analysis.unload 里有未知字段 {sorted(bad)}；只允许 {sorted(UNLOAD_KEYS)}。"
            "（v2.5.0 起未识别字段直接报错：以前写 x_from/x_to 会被忽略并退化成"
            "整跨卸载，看不出错）")
    if "target" in un:
        assert_target(un["target"])
    s0 = float(un.get("s_from", 0.0))
    s1 = float(un.get("s_to", Ltot))
    if not (0.0 <= s0 < s1 <= Ltot + 1e-6):
        raise SystemExit(f"卸载区间必须满足 0 ≤ s_from < s_to ≤ 总长 {Ltot:g} m，"
                         f"当前 [{s0:g}, {s1:g}]")


ASCII_OUT = False


def check_ascii_dir(outdir: Path, allow: bool = False):
    """生成目录必须是纯 ASCII：ANSYS 在中文路径下会静默失败（不报错、不写结果）。
    以前只在 run_ansys 求解前才拒，一路做到"准备算"才返工；这里提前到生成阶段。"""
    bad = [str(outdir)] if any(ord(c) > 127 for c in str(outdir)) else []
    if bad and not allow:
        raise SystemExit(
            "输出目录含非 ASCII 字符，ANSYS 会静默失败：\n  " + "\n  ".join(bad) +
            "\n请改用纯 ASCII 目录（如 D:/ANSYS_Work/run/case1）；"
            "确认只是留档、不打算在本机求解时加 --allow-non-ascii。")


def asciify(text: str):
    """把宏里的中文注释去掉，只留纯 ASCII（旧版 ANSYS 对编码敏感时用）。

    只动注释：整行注释直接丢；行尾 `! ...` 注释截断。数据行一个字不动。
    """
    out, dropped = [], 0
    for ln in text.splitlines():
        if any(ord(c) > 127 for c in ln):
            if ln.lstrip().startswith("!"):
                dropped += 1
                continue
            if "!" in ln:
                head = ln.split("!", 1)[0].rstrip()
                if head:
                    out.append(head)
                dropped += 1
                continue
            # 数据行里带中文：转成 %xx 也没用，直接报出来让人处理
            raise SystemExit(f"--ascii 无法自动处理含中文的数据行：{ln}")
        out.append(ln)
    return "\n".join(out).rstrip() + "\n", dropped


def cmt(text):
    """注释安全化：去掉换行与行首的 ! ，防止备注里夹带 APDL 命令。"""
    return " ".join(str(text).replace("\r", " ").split())[:120]


def node_control_mass(nodes, elems, mu):
    """把线质量 μ 按"节点控制体"分到节点：L_i = Σ(相邻单元实长/2)，ΣL_i = L_cable。

    端点自然只取一份半长，中间公共支点自然得到左右各半份之和。
    gen_apdl / spec2model / model_check 共用这一个口径，避免三处各写一套。
    """
    nmap = {n["id"]: n for n in nodes}
    ctrl = {n["id"]: 0.0 for n in nodes if n["role"] == "wire"}
    for e in elems:
        if e["role"] != "cable":
            continue
        a, b = nmap[e["n1"]], nmap[e["n2"]]
        L = math.dist((a["x"], a["y"], a["z"]), (b["x"], b["y"], b["z"]))
        ctrl[a["id"]] += 0.5 * L
        ctrl[b["id"]] += 0.5 * L
    return {k: mu * v for k, v in ctrl.items()}


def build_geometry(spec):
    """节点/单元表。有悬垂串的支点，先算有效挂点（挂点−串长）再拉抛物线，
    否则把端点直接往下拉会在串端留下折角和一段被拉长的末段（自重与弧长都会偏大）。"""
    geo = spec["geometry"]
    dx = float(geo["dx"])
    spans = geo["spans"]
    ys = [float(v) for v in geo["supports_y"]]
    sags = geo["sag"]
    bears = [float(b) for b in geo.get("bearings", [0.0] * len(spans))]

    # 支点弧长坐标，用于 insulators[].x / .s 定位
    s_sup, acc = [0.0], 0.0
    for L in spans:
        acc += L
        s_sup.append(acc)

    ins_len, ins_of = {}, {}
    for it in spec.get("insulators", []) or []:
        lo = float(it.get("length", 3.0))
        if "support" in it:
            k = int(it["support"])
            if not 0 <= k < len(spans) + 1:
                raise SystemExit(f"insulators.support={k} 越界（0~{len(spans)}）")
        else:
            st = float(it.get("s", it.get("x", 0.0)))
            k = min(range(len(s_sup)), key=lambda i: abs(s_sup[i] - st))
            if abs(s_sup[k] - st) > max(dx * 2, 0.5):
                raise SystemExit(f"insulators 的 s={st} 不在任何支点附近（最近支点 s={s_sup[k]:.3f}）")
        if k in ins_len:
            raise SystemExit(f"同一支点（第 {k + 1} 个）重复定义悬垂串")
        ins_len[k] = lo
        ins_of[k] = it

    y_eff = [ys[k] - ins_len.get(k, 0.0) for k in range(len(ys))]

    nodes, elems = [], []
    nid = eid = 0
    x_cursor = z_cursor = s_cursor = 0.0
    sup_ids = []

    for si, L in enumerate(spans):
        nseg = max(2, int(round(L / dx)))
        f, y0, y1 = float(sags[si]), y_eff[si], y_eff[si + 1]
        b = math.radians(bears[si])
        ux, uz = math.cos(b), math.sin(b)   # 水平走向单位向量；竖向（Y）不受方位影响
        first_new = len(nodes)
        for j in range(0 if si == 0 else 1, nseg + 1):
            t = j / nseg
            nid += 1
            nodes.append({"id": nid,
                          "x": x_cursor + L * t * ux,
                          "y": y0 + (y1 - y0) * t - 4.0 * f * t * (1.0 - t),
                          "z": z_cursor + L * t * uz,
                          "s": s_cursor + L * t,      # 沿线弧长坐标（平面累计档距）
                          "role": "wire"})
        # 本跨导线节点（含两端支点）。第二跨起，j=0 的支点节点是由上一跨
        # 末尾创建的，这里必须把它接回来，否则支点→本跨首节点之间的单元
        # 会漏建，连续索被拆成两个连通分量（v2.5.0 修复）。
        own = (nodes[first_new:] if si == 0
               else [nodes[first_new - 1]] + nodes[first_new:])
        for a, b_ in zip(own, own[1:]):
            eid += 1
            elems.append({"id": eid, "n1": a["id"], "n2": b_["id"], "etype": 1, "role": "cable"})
        if si == 0:
            sup_ids.append(own[0]["id"])
        sup_ids.append(own[-1]["id"])
        x_cursor += L * ux
        z_cursor += L * uz
        s_cursor += L

    top_ids = [None] * len(sup_ids)
    nmap = {n["id"]: n for n in nodes}
    for k in sorted(ins_len):
        wnode = nmap[sup_ids[k]]
        nid += 1
        nodes.append({"id": nid, "x": wnode["x"], "y": ys[k], "z": wnode["z"],
                      "s": wnode["s"], "role": "top"})
        top_ids[k] = nid
        eid += 1
        elems.append({"id": eid, "n1": nid, "n2": wnode["id"], "etype": 3, "role": "string"})

    return nodes, elems, sup_ids, top_ids


def cable_length(nodes, elems):
    nmap = {n["id"]: n for n in nodes}
    return sum(math.hypot(math.hypot(nmap[e["n2"]]["x"] - nmap[e["n1"]]["x"],
                                     nmap[e["n2"]]["z"] - nmap[e["n1"]]["z"]),
                          nmap[e["n2"]]["y"] - nmap[e["n1"]]["y"])
               for e in elems if e["role"] == "cable")


def num(v):
    return f"{v:.10g}"


def gen(spec, outdir: Path, ledger=None):
    geo, mat = spec["geometry"], spec["material"]
    nodes, elems, sup_ids, top_ids = build_geometry(spec)
    cable = [e for e in elems if e["role"] == "cable"]
    string = [e for e in elems if e["role"] == "string"]
    wire_nodes = [n for n in nodes if n["role"] == "wire"]
    Ltot = sum(geo["spans"])
    dx = float(geo["dx"])
    bears = [float(b) for b in geo.get("bearings", [0.0] * len(geo["spans"]))]
    is3d = any(abs(b) > 1e-9 for b in bears)
    mid_id = min(wire_nodes, key=lambda n: abs(n["s"] - Ltot / 2.0))["id"]

    ice = spec["ice"]
    ice_on = bool(ice.get("enabled")) and float(ice.get("kg_per_m", 0.0)) > 0
    m_ice = float(ice.get("kg_per_m", 0.0))
    Lcable = cable_length(nodes, elems)
    w_cable = mat["rho"] * mat["area"] * Lcable * G
    # 覆冰按实际导线长度（沿弧长）分布，不是按水平档距之和
    w_ice = m_ice * Lcable * G if ice_on else 0.0

    # ---- 覆冰集中质量：按节点控制体（相邻单元实长的一半之和）分配 ----
    # v2.5.0 前：m_ice*dx*（支点 0.5 / 其余 1.0）——用名义 dx、中间公共支点也只给半份，
    # 与理论总量对不上。现改为 L_i = Σ(相邻单元实长/2)，Σ L_i = L_cable（严格守恒），
    # 中间支点自然得到左右两侧各半份之和。
    ice_mass = {}
    if ice_on:
        ice_mass = node_control_mass(nodes, elems, m_ice)
        _sum = sum(ice_mass.values())
        if abs(_sum - m_ice * Lcable) > 1e-6 * max(m_ice * Lcable, 1.0):
            raise SystemExit(f"覆冰质量不守恒：Σ={_sum:.6f} kg，应为 {m_ice * Lcable:.6f} kg")

    # ---- 悬垂串质量：按材料密度经 ACEL 产生自重，必须计入 W_TOTAL ----
    nmap0 = {n["id"]: n for n in nodes}
    ins_area = float(spec["insulators"][0].get("area", 1.0e-3)) if string else 0.0
    ins_mass = spec["insulators"][0].get("mass_kg") if string else None
    L_str = sum(math.dist((nmap0[e["n1"]]["x"], nmap0[e["n1"]]["y"], nmap0[e["n1"]]["z"]),
                          (nmap0[e["n2"]]["x"], nmap0[e["n2"]]["y"], nmap0[e["n2"]]["z"]))
                for e in string)
    if string:
        if ins_mass is not None and float(ins_mass) > 0 and L_str > 0:
            dens_str = float(ins_mass) / (ins_area * L_str)   # 由整串质量反算等效密度
        else:
            dens_str = 7850.0
            (ledger if ledger is not None else []).append({"path": "insulators[0].mass_kg", "state": "ASSUMED",
                           "value": dens_str * ins_area * L_str, "unit": "kg",
                           "source": "未给整串质量，按钢密度 7850 kg/m³ 与给定截面积算等效密度",
                           "locator": "", "confidence": "low",
                           "rationale": "串自重经 MP,DENS + ACEL 进入模型并计入 W_TOTAL",
                           "impact": "串重占 W_TOTAL 的几 %，影响支反力对账与卸载后质量差",
                           "confirmed": False})
        w_string = dens_str * ins_area * L_str * G
    else:
        w_string = 0.0
        dens_str = 7850.0

    files = {}

    # ---------------- params.mac ----------------
    p = Buf("! params.mac —— 唯一需要改动的地方；01/02/03/04 由 gen_apdl.py 生成")
    p(f"GEO_SPAN_TOT = {num(Ltot)}")
    p(f"GEO_SPAN_NUM = {len(geo['spans'])}")
    p(f"GEO_DX       = {num(dx)}")
    p(f"GEO_NSEG     = {len(cable)}")
    p(f"GEO_NNOD     = {len(wire_nodes)}")
    p(f"NID_MID      = {mid_id}")
    p(f"MAT_EX       = {num(mat['E'])}")
    p(f"MAT_NU       = {num(mat['nu'])}")
    p(f"MAT_DENS     = {num(mat['rho'])}")
    p(f"MAT_ALPX     = {num(mat['alpha'])}")
    p(f"GEO_AREA     = {num(mat['area'])}")
    p(f"TMP_TREF     = {num(float(spec['initial_tension'].get('tref', 0.0)))}")
    p(f"TMP_DT       = {num(float(spec['initial_tension'].get('dT', 0.0)))}")
    p(f"MS_ICE_KGM   = {num(m_ice if ice_on else 0.0)}")
    p(f"W_CABLE      = {num(w_cable)}")
    p(f"W_ICE        = {num(w_ice)}")
    p(f"W_STRING     = {num(w_string)}")
    p(f"W_TOTAL      = {num(w_cable + w_ice + w_string)}")
    ana = spec["analysis"]
    p(f"SOL_ALPHA    = {num(float(spec['damping'].get('alpha', 0.05)))}")
    p(f"SOL_DT       = {num(float(ana.get('dt', 1.0e-3)))}")
    p(f"SOL_TT       = {num(float(ana.get('t_end', 2.0)))}")
    p("SOL_NST      = NINT(SOL_TT/SOL_DT)")
    p(f"OUT_NODE     = {mid_id}")
    p(f"OUT_SUP_NODE = {sup_ids[0]}")
    p(f"OUT_SUP_LAST = {sup_ids[-1]}")
    if is3d:
        b0 = math.radians(bears[0])
        p(f"OUT_SUP_COS  = {num(math.cos(b0))}   ! 首档方位角 {bears[0]:g}°：端部反力投影到档向")
        p(f"OUT_SUP_SIN  = {num(math.sin(b0))}")
    if string:
        st = string[0]
        p(f"OUT_ST_TOP   = {st['n1']}          ! 首个悬垂串：串顶固定节点")
        p(f"OUT_ST_END   = {st['n2']}          ! 同一串的线夹节点")
        p(f"OUT_ST_LEN   = {num(float(spec['insulators'][0].get('length', 3.0)) if not isinstance(spec['insulators'][0].get('length', 3.0), dict) else float(spec['insulators'][0]['length']['value']))}   ! 串长 m")
    files["params.mac"] = p.text()

    # ---------------- 01_model.mac ----------------
    m = Buf("! 01_model.mac  建模 + 约束 + 自重 + 初张力（SI: m-kg-s-N-Pa）")
    m("FINISH")
    m("/CLEAR,NOSTART")
    m(f"/FILNAME,{spec['name']},1")
    m("/PREP7")
    m(f"/TITLE,{spec['name']} - generated by gen_apdl - SI")
    m("*USE,params,mac")
    m()
    m("! ---- 单元、截面、材料 ----")
    m("! LINK180 的截面积必须走 SECTYPE/SECDATA 定义（v14.5 起；R,AREA 已不再作为文档接口）")
    m("ET,1,LINK180")
    m("SECTYPE,1,LINK")
    m(f"SECDATA,{num(mat['area'])}")
    if bool(mat.get('link_tension_only', False)):
        m("SECCONTROL,,1          ! TENSKEY=1：只受拉（导线下垂碰地/松驰时必须开）")
    m("MP,EX,1,MAT_EX")
    m("MP,PRXY,1,MAT_NU")
    m("MP,DENS,1,MAT_DENS")
    m("MP,ALPX,1,MAT_ALPX")
    if string:
        m("ET,3,LINK180            ! 悬垂串：pin-pin 只承轴力")
        m("SECTYPE,2,LINK")
        m(f"SECDATA,{num(float(spec['insulators'][0].get('area', 1.0e-3)))}")
        m("MP,EX,2,2.0E11          ! 悬垂串按等效钢杆（pin-pin 只承轴力）")
        m("MP,PRXY,2,0.3")
        m(f"MP,DENS,2,{num(dens_str)}   ! 由整串质量反算的等效密度，使串自重可核算")
        m("MP,ALPX,2,1.2E-5        ! 缺这一行时材料 2 的 ALPX 为 0，串不随温度收缩")
    if ice_mass:
        m("ET,2,MASS21             ! 覆冰集中质量：3-D、无转动惯量")
        m("KEYOPT,2,3,2            ! KEYOPT(3)=2：自由度仅 UX/UY/UZ，实常数只有 MASS")
        m("!   不写这一行时 KEYOPT(3) 默认 0（含 ROTX/ROTY/ROTZ 与 IXX/IYY/IZZ），"
          "R,1,m 只等于 MASSX，另两向与转动惯量为 0")
    m()
    m("! ---- 节点 ----")
    for n in nodes:
        zt = "0.0" if abs(n["z"]) < 1e-12 else num(n["z"])
        m(f"N,{n['id']},{num(n['x'])},{num(n['y'])},{zt}")
    m()
    m("! ---- 导线单元 ----")
    for e in cable:
        m(f"E,{e['n1']},{e['n2']}")
    if string:
        m()
        m("! ---- 悬垂串单元 ----")
        m("TYPE,3")
        m("SECNUM,2")
        m("MAT,2                  ! 缺这一行时串沿用 MAT=1（导线材料），E/ρ/α 全错")
        for e in string:
            m(f"E,{e['n1']},{e['n2']}")
        m("MAT,1")
        m("TYPE,1")
        m("SECNUM,1")
    if ice_mass:
        sets, order = {}, []
        for nid_, mass in ice_mass.items():
            key = round(mass, 9)
            if key not in sets:
                sets[key] = 1 + len(sets)
                order.append((key, sets[key]))
        m()
        m("! ---- 覆冰质量实常数与质量单元（MASS21 用实常数，KEYOPT(3)=2 时只有一个 MASS）----")
        for key, sid in order:
            m(f"R,{sid},{num(key)}")
        m("TYPE,2")
        for nid_, mass in ice_mass.items():
            m(f"REAL,{sets[round(mass, 9)]}")
            m(f"E,{nid_}")
        m("TYPE,1")
    m()
    m("! ---- 约束 ----")
    for k, sid in enumerate(sup_ids):
        if top_ids[k] is not None:
            m(f"! 支点 {k + 1}：串顶固定，串端随导线自由")
            for dof in ("UX", "UY", "UZ"):
                m(f"D,{top_ids[k]},{dof},0")
        elif k in (0, len(sup_ids) - 1):
            m(f"! 支点 {k + 1}：耐张端，三向固定")
            for dof in ("UX", "UY", "UZ"):
                m(f"D,{sid},{dof},0")
        else:
            m(f"! 支点 {k + 1}：竖向/侧向约束（要模拟串摆动请加 insulators）")
            m(f"D,{sid},UY,0")
            m(f"D,{sid},UZ,0")
    m()
    m("! ---- 初张力（降温法）与自重 ----")
    m("TREF,TMP_TREF")
    m("BF,ALL,TEMP,TMP_TREF-TMP_DT")
    m("ACEL,0,9.80665,0")
    m()
    m("! ---- 命名集合（卸载、后处理用）----")
    m("ESEL,S,TYPE,,1")
    m("CM,E_CABLE,ELEM")
    if ice_mass:
        m("ESEL,S,TYPE,,2")
        m("CM,E_ICE,ELEM")
    m("ALLSEL")
    m()
    m("! ---- 核对量（进 .out，事后可查）----")
    for par in ("GEO_NSEG", "GEO_NNOD", "NID_MID", "W_CABLE", "W_ICE", "W_STRING", "W_TOTAL"):
        m(f"*STATUS,{par}")
    m("ELIST,1,10,1            ! 只打前 10 个单元，避免 .out 爆掉")
    m("FINISH")
    m(f"SAVE,{spec['name']},db")
    files["01_model.mac"] = m.text()

    # ---------------- 02_static.mac ----------------
    s = Buf("! 02_static.mac  静力基准 + 支反力/自重对账")
    s("FINISH")
    s("/CLEAR,NOSTART")
    s(f"RESUME,{spec['name']},db        ! RESUME 会带回 .db 里的标量参数")
    s()
    s("/SOLU")
    s("ANTYPE,0")
    s("NLGEOM,ON")
    s("SSTIF,ON")
    s("PSTRES,ON")
    s("NSUBST,20,200,10")
    s("NEQIT,25")
    s("CNVTOL,F,,0.005,2")
    s("LNSRCH,ON")
    s("PRED,ON,,ON")
    s("AUTOTS,ON")
    s("SOLVE")
    s("FINISH")
    s()
    s("/POST1")
    s("SET,LAST")
    s("*GET,RF_X1,NODE,OUT_SUP_NODE,F,X")
    s("*GET,UY_MID,NODE,OUT_NODE,U,Y")
    s("! 全部约束点竖向反力逐个累加（含串顶节点）")
    s("RF_SUMY = 0.0")
    for sid in sorted({*sup_ids, *[t for t in top_ids if t]}):
        s(f"*GET,RFV,NODE,{sid},F,Y")
        s("RF_SUMY = RF_SUMY + RFV")
    s("ERR_W = ABS(RF_SUMY-W_TOTAL)/W_TOTAL")
    for par in ("RF_X1", "RF_SUMY", "W_TOTAL", "ERR_W", "UY_MID"):
        s(f"*STATUS,{par}")
    s("! 若出现位移超限/近零主元却收敛，按 references/solution-control.md 第 3 节三步核查")
    s("FINISH")
    s(f"SAVE,{spec['name']}_static,db")
    files["02_static.mac"] = s.text()

    # ---------------- 03_transient.mac ----------------
    if ana.get("type", "static") == "transient":
        un = ana.get("unload") or {}
        check_unload(un, Ltot)
        dt = float(ana.get("dt", 1.0e-3))
        if dt <= 0:
            raise SystemExit(f"analysis.dt 必须为正，当前 {dt}")
        t_end = float(ana.get("t_end", 2.0))
        if t_end <= dt:
            raise SystemExit(f"analysis.t_end={t_end} 必须大于 dt={dt}")
        s_of = {n["id"]: n["s"] for n in nodes}
        base = len(elems) + 1   # 覆冰 MASS21 元素紧跟导线/串单元创建，按 ice_mass 顺序连续编号

        def pick(tgt, s_from, s_to):
            """把弧长带 [s_from, s_to] 落成连续单元编号区间；编号沿线路单调，故天然连续。"""
            assert_target(tgt)
            if s_from >= s_to:
                raise SystemExit(f"卸载带 s_from={s_from:g} 必须小于 s_to={s_to:g}")
            if tgt == "ice":
                if not ice_mass:
                    raise SystemExit("analysis.unload.target=ice 但 ice.enabled=false")
                pairs = [(base + i, s_of[nid_]) for i, nid_ in enumerate(ice_mass)]
                label, cm = "MASS21 覆冰质量", "E_ICE"
            else:
                pairs = [(e["id"], 0.5 * (s_of[e["n1"]] + s_of[e["n2"]])) for e in cable]
                label, cm = "LINK180 导线", "E_CABLE"
            sel = sorted(i for i, sv in pairs if s_from - 1e-9 <= sv <= s_to + 1e-9)
            if not sel:
                raise SystemExit(f"卸载带 s∈[{s_from:g}, {s_to:g}] 内没有{label}单元，检查 analysis.unload 范围")
            e0, e1 = sel[0], sel[-1]
            if sel != list(range(e0, e1 + 1)):
                raise SystemExit(f"卸载带 s∈[{s_from:g}, {s_to:g}] 在单元编号上不连续"
                                 "（s 区间跨了空档，或冰质量单元顺序与节点顺序不一致）")
            return dict(tgt=tgt, cm=cm, label=label, e0=e0, e1=e1, n=len(sel),
                        s0=s_from, s1=s_to)

        def emit_one(buf, sg, tag=""):
            buf(f"! 卸载带：沿线路弧长 s ∈ [{num(sg['s0'])}, {num(sg['s1'])}] m")
            buf(f"!        → {sg['label']}单元 {sg['e0']}~{sg['e1']}，共 {sg['n']} 个"
                "（编号沿线路单调，故为连续区间）")
            buf(f"UNL{tag}_S1 = {num(sg['s0'])}")
            buf(f"UNL{tag}_S2 = {num(sg['s1'])}")
            buf(f"UNL{tag}_E1 = {sg['e0']}")
            buf(f"UNL{tag}_E2 = {sg['e1']}")
            buf(f"UNL{tag}_N  = {sg['n']}          ! 应等于下列 ESEL 后的 COUNT，不等就是编号映射错位")
            buf(f"CMSEL,S,{sg['cm']}")
            buf(f"ESEL,R,ELEM,,UNL{tag}_E1,UNL{tag}_E2")
            buf(f"*GET,N_UNL{tag},ELEM,0,COUNT")
            buf(f"*STATUS,N_UNL{tag}          ! 应等于 UNL{tag}_N；不等说明单元编号映射错位，先停")
            buf("EKILL,ALL")
            buf("ALLSEL                  ! 必须：否则下一轮只解子集")
            buf("! 手册：被杀单元不进总质量矩阵；节点力模拟的重量不随 EKILL 消失，须手动 FDELE")

        raw_stages = un.get("stages")
        if raw_stages:
            # 多段卸载：每段在指定时刻 t 释放一片区段（继发/连锁脱冰）。t 必须是 dt 的整数倍，
            # 否则阶段边界落不到输出时间轴上，事后按时间挑帧会错位。
            stages, prev = [], 0.0
            for j, st in enumerate(raw_stages):
                tv = float(st.get("t", 0.0))
                if tv < -1e-12:
                    raise SystemExit(f"analysis.unload.stages[{j}].t={tv} 为负")
                if tv <= prev - 1e-12:
                    raise SystemExit(f"analysis.unload.stages[{j}].t={tv} 必须严格递增（上一段 {prev}）")
                if abs(tv / dt - round(tv / dt)) > 1e-6:
                    raise SystemExit(f"analysis.unload.stages[{j}].t={tv} 不是 dt={dt} 的整数倍，"
                                     "阶段边界会落在两个子步之间")
                if tv >= t_end:
                    raise SystemExit(f"analysis.unload.stages[{j}].t={tv} ≥ t_end={t_end}，来不及算")
                sg = pick(st.get("target", un.get("target", "ice")),
                          float(st.get("s_from", un.get("s_from", 0.0))),
                          float(st.get("s_to", un.get("s_to", Ltot))))
                sg["t"] = tv
                sg["note"] = st.get("note", "")
                stages.append(sg)
                prev = tv
            if stages[-1]["t"] >= t_end - 1e-12:
                raise SystemExit("最后一段卸载时刻必须早于 t_end")

            t = Buf("! 03_transient.mac  瞬态 + 多段按时刻卸载")
            t("FINISH")
            t("/CLEAR,NOSTART")
            t(f"RESUME,{spec['name']}_static,db")
            t()
            t("/SOLU")
            t("ANTYPE,4")
            t("TRNOPT,FULL            ! 完全法：生死单元不能用模态叠加")
            t("ALPHAD,SOL_ALPHA")
            t()
            t("! ---- 第 0 步：只传递静力初始条件，不开时间积分 ----")
            t("TIME,1.0E-6")
            t("TIMINT,OFF")
            t("DELTIM,1.0E-6,1.0E-6,1.0E-6")
            t("KBC,1")
            t("SOLVE")
            t()
            t("TIMINT,ON")
            t("DELTIM,SOL_DT,SOL_DT,SOL_DT")
            t("AUTOTS,OFF              ! 关自动步长：输出时间轴等距")
            t("OUTRES,ALL,ALL          ! 默认只存最后子步，必须显式给")
            for j, sg in enumerate(stages):
                t()
                t(f"! ==== 阶段 {j+1}/{len(stages)}：t={num(sg['t'])} s 卸载 ====")
                if sg["note"]:
                    t(f"! {sg['note']}")
                emit_one(t, sg, str(j + 1))
                t_next = stages[j + 1]["t"] if j + 1 < len(stages) else t_end
                nstep = int(round((t_next - sg["t"]) / dt))
                if nstep <= 0:
                    raise SystemExit(f"阶段 {j+1} 的时长 ({t_next}-{sg['t']}) 不足一个 dt")
                t(f"*DO,IS{j+1},1,{nstep}")
                t(f"  TIME,{num(sg['t'])}+IS{j+1}*SOL_DT")
                t("  SOLVE")
                t("*ENDDO")
            t("FINISH")
            t(f"SAVE,{spec['name']}_trans,db")
            files["03_transient.mac"] = t.text()
        else:
            tgt = un.get("target", "ice")
            s_from = float(un.get("s_from", un.get("x_from", 0.0)))
            s_to = float(un.get("s_to", un.get("x_to", Ltot)))
            sg = pick(tgt, s_from, s_to)
            e0, e1 = sg["e0"], sg["e1"]
            label = sg["label"]
            sel = list(range(e0, e1 + 1))

            t = Buf("! 03_transient.mac  瞬态 + 按弧长区间卸载")
            t("FINISH")
            t("/CLEAR,NOSTART")
            t(f"RESUME,{spec['name']}_static,db")
            t()
            t("/SOLU")
            t("ANTYPE,4")
            t("TRNOPT,FULL            ! 完全法：生死单元不能用模态叠加")
            t("ALPHAD,SOL_ALPHA")
            t()
            t("! ---- 第 0 步：只传递静力初始条件，不开时间积分 ----")
            t("TIME,1.0E-6")
            t("TIMINT,OFF")
            t("DELTIM,1.0E-6,1.0E-6,1.0E-6")
            t("KBC,1")
            t("SOLVE")
            t()
            t("! ---- t=0+ 卸载 ----")
            emit_one(t, sg, "")
            t()
            t("TIMINT,ON")
            t("DELTIM,SOL_DT,SOL_DT,SOL_DT")
            t("AUTOTS,OFF              ! 关自动步长：输出时间轴等距")
            t("OUTRES,ALL,ALL          ! 默认只存最后子步，必须显式给")
            t("*DO,IS,1,SOL_NST")
            t("  TIME,IS*SOL_DT")
            t("  SOLVE")
            t("*ENDDO")
            t("FINISH")
            t(f"SAVE,{spec['name']}_trans,db")
            files["03_transient.mac"] = t.text()

    # ---------------- 04_post.mac ----------------
    dbname = f"{spec['name']}_trans" if ana.get("type") == "transient" else f"{spec['name']}_static"
    q = Buf("! 04_post.mac  时程导出（字段名 <=8 字符：A8 上限）")
    q("FINISH")
    q("/CLEAR,NOSTART")
    q(f"RESUME,{dbname},db")
    q()
    q("/POST1")
    q("*GET,NSET_NUM,ACTIVE,0,SET,NSET")
    q("*CFOPEN,out_time,CSV")

    cols = ["'TIME_s'", "'UY_MID_m'", "'RF_X1_N'"]          # 表头
    vals = ["TT", "UYV", "RFV"]                             # *VWRITE 变量
    fmts = ["E16.8"] * 3
    if is3d:
        cols.append("'RF_H_N'")
        vals.append("RFH")
        fmts.append("E16.8")
    cols.append("'RF_SY_N'")
    vals.append("RFSY")
    fmts.append("E16.8")
    if string:
        cols.append("'SWAY_deg'")
        vals.append("SW")
        fmts.append("E16.8")

    # output.fields 真正生效：只出用户点名的列（TIME_s 永远保留）。
    # 不写就全出，与旧行为一致；写错列名直接报错，不静默忽略。
    want = spec.get("output", {}).get("fields")
    if want:
        want = [want] if isinstance(want, str) else list(want)
        names = [c.strip("'") for c in cols]
        unknown = [w for w in want if w not in names]
        if unknown:
            raise SystemExit(f"output.fields 里有未知列 {unknown}；可选 {names}")
        keep = [i for i, n in enumerate(names) if n in want or n == "TIME_s"]
        missing_gate = [n for n in ("UY_MID_m", "RF_SY_N") if n not in [names[i] for i in keep]]
        if missing_gate:
            print(f"WARN: output.fields 去掉了 {missing_gate}，门 4/门 5 的"
                  "垂度与质量对账将无数据可判", file=sys.stderr)
        cols = [cols[i] for i in keep]
        vals = [vals[i] for i in keep]
        fmts = [fmts[i] for i in keep]

    q("*VWRITE," + ",".join(cols))
    q("(" + ",',',".join("A8" for _ in cols) + ")            ! 字段间必须有 ,',', 分隔")
    q("SET,FIRST")
    q("*DO,II,1,NSET_NUM")
    q("  *GET,TT,ACTIVE,0,SET,TIME")
    q("  *GET,UYV,NODE,OUT_NODE,U,Y")
    q("  *GET,RFV,NODE,OUT_SUP_NODE,F,X")
    sup_all = sorted({*sup_ids, *[t_ for t_ in top_ids if t_]})
    q("  ! 约束点竖向反力和：门 4（自重对账）与门 5（卸载质量守恒）都靠这一列")
    for j, sid in enumerate(sup_all):
        q(f"  *GET,RY{j+1},NODE,{sid},F,Y")
    q("  RFSY = " + "+".join(f"RY{j+1}" for j in range(len(sup_all))))
    if is3d:
        q("  *GET,RFZ,NODE,OUT_SUP_NODE,F,Z")
        q("  RFH = RFV*OUT_SUP_COS + RFZ*OUT_SUP_SIN")
    if string:
        q("  ! 摆角：用串顶/线夹两端当前坐标算，不用 arctan(UX/L)（后者假设串端只平动）")
        q("  *GET,UXT,NODE,OUT_ST_TOP,U,X")
        q("  *GET,UYT,NODE,OUT_ST_TOP,U,Y")
        q("  *GET,UZT,NODE,OUT_ST_TOP,U,Z")
        q("  *GET,UXE,NODE,OUT_ST_END,U,X")
        q("  *GET,UYE,NODE,OUT_ST_END,U,Y")
        q("  *GET,UZE,NODE,OUT_ST_END,U,Z")
        q("  STH = SQRT((UXE-UXT)**2+(UZE-UZT)**2)          ! 串两端水平位移差")
        q("  STV = OUT_ST_LEN + UYE - UYT                  ! 串当前竖直投影")
        q("  SW  = ATAN2(STH,STV)*57.2957795                ! 摆角，deg（大小，不分左右）")
    q("  *VWRITE," + ",".join(vals))
    q("  (" + ",',',".join("E16.8" for _ in vals) + ")")
    q("  SET,NEXT")
    q("*ENDDO")
    q("*CFCLOS")
    q("*STATUS,NSET_NUM")
    q("FINISH")
    files["04_post.mac"] = q.text()

    files["run.mac"] = ("! run.mac  顺序入口：一条命令跑完\n"
                        "*USE,01_model,mac\n"
                        "*USE,02_static,mac\n"
                        + ("*USE,03_transient,mac\n" if ana.get("type") == "transient" else "")
                        + "*USE,04_post,mac\n")
    files["spec_used.json"] = json.dumps(spec, ensure_ascii=False, indent=2) + "\n"

    outdir.mkdir(parents=True, exist_ok=True)
    # 本次不生成的旧宏必须删掉：切到 static 后残留的 03_transient.mac 会让 run.mac/人误用上一轮
    # 的卸载设置；只删本工具管理的那几个文件名，绝不碰目录里其它文件。
    managed = {"params.mac", "01_model.mac", "02_static.mac", "03_transient.mac",
               "04_post.mac", "run.mac"}
    stale = sorted(n for n in managed - set(files) if (outdir / n).is_file())
    for n in stale:
        (outdir / n).unlink()
    if stale:
        print(f"  已删除本次不生成的旧宏：{', '.join(stale)}")
    if ASCII_OUT:
        n_drop = 0
        for name in list(files):
            if name.endswith(".mac"):
                files[name], k = asciify(files[name])
                n_drop += k
        print(f"  --ascii：丢弃中文注释 {n_drop} 行（数据行未改）")
    for name, text in files.items():
        (outdir / name).write_text(text, encoding="utf-8")

    info = dict(nodes=len(nodes), chars=len(cable), strings=len(string),
                lumps=len(ice_mass), mid=mid_id, L=Ltot,
                w=w_cable + w_ice + w_string, w_string=w_string)
    return files, info


def main(argv=None):
    ap = argparse.ArgumentParser(description="由 JSON 规格生成 APDL 宏")
    ap.add_argument("spec")
    ap.add_argument("-o", "--outdir", required=True)
    ap.add_argument("--check", action="store_true", help="生成后自动跑 apdl_lint")
    ap.add_argument("--strict", action="store_true", help="出处不全（UNMARKED/未确认 ASSUMED）即拒绝生成")
    ap.add_argument("--ascii", action="store_true",
                    help="宏里只留 ASCII：丢弃中文注释（数据不动），消除 lint 的编码 WARN")
    ap.add_argument("--allow-non-ascii", action="store_true",
                    help="允许非 ASCII 输出目录（仅留档、不打算本机求解时用）")
    args = ap.parse_args(argv)

    global ASCII_OUT
    ASCII_OUT = bool(args.ascii)
    out = Path(args.outdir)
    check_ascii_dir(out, args.allow_non_ascii)
    ledger = []
    spec = load_spec(args.spec, ledger)
    assumed, unmarked = gate_provenance(ledger, args.strict)
    if spec.get("blocked"):
        print("规格里带着 derive_spec 判定的输入矛盾（blocked 字段）：")
        for b in spec["blocked"]:
            print(f"  × {b}")
        if args.strict:
            raise SystemExit("--strict 拒绝生成：先解决上面的输入矛盾（回图纸核对或修正参数卡），"
                             "或在不加 --strict 的情况下生成并自担风险。")
    files, info = gen(spec, out, ledger)
    files["provenance.json"] = json.dumps(ledger, ensure_ascii=False, indent=2) + "\n"
    (out / "provenance.json").write_text(files["provenance.json"], encoding="utf-8")

    # 证据台账（列与 templates/evidence_ledger.csv 一致）
    def esc(v):
        return '"' + str(v).replace('"', '""') + '"' if any(c in str(v) for c in ',"\n') else str(v)

    rows = ["item_id,entity_type,value,unit,status,source_image,source_region,"
            "confidence,derivation_or_rationale,impact_if_wrong"]
    for r in ledger:
        rows.append(",".join(esc(x) for x in (
            r["path"], r["path"].split(".")[0].split("[")[0], r["value"], r["unit"],
            r["state"], r["source"], r["locator"], r["confidence"],
            r["rationale"] or ("由源值推算" if r["state"] == "DERIVED" else ""),
            r["impact"])))
    files["evidence_ledger.csv"] = "\n".join(rows) + "\n"
    (out / "evidence_ledger.csv").write_text(files["evidence_ledger.csv"], encoding="utf-8")

    def cnt(st):
        return sum(1 for r in ledger if r["state"] == st)
    print(f"\n出处核对：EXPLICIT {cnt('EXPLICIT')}、DERIVED {cnt('DERIVED')}、"
          f"INFERRED {cnt('INFERRED')}、ASSUMED {cnt('ASSUMED')}（其中待确认 {len(assumed)}）、"
          f"UNMARKED {len(unmarked)}")
    print(f"  明细：{out}/provenance.json、{out}/evidence_ledger.csv")
    for r in assumed:
        print(f"  [{r['state']} 待确认] {r['path']} = {r['value']}  ← {r['source'] or '未填出处'}")

    print(f"生成到 {out}/")
    for name in sorted(files):
        print(f"  {name:18s} {len(files[name].splitlines()):5d} 行")
    print(f"\n规模：节点 {info['nodes']}、导线单元 {info['chars']}、串 {info['strings']}、"
          f"集中质量 {info['lumps']}；总长 {info['L']:.2f} m、跨中节点 {info['mid']}、总重 {info['w']:.1f} N")
    print("\n下一步：")
    print(f"  1) python3 apdl_lint.py {out}/*.mac")
    print(f"  2) python3 run_ansys.py {out}/run.mac --dry-run    # 确认后再去掉 --dry-run")

    if args.check:
        lint = Path(__file__).with_name("apdl_lint.py")
        print("\n== 自动 lint ==")
        return subprocess.call([sys.executable, str(lint)] + sorted(str(x) for x in out.glob("*.mac")))
    return 0


if __name__ == "__main__":
    sys.exit(main())
