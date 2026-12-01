# -*- coding: utf-8 -*-
"""
青少年学习状态快测 · 评分脚本确定性测试

测试原则（针对"假绿测试"两种形态的防御）：
1. 不写恒真断言 —— 每个用例都断言手算过的具体分值，不用"大于0"这类永真条件；
2. 全量验证不挑样本 —— 5 个类别各有独立用例 + 并列卡点的 tie-break 用例，
   任一类别的算错都会让至少一个用例失败；
3. 三态区分 —— 合法输入 exit 0 且产出 JSON；非法输入 exit 2 且 stderr 有说明，
   绝不静默放行（防止"喂错输入也返回结果"的假绿）；
4. 反例断言 —— all-max 用例锁定"无困扰孩子绝不判黄灯"（防 attention v1.2.0
   修过的"问题分/能力分混加"类 bug 复发）。
"""
import json
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "scripts" / "score_quick_test.py"

CAT_A = "学习动力"
CAT_B = "注意与效率"
CAT_C = "方法与习惯"
CAT_D = "情绪与压力"
CAT_E = "亲子支持"


def run_script(args):
    """返回 (exit_code, stdout, stderr)。"""
    proc = subprocess.run(
        [sys.executable, str(SCRIPT)] + args,
        capture_output=True,
        text=True,
    )
    return proc.returncode, proc.stdout, proc.stderr


class TestValidScoring(unittest.TestCase):
    """合法输入：exit 0，JSON 可解析，分值等于手算值。"""

    def _scores(self, answers):
        code, out, err = run_script([answers])
        self.assertEqual(code, 0, f"exit 应为 0，实际 {code}，stderr={err}")
        return json.loads(out)

    def test_all_max_no_stuck_point(self):
        """全 3 分：五类全 10，无黄灯、无卡点（反例断言：无困扰孩子不被判弱）。"""
        data = self._scores("3,3,3,3,3,3,3,3,3,3,3,3")
        for cat in (CAT_A, CAT_B, CAT_C, CAT_D, CAT_E):
            self.assertEqual(data["categories"][cat]["score"], 10, cat)
            self.assertEqual(data["categories"][cat]["band"], "稳", cat)
        self.assertIsNone(data["stuck_point"])
        self.assertIn("复测", data["routing"])

    def test_all_min_systemic(self):
        """全 0 分：五类全 0，黄灯 x5，卡点取最早类别，路由为系统性问题。"""
        data = self._scores("0,0,0,0,0,0,0,0,0,0,0,0")
        for cat in (CAT_A, CAT_B, CAT_C, CAT_D, CAT_E):
            self.assertEqual(data["categories"][cat]["score"], 0, cat)
            self.assertEqual(data["categories"][cat]["band"], "黄灯", cat)
        self.assertEqual(data["stuck_point"], CAT_A)
        self.assertIn("parent-line-smile", data["routing"])

    def test_mixed_vector_hand_computed(self):
        """
        混合向量手算：A=9/9->10, B=6/9->7, C=2/6->3, D=6/6->10, E=4/6->7。
        仅 C 黄灯 -> 卡点=C，路由指向 parent-line-learning。
        """
        data = self._scores("3,3,3,2,2,2,1,1,3,3,2,2")
        expected = {
            CAT_A: (9, 10, "稳"),
            CAT_B: (6, 7, "波动"),
            CAT_C: (2, 3, "黄灯"),
            CAT_D: (6, 10, "稳"),
            CAT_E: (4, 7, "波动"),
        }
        for cat, (raw, score, band) in expected.items():
            self.assertEqual(data["categories"][cat]["raw"], raw, cat)
            self.assertEqual(data["categories"][cat]["score"], score, cat)
            self.assertEqual(data["categories"][cat]["band"], band, cat)
        self.assertEqual(data["stuck_point"], CAT_C)
        self.assertIn("parent-line-learning", data["routing"])

    def test_boundary_four_of_six_is_not_yellow(self):
        """
        边界锁定：C/D/E 类 raw=4/6 -> 6.67 -> 7 分，属"波动"不是"黄灯"。
        这是 attention v1.2.0 踩过的误判边界，必须锁死。
        """
        data = self._scores("3,3,3,3,3,3,2,2,3,3,3,3")
        for cat in (CAT_C,):
            self.assertEqual(data["categories"][cat]["score"], 7, cat)
            self.assertEqual(data["categories"][cat]["band"], "波动", cat)
        self.assertIsNone(data["stuck_point"])

    def test_rounding_five_of_nine(self):
        """舍入锁定：B raw=5/9 -> 5.56 -> 6 分（四舍五入，非截断）。"""
        data = self._scores("0,0,0,2,2,1,3,3,3,3,3,3")
        self.assertEqual(data["categories"][CAT_B]["raw"], 5)
        self.assertEqual(data["categories"][CAT_B]["score"], 6)
        self.assertEqual(data["categories"][CAT_A]["score"], 0)
        self.assertEqual(data["stuck_point"], CAT_A)

    def test_tie_break_picks_earliest_category(self):
        """并列卡点：A 与 C 同为 2 分时，卡点取类别顺序在前的 A。"""
        data = self._scores("1,1,0,3,3,3,1,0,3,3,3,3")
        self.assertEqual(data["categories"][CAT_A]["score"], 2)
        self.assertEqual(data["categories"][CAT_C]["score"], 2)
        self.assertEqual(data["stuck_point"], CAT_A)

    def test_three_yellow_is_systemic_override(self):
        """3 类以上黄灯：覆盖单类路由，整体判系统性问题 -> parent-line-smile。"""
        data = self._scores("0,0,0,0,1,0,0,0,0,1,3,3")
        # A=0, B=1/9->1, C=0, D=1/6->2, E=6/6->10
        self.assertEqual(data["categories"][CAT_A]["score"], 0)
        self.assertEqual(data["categories"][CAT_E]["score"], 10)
        self.assertEqual(data["stuck_point"], CAT_A)
        self.assertIn("parent-line-smile", data["routing"])


class TestInvalidInput(unittest.TestCase):
    """非法输入：exit 2，stderr 有可读说明，stdout 不产出结果（三态区分）。"""

    def test_wrong_count_rejected(self):
        code, out, err = run_script(["3,3,3"])
        self.assertEqual(code, 2)
        self.assertEqual(out.strip(), "")
        self.assertIn("12", err)

    def test_out_of_range_rejected(self):
        code, out, err = run_script(["3,3,3,3,3,3,3,3,3,3,3,4"])
        self.assertEqual(code, 2)
        self.assertIn("0", err)

    def test_non_integer_rejected(self):
        code, out, err = run_script(["3,3,3,x,3,3,3,3,3,3,3,3"])
        self.assertEqual(code, 2)
        self.assertTrue(err.strip())

    def test_negative_rejected(self):
        code, out, err = run_script(["3,3,3,-1,3,3,3,3,3,3,3,3"])
        self.assertEqual(code, 2)

    def test_empty_rejected(self):
        code, out, err = run_script([""])
        self.assertEqual(code, 2)


if __name__ == "__main__":
    unittest.main(verbosity=2)
