import json
import re
import flet as ft
from core_common import LottoDatabase, LottoAttrClassifier, ZodiacCalendarEngine, sync_lottery_data
from engines import AnalyticsEngine, ZodiacComboEngine


def make_table(headers, rows_data):
    """构建支持手机横向滑动的数据表格"""
    return ft.Container(
        content=ft.Row(
            [
                ft.DataTable(
                    columns=[ft.DataColumn(ft.Text(h, size=12, weight=ft.FontWeight.BOLD, color="#9CA3AF")) for h in headers],
                    rows=[
                        ft.DataRow(cells=[ft.DataCell(ft.Text(str(c), size=12)) for c in r])
                        for r in rows_data
                    ],
                    column_spacing=16,
                    heading_row_height=36,
                    data_row_min_height=34,
                )
            ],
            scroll=ft.ScrollMode.AUTO,
        ),
        bgcolor="#161B22",
        border=ft.Border.all(1, "#1F2937"),
        border_radius=8,
        padding=4,
    )


def main(page: ft.Page):
    LottoDatabase.init_db()
    page.title = "LottoQuant Pro"
    page.theme_mode = ft.ThemeMode.DARK
    page.bgcolor = "#0E1117"
    page.padding = 10
    page.scroll = ft.ScrollMode.AUTO

    state = {
        "system": "home",   # home / flat / special
        "source": "am",
        "tab_idx": 0,
        "picks": [],
        "combos": [],
        "bt_res": None,
    }
    status_text = ft.Text("就绪", color="#10B981", size=12, weight=ft.FontWeight.BOLD)

    def notify(msg, color="#10B981"):
        status_text.value = msg
        status_text.color = color
        page.open(ft.SnackBar(ft.Text(msg), bgcolor="#1F2937"))
        page.update()

    def on_sync_click(e):
        status_text.value = "⏳ 正在同步官网..."
        status_text.color = "#FBBF24"
        page.update()
        ok, msg = sync_lottery_data(state["source"])
        notify(msg, "#10B981" if ok else "#EF4444")
        render_view()

    # ---------------- 索引首页 ----------------
    def build_home_view():
        return ft.Column(
            [
                ft.Container(height=60),
                ft.Text(
                    "LottoQuant Pro\n量化分析与实战决策总控中心",
                    size=22,
                    weight=ft.FontWeight.BOLD,
                    text_align=ft.TextAlign.CENTER,
                    color="#F9FAFB",
                ),
                ft.Container(height=30),
                ft.Container(
                    content=ft.Text("📊  平码系统", size=24, weight=ft.FontWeight.BOLD, color="#F9FAFB"),
                    alignment=ft.Alignment(0, 0),
                    height=150,
                    bgcolor="#111827",
                    border=ft.Border.all(2, "#2563EB"),
                    border_radius=18,
                    on_click=lambda _: (state.update({"system": "flat", "tab_idx": 0}), render_view()),
                    ink=True,
                ),
                ft.Container(height=16),
                ft.Container(
                    content=ft.Text("🎯  特码系统", size=24, weight=ft.FontWeight.BOLD, color="#F9FAFB"),
                    alignment=ft.Alignment(0, 0),
                    height=150,
                    bgcolor="#111827",
                    border=ft.Border.all(2, "#10B981"),
                    border_radius=18,
                    on_click=lambda _: (state.update({"system": "special", "tab_idx": 0}), render_view()),
                    ink=True,
                ),
            ],
            horizontal_alignment=ft.CrossAxisAlignment.CENTER,
        )

    # ---------------- 子系统通用视图 ----------------
    def build_system_view():
        is_flat = state["system"] == "flat"
        sys_key = "flat" if is_flat else "special"
        odds_key = f"{sys_key}_global_odds"
        default_odds = "12.0" if is_flat else "48.0"
        cur_odds = float(LottoDatabase.get_config(odds_key, default_odds))
        df = LottoDatabase.get_records(state["source"])

        odds_field = ft.TextField(
            value=f"{cur_odds:.1f}", width=70, height=36, text_align=ft.TextAlign.CENTER,
            border_color="#F59E0B", text_size=13, content_padding=4,
            on_submit=lambda e: (LottoDatabase.set_config(odds_key, e.control.value), notify(f"赔率已保存为 1:{e.control.value}")),
        )

        top_bar = ft.Column(
            [
                ft.Row(
                    [
                        ft.Button("🏠 首页", bgcolor="#4F46E5", color="white", on_click=lambda _: (state.update({"system": "home"}), render_view())),
                        ft.Text("📊 平码系统" if is_flat else "🎯 特码系统", size=15, weight=ft.FontWeight.BOLD, color="#60A5FA"),
                        ft.Dropdown(
                            width=95, value=state["source"], text_size=12,
                            options=[ft.dropdown.Option("am", "澳门彩"), ft.dropdown.Option("hk", "香港彩")],
                            on_select=lambda e: (state.update({"source": e.control.value}), render_view()),
                        ),
                    ],
                    alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                ),
                ft.Row(
                    [
                        ft.Text("赔率 1:", color="#F59E0B", size=12, weight=ft.FontWeight.BOLD),
                        odds_field,
                        ft.Button("🌐 同步官网", bgcolor="#10B981", color="white", on_click=on_sync_click, expand=True),
                    ],
                    spacing=8,
                ),
                status_text,
            ],
            spacing=6,
        )

        # --- Tab 1: 实时监控与智能选号 ---
        hist_rows = []
        if not df.empty:
            for _, r in df.head(25).iterrows():
                if is_flat:
                    p_txt = f"{r['平一肖']}-{r['平二肖']}-{r['平三肖']}-{r['平四肖']}-{r['平五肖']}-{r['平六肖']}"
                    hist_rows.append([r["期数显示"], p_txt, r["特码生肖"]])
                else:
                    hist_rows.append([r["期数显示"], str(r["特码"]).zfill(2), r["特码生肖"], LottoAttrClassifier.get_color(r["特码"])])

        pred_result_txt = ft.Text(
            f"🎯 当前方案: {'-'.join(state['picks'])}" if state["picks"] else "点击下方按钮生成预测方案",
            size=16, weight=ft.FontWeight.BOLD, color="#FBBF24", text_align=ft.TextAlign.CENTER
        )
        algo_dd = ft.Dropdown(
            value="1", expand=True, text_size=12,
            options=[
                ft.dropdown.Option("1", "公式1: 短周期强动量" if is_flat else "智能六肖偏离量化"),
                ft.dropdown.Option("2", "公式2: 贝叶斯多窗口" if is_flat else "马尔可夫转移概率"),
                ft.dropdown.Option("3", "公式3: 二阶马尔可夫" if is_flat else "ARMA自适应动量"),
                ft.dropdown.Option("4", "多策略交叉共识"),
            ]
        )

        def on_gen_pred(e):
            if df.empty: notify("请先同步开奖数据", "#EF4444"); return
            idx = int(algo_dd.value)
            if is_flat:
                picks, combos = ZodiacComboEngine.predict_zodiac_combos(df, algo_idx=idx, combo_size=2)
                state["picks"], state["combos"] = picks, combos
            else:
                picks = AnalyticsEngine.run_prediction(df, algo_idx=idx, count=6, lock_head=True)
                state["picks"] = picks
            pred_result_txt.value = f"🎯 推荐组合: {'-'.join(state['picks'])}"
            page.update()

        tab1_content = ft.Column(
            [
                ft.Text("下期智能预测", weight=ft.FontWeight.BOLD, color="#60A5FA"),
                ft.Row([algo_dd, ft.Button("生成预测", bgcolor="#2563EB", color="white", on_click=on_gen_pred)]),
                ft.Container(content=pred_result_txt, bgcolor="#161B22", padding=10, border_radius=8, alignment=ft.Alignment(0, 0)),
                ft.Text("历史开奖记录 (横向滑动查看)", weight=ft.FontWeight.BOLD, color="#60A5FA"),
                make_table(["期数", "平码生肖", "特肖"] if is_flat else ["期数", "特码", "生肖", "波色"], hist_rows),
            ],
            scroll=ft.ScrollMode.AUTO, spacing=10,
        )

        # --- Tab 2: 追号与对冲倍投模型 ---
        base_bet_tf = ft.TextField(value="10", width=70, height=36, text_size=12)
        stages_tf = ft.TextField(value="3", width=60, height=36, text_size=12)
        chase_rows = []
        base_v = float(base_bet_tf.value or 10)
        st_v = int(stages_tf.value or 3)
        cnt_unit = max(1, len(state["combos"])) if is_flat else 25
        bets = (ZodiacComboEngine if is_flat else AnalyticsEngine).compute_adaptive_bets(base_v, cnt_unit, st_v, cur_odds, "断缆对冲")
        cum = 0.0
        for s_i, b in enumerate(bets, 1):
            cost = b * cnt_unit; cum += cost; pnl = b * cur_odds - cum
            chase_rows.append([f"第{s_i}期", f"{b:.0f}元", f"{cost:.0f}元", f"{cum:.0f}元", f"{pnl:+.0f}元"])

        def on_commit_live(e):
            if not state["picks"]: notify("请先在【实时监控】生成预测方案", "#EF4444"); return
            next_p = int(df.iloc[0]["期数"]) + 1 if not df.empty else 1
            codes = state["combos"] if is_flat else sorted(list(set(n for z in state["picks"] for n in ZodiacCalendarEngine.build_zodiac_mapping()[1].get(z, []))))
            LottoDatabase.add_live_bet({
                "lottery_type": state["source"], "task_name": f"追号: {'-'.join(state['picks'])}",
                "start_period": next_p, "target_type": "生肖组合" if is_flat else "生肖",
                "target_values": "-".join(state["picks"]), "target_codes": codes,
                "stages": st_v, "base_bet": base_v, "plan_mode": "断缆对冲", "step_bets": bets
            }, system_type=sys_key)
            notify("✔ 已推送至【实战看板】！")
            state["tab_idx"] = 3
            render_view()

        tab2_content = ft.Column(
            [
                ft.Row([ft.Text("基准注额:"), base_bet_tf, ft.Text("期数:"), stages_tf]),
                make_table(["轮次", "注额", "当期投", "累计投", "预期净利"], chase_rows),
                ft.Button("💼 确认并推送至【实战看板】", bgcolor="#10B981", color="white", on_click=on_commit_live),
            ],
            scroll=ft.ScrollMode.AUTO, spacing=10,
        )

        # --- Tab 3: 智能全站多维推荐 ---
        rec_rows = []
        if not df.empty:
            if is_flat:
                for sz, lbl in [(2, "两肖"), (3, "三肖")]:
                    cdf = ZodiacComboEngine.get_combo_omission_metrics(df, combo_size=sz, top_n=5)
                    for _, r in cdf.iterrows():
                        rec_rows.append([lbl, r["生肖组合"], f"{r['出现次数']}次", f"{r['当前遗漏']}期"])
            else:
                for m in AnalyticsEngine.get_multi_dim_metrics(df, 30):
                    rec_rows.append([m["dim"], m["val"], m["cnt"], m["rate"]])
        tab3_content = ft.Column([make_table(["维度", "推荐", "开出", "遗漏/胜率"], rec_rows)], scroll=ft.ScrollMode.AUTO)

        # --- Tab 4: 实战看板 ---
        live_df = LottoDatabase.get_live_bets(state["source"], only_active=True, system_type=sys_key)
        live_rows = []
        for _, t in live_df.iterrows():
            live_rows.append([f"#{t['id']}", t["task_name"], f"{t['current_step']}/{t['stages']}", t["status"]])
        tab4_content = ft.Column(
            [
                ft.Row([ft.Button("🗑️ 清空实盘记录", bgcolor="#DC2626", color="white", on_click=lambda _: (LottoDatabase.clear_live_bets(state["source"], sys_key), render_view()))]),
                make_table(["单号", "目标", "进度", "状态"], live_rows),
            ],
            scroll=ft.ScrollMode.AUTO, spacing=10,
        )

        # --- Tab 5: AI 策略全量回测 ---
        bt_rows = []
        bt_summary = ft.Text("点击下方按钮执行 Walk-Forward 真实时序回测", color="#9CA3AF")
        if state["bt_res"]:
            res = state["bt_res"]
            rate = (res["win_rounds"] / res["rounds"] * 100) if res["rounds"] > 0 else 0
            bt_summary = ft.Text(f"轮次: {res['rounds']} | 胜率: {rate:.1f}% | 净利: {res['pnl']:+.1f}元", color="#10B981", weight=ft.FontWeight.BOLD)
            for d in res["details"][-15:]:
                bt_rows.append([d["round_title"], d["period_display"], d["picks_str"], d["status_txt"], f"{d['pnl']:+.0f}"])

        def on_run_bt(e):
            if df.empty: notify("请先同步数据", "#EF4444"); return
            if is_flat:
                state["bt_res"] = ZodiacComboEngine.simulate_combo_backtest(df, 60, 1, 2, 3, "断缆对冲", cur_odds)
            else:
                state["bt_res"] = AnalyticsEngine.simulate_walk_forward_backtest(df, 30, 1, "断缆对冲", False, True, cur_odds)
            state["tab_idx"] = 4
            render_view()

        tab5_content = ft.Column(
            [
                ft.Button("▶ 执行近30/60期策略回测", bgcolor="#10B981", color="white", on_click=on_run_bt),
                bt_summary,
                make_table(["轮次", "期数", "推荐", "状态", "净利"], bt_rows),
            ],
            scroll=ft.ScrollMode.AUTO, spacing=10,
        )

        # --- Tab 6: 周期盈利数据分析 ---
        pnl_rows = []
        if not df.empty:
            for lbl, sp in [("单周(7期)", 7), ("单月(30期)", 30), ("季度(90期)", 90)]:
                act_sp = min(sp, len(df))
                if act_sp < 6: continue
                r = ZodiacComboEngine.simulate_combo_backtest(df, act_sp, 1, 2, 3, "断缆对冲", cur_odds) if is_flat else AnalyticsEngine.simulate_walk_forward_backtest(df, act_sp, 1, "断缆对冲", True, True, cur_odds)
                pnl_rows.append([lbl, f"{r['rounds']}轮", f"{r['win_rounds']}胜", f"{r['pnl']:+.0f}元"])
        tab6_content = ft.Column([make_table(["周期", "轮次", "胜出", "净收益"], pnl_rows)], scroll=ft.ScrollMode.AUTO)

        tabs = ft.Tabs(
            selected_index=state["tab_idx"],
            on_change=lambda e: state.update({"tab_idx": e.control.selected_index}),
            tabs=[
                ft.Tab(text="实时监控", content=ft.Container(content=tab1_content, padding=ft.Padding.only(top=8))),
                ft.Tab(text="追号模型", content=ft.Container(content=tab2_content, padding=ft.Padding.only(top=8))),
                ft.Tab(text="多维推荐", content=ft.Container(content=tab3_content, padding=ft.Padding.only(top=8))),
                ft.Tab(text="实战看板", content=ft.Container(content=tab4_content, padding=ft.Padding.only(top=8))),
                ft.Tab(text="AI回测", content=ft.Container(content=tab5_content, padding=ft.Padding.only(top=8))),
                ft.Tab(text="周期盈利", content=ft.Container(content=tab6_content, padding=ft.Padding.only(top=8))),
            ],
            expand=True,
        )
        return ft.Column([top_bar, ft.Divider(color="#1F2937"), tabs], expand=True)

    def render_view():
        page.controls.clear()
        page.add(build_home_view() if state["system"] == "home" else build_system_view())
        page.update()

    render_view()


if __name__ == "__main__":
    if hasattr(ft, "run"):
        ft.run(main)
    else:
        ft.app(target=main)
