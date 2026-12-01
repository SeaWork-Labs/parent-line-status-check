#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
青少年学习状态快测 · 12 项评分脚本（确定性算分，避免 AI 心算出错）

用法：
    python3 score_quick_test.py "3,2,1,0,3,2,1,0,3,2,1,0"

输入：12 个 0-3 的整数，逗号分隔，顺序固定为：
    动力1-3, 注意效率1-3, 方法1-2, 情绪1-2, 亲子1-2
    0=从不/很少  1=有时  2=经常  3=几乎总是

输出：JSON（stdout，UTF-8），字段：
    categories   五类 {原始分, 满分, 归一化分(0-10), 档位}
    radar        可直接粘贴给家长的字符条雷达图
    stuck_point  主卡点类别名（无黄灯为 null）
    week_action  主卡点对应的本周 1 个小动作（无卡点为 null）
    routing      分流建议（含目标 skill slug）

退出码（三态，调用方必须区别对待）：
    0  输入合法，已产出结果
    2  输入非法，stderr 有说明，stdout 无结果
    1  未预期错误

设计约束：
    - 12 题全部按"能力方向"命题（分高=状态好），脚本不做反向计分，
      从结构上杜绝"问题分与能力分混加"的评级 bug；
    - 档位边界：>=8 稳，>=5 波动，<=4 黄灯；
    - 并列卡点取类别顺序在前者，保证结果可复现。
"""
import json
import sys

# 类别定义：(名称, 题目下标区间, 满分, 分流目标, 本周动作)
# 顺序即并列卡点的 tie-break 顺序
CATEGORIES = [
    (
        "学习动力",
        (0, 3),
        9,
        "parent-line-smile（SMILE M 心力深测：动力是系统问题，别急着逼努力）",
        "本周做 1 次『理由对话』：问孩子『最近哪件事做完让你觉得自己还行』，"
        "只倾听不评判，把答案记下来——下次谈学习从这件事切入。",
    ),
    (
        "注意与效率",
        (3, 6),
        9,
        "parent-line-attention（注意与效率专项：先分清走神/分心/坐不住再练）",
        "本周选 1 个固定作业时段，用『先做 10 分钟就能停』的启动规则试 3 次，"
        "记录每次实际用时，只和自己比。",
    ),
    (
        "方法与习惯",
        (6, 8),
        6,
        "parent-line-learning（学习力陪练）或 parent-line-l-factor（学习技能诊断）",
        "本周从 1 科开始建『错题三栏』（错因/正解/再练日期），只抓 3 道题，不求全。",
    ),
    (
        "情绪与压力",
        (8, 10),
        6,
        "parent-line-smile（SMILE S 因子深测）；若伴随长期不去学/持续失眠/情绪低落，"
        "转 public-sunward-recovery（休学厌学复苏陪伴）",
        "本周和孩子约定 1 个『考砸了先说什么』的暗号（如先吃饭再谈卷子），"
        "把情绪和复盘分开，不当场分析。",
    ),
    (
        "亲子支持",
        (10, 12),
        6,
        "public-family-comm（亲子沟通场景训练：这一类的扳机大半在家长侧）",
        "本周把 1 次『催作业』换成 1 个具体请求（如『先完成数学前 3 题』），"
        "其余的话先咽回。",
    ),
]

BAND_STABLE = "稳"
BAND_WATCH = "波动"
BAND_YELLOW = "黄灯"

USAGE = (
    '用法: python3 score_quick_test.py "a1,a2,a3,b1,b2,b3,c1,c2,d1,d2,e1,e2"\n'
    "12 个 0-3 整数（0=从不/很少 1=有时 2=经常 3=几乎总是），顺序：动力3+注意效率3+方法2+情绪2+亲子2"
)


def band_of(score):
    """归一化分 -> 档位。边界即判定，无中间模糊带。"""
    if score >= 8:
        return BAND_STABLE
    if score >= 5:
        return BAND_WATCH
    return BAND_YELLOW


def render_radar(scored):
    """生成字符条雷达图，家长可直接阅读。"""
    lines = ["📊 学习状态速览（10 分制）"]
    for name, raw, maximum, score, band in scored:
        pad = " " * max(0, 12 - 2 * len(name))
        bar = "█" * score + "░" * (10 - score)
        lines.append(f"{name}{pad}{bar} {score}（{band}）")
    return "\n".join(lines)


def build_result(answers):
    """answers: 长度 12 的 int 列表 -> 结果 dict。"""
    scored = []
    for name, (start, end), maximum, _, _ in CATEGORIES:
        raw = sum(answers[start:end])
        score = int(raw * 10.0 / maximum + 0.5)  # 四舍五入，非截断
        scored.append((name, raw, maximum, score, band_of(score)))

    categories = {}
    for name, raw, maximum, score, band in scored:
        categories[name] = {
            "raw": raw,
            "max": maximum,
            "score": score,
            "band": band,
        }

    yellow = [item for item in scored if item[4] == BAND_YELLOW]
    watch = [item for item in scored if item[4] == BAND_WATCH]
    cat_by_name = {c[0]: c for c in CATEGORIES}
    stuck_point = None
    week_action = None

    def pick_stuck(candidates):
        """分最低者；并列时取类别顺序在前者（CATEGORIES 顺序即可复现）。"""
        return min(candidates, key=lambda item: (item[3], scored.index(item)))

    if len(yellow) >= 3:
        # 系统性问题：覆盖单类路由，先整体深定位
        stuck = pick_stuck(yellow)
        stuck_point = stuck[0]
        detail = "；".join(f"{item[0]}→{cat_by_name[item[0]][3]}" for item in yellow)
        routing = (
            f"{len(yellow)} 类亮黄灯，属系统性问题：建议先做正式 SMILE 五因子测评"
            "（parent-line-smile）整体深定位，再决定练什么。分项去向："
            + detail
        )
    elif yellow:
        stuck = pick_stuck(yellow)
        stuck_point = stuck[0]
        week_action = cat_by_name[stuck_point][4]
        routing = (
            f"主卡点：{stuck_point}（{stuck[3]}/10，黄灯）→ {cat_by_name[stuck_point][3]}。"
            "其余类别维持现有节奏，4 周后复测对比。"
        )
    elif watch:
        names = "、".join(item[0] for item in watch)
        routing = (
            f"无明显黄灯，关注波动类：{names}。保持现有动作即可，"
            "4 周后复测对比分数变化；若某类跌到 4 分及以下再按黄灯处理。"
        )
    else:
        routing = "五类俱稳，保持现有节奏，4 周后复测一次做趋势对比。"

    return {
        "categories": categories,
        "radar": render_radar(scored),
        "stuck_point": stuck_point,
        "week_action": week_action,
        "routing": routing,
    }


def main(argv):
    if len(argv) == 2 and argv[1] in ("-h", "--help"):
        print(USAGE)
        return 0
    if len(argv) != 2:
        sys.stderr.write("错误：需要且仅需要 1 个参数（12 个逗号分隔的 0-3 整数）。\n" + USAGE + "\n")
        return 2

    raw = argv[1].strip()
    if not raw:
        sys.stderr.write("错误：输入为空。\n" + USAGE + "\n")
        return 2

    parts = [p.strip() for p in raw.replace("，", ",").split(",")]
    if len(parts) != 12:
        sys.stderr.write(f"错误：需要 12 个分值，实际收到 {len(parts)} 个。\n" + USAGE + "\n")
        return 2

    answers = []
    for idx, part in enumerate(parts, start=1):
        try:
            value = int(part)
        except ValueError:
            sys.stderr.write(f"错误：第 {idx} 个分值 '{part}' 不是整数（只接受 0-3）。\n")
            return 2
        if not 0 <= value <= 3:
            sys.stderr.write(f"错误：第 {idx} 个分值 {value} 越界（只接受 0-3）。\n")
            return 2
        answers.append(value)

    result = build_result(answers)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main(sys.argv))
    except Exception as exc:  # noqa: BLE001 - 顶层兜底，区分于输入非法
        sys.stderr.write(f"未预期错误：{exc}\n")
        sys.exit(1)
