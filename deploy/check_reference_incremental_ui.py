#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""本地/线上通用验收：/reference/ 的 Monthly Incremental Update 区块。
BASE 可用环境变量覆盖（本地 http.server / 线上 39.106.101.94）。
2026-11-16: 月卡改为横向滚动条（最新月最左、向右越早），本脚本构造 10 个月的
合成 payload 验证：
  1. 卡片顺序 = since 降序（card[0] = 最新月 Oct）
  2. 容器横向溢出滚动 + 提示/箭头状态
  3. › 箭头点击滚动、纵向滚轮转横向
  4. new_taxids=null 的回填卡显示「—」
  5. 双语标签与汇总数字
"""
import json
import os
import sys

from playwright.sync_api import sync_playwright

HERE = os.path.dirname(os.path.abspath(__file__))
BASE = os.environ.get("PVDB_BASE", "http://127.0.0.1:8899/reference_index.html")
INTERCEPT = os.environ.get("PVDB_INTERCEPT", "1") == "1"


def mk_month(label, since, until, seq, taxa, scanned):
    return {
        "label": label, "since": since, "until": until,
        "scanned": scanned, "status": "done",
        "new_plant_sequences": seq, "new_taxids": taxa,
    }


TEST_MONTHS = [
    mk_month("Jan", "2026-01-01", "2026-01-31", 1930, 36, 91331),
    mk_month("Feb", "2026-02-01", "2026-02-28", 35902, 42, 59917),
    mk_month("Mar", "2026-03-01", "2026-03-31", 30524, 70, 58774),
    mk_month("Apr", "2026-04-01", "2026-04-30", 12984, 25, 46819),
    mk_month("May", "2026-05-01", "2026-05-31", 12601, 56, 71794),
    mk_month("Jun", "2026-06-01", "2026-06-30", 7319, None, 32232),
    mk_month("Jul", "2026-07-01", "2026-07-29", 19996, 46, 39960),
    mk_month("Aug", "2026-08-01", "2026-08-31", 9877, None, 51234),
    mk_month("Sep", "2026-09-01", "2026-09-30", 8123, None, 44001),
    mk_month("Oct", "2026-10-01", "2026-10-31", 12984, 33, 46819),
]
PAYLOAD = {
    "started_at": "2026-01-01",
    "status": "complete",
    "total_months": 10,
    "completed_months": 10,
    "months": TEST_MONTHS,
    "summary": {
        "total_scanned": 498970,
        "total_new_plant_sequences": 144117,
        "total_new_taxids": 278,
        "note": "test note",
    },
    "updated_at": "2026-11-16T03:00:30+08:00",
    "last_sync_date": "2026-11-01",
}


def ck(cond, msg):
    global checks, fails
    checks += 1
    if not cond:
        fails.append(msg)
        print("  FAIL: " + msg)
    else:
        print("  ok  : " + msg)


fails = []
checks = 0


def make_handler(payload_str):
    def handler(route):
        route.fulfill(status=200, content_type="application/json", body=payload_str)
    return handler


def main():
    fails_local = fails
    with sync_playwright() as p:
        b = p.chromium.launch()
        pg = b.new_page(viewport={"width": 1500, "height": 1400})
        errs = []
        pg.on("pageerror", lambda e: errs.append("pageerror: %s" % e))
        pg.on("console", lambda m: errs.append("console.%s: %s" % (m.type, m.text))
              if m.type == "error" else None)

        if INTERCEPT:
            pg.route("**/reference/data/incremental_status.json*",
                     make_handler(json.dumps(PAYLOAD, ensure_ascii=False)))

        pg.goto(BASE, wait_until="networkidle")
        pg.wait_for_selector("#us-monthly-cards > div", timeout=15000)

        print("== 卡片顺序（最新最左）==")
        cards = pg.query_selector_all("#us-monthly-cards > div")
        ck(len(cards) == 10, "卡片数 = 10（实得 %d）" % len(cards))
        labels = [c.inner_text().split("\n")[1] for c in cards]
        print("  labels =", labels)
        ck(labels[:4] == ["Oct", "Sep", "Aug", "Jul"], "前 4 张 = Oct,Sep,Aug,Jul（最新最左）")
        ck(labels[-1] == "Jan", "最后一张 = Jan（最旧最右）")
        first = cards[0].inner_text()
        ck("12,984" in first, "Oct 序列数 12,984 在首卡")
        card_title = pg.evaluate(
            "() => document.querySelector('#us-monthly-cards > div').getAttribute('title')")
        ck(card_title == "2026-10-01 → 2026-10-31", "首卡 title 属性含 since→until 窗口")
        ck("33" in first and "—" not in first, "Oct 卡 taxids=33 正常渲染、无破折号")
        sep_text = cards[1].inner_text()
        ck("—" in sep_text and "个新分类单元" not in sep_text,
           "Sep 卡 new_taxids=null 显示 — 且无分类单元标签")

        print("== 滚动容器 ==")
        ov = pg.evaluate(
            "() => { const c = document.getElementById('us-monthly-cards');"
            " return c.scrollWidth > c.clientWidth; }")
        ck(ov, "容器横向溢出（scrollWidth > clientWidth）")
        hint = pg.evaluate(
            "() => getComputedStyle(document.getElementById('us-hint')).visibility")
        ck(hint == "visible", "溢出提示可见")
        left_disabled = pg.evaluate(
            "() => document.getElementById('us-nav-left').disabled")
        right_disabled = pg.evaluate(
            "() => document.getElementById('us-nav-right').disabled")
        ck(left_disabled, "最左位置: ‹ 禁用")
        ck(not right_disabled, "最左位置: › 可用")

        print("== 箭头滚动 ==")
        before = pg.evaluate("() => document.getElementById('us-monthly-cards').scrollLeft")
        pg.click("#us-nav-right")
        pg.wait_for_timeout(700)
        after = pg.evaluate("() => document.getElementById('us-monthly-cards').scrollLeft")
        ck(after > before, "› 点击后 scrollLeft 增加 (%d → %d)" % (before, after))
        # 回到最左再测滚轮（最大滚动位有限，需与回零后的值比较）
        pg.evaluate("() => document.getElementById('us-monthly-cards').scrollLeft = 0")
        pg.wait_for_timeout(600)
        wheel_before = pg.evaluate(
            "() => document.getElementById('us-monthly-cards').scrollLeft")
        pg.hover("#us-monthly-cards")
        pg.mouse.wheel(0, 600)
        pg.wait_for_timeout(400)
        wheeled = pg.evaluate("() => document.getElementById('us-monthly-cards').scrollLeft")
        ck(wheeled > wheel_before,
           "纵向滚轮转横向滚动 (%d → %d)" % (wheel_before, wheeled))

        print("== 汇总 & 状态行 ==")
        s = pg.inner_text("#us-summary")
        ck("144,117" in s, "汇总序列数 144,117")
        ck("498,970" in s, "汇总扫描数 498,970")
        ck("278" in s, "汇总分类单元 278")
        st = pg.inner_text("#us-status-text")
        ck("10" in st, "状态行含 10 个月")

        print("== 切换到中文 ==")
        pg.evaluate("localStorage.removeItem('pvdb_lang')")
        pg.reload(wait_until="networkidle")
        pg.wait_for_selector("#us-monthly-cards > div", timeout=15000)
        btn = pg.query_selector("#pvdb-lang-btn") or pg.query_selector("#pvdb-i18n-btn")
        ck(btn is not None, "多语言按钮存在")
        if btn:
            btn.click()
            zh_cards = pg.query_selector_all("#us-monthly-cards > div")
            first_zh = zh_cards[0].inner_text()
            print("  card[0] zh = %r" % first_zh.replace("\n", " | "))
            ck("新增植物病毒序列" in first_zh, "中文标签 新增植物病毒序列")
            ck("个新分类单元" in first_zh, "中文段标签 个新分类单元")
            s_zh = pg.inner_text("#us-summary")
            ck("本周期合计" in s_zh, "中文汇总 本周期合计")
            pg.screenshot(path=os.path.join(HERE, "zh.png"), full_page=False)

        # 回英文截图
        if btn:
            btn.click()
            pg.wait_for_timeout(400)
            ck("new plant virus sequences" in
               pg.query_selector_all("#us-monthly-cards > div")[0].inner_text(),
               "切回英文后标签复原")
        pg.screenshot(path=os.path.join(HERE, "en.png"), full_page=False)

        print("== JS 错误 ==")
        ck(len(errs) == 0, "无 JS 错误（实得 %d: %s）" % (len(errs), errs[:3]))

        b.close()

    print("\n%d checks, %d failed" % (checks, len(fails)))
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
