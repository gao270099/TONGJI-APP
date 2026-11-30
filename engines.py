import itertools
import numpy as np
import pandas as pd
from core_common import ZodiacCalendarEngine, LottoAttrClassifier, num_to_zodiac


# ==========================================
# 一、 特码系统核心引擎
# ==========================================
class BayesianRegimeEngine:
    @classmethod
    def compute_regime(cls, chrono_df, head_z, window_size=30, prior_weight=15.0):
        if chrono_df is None or len(chrono_df) < 6:
            return {"regime": "MOMENTUM_ATTACK", "desc": "数据预热期", "mci": 0.25, "max_zscore": 0.0, "picks": [], "bet_multiplier": 1.0}
        w_df = chrono_df.iloc[-window_size:] if len(chrono_df) >= window_size else chrono_df
        w_len = len(w_df)
        _, z_to_nums = ZodiacCalendarEngine.build_zodiac_mapping(head_z)
        z_col = "特码生肖" if "特码生肖" in chrono_df.columns else "sp_zodiac"
        sub_seq, full_seq = list(w_df[z_col]), list(chrono_df[z_col])
        posterior_expectations, omission_zscores = {}, {}

        for z in ZodiacCalendarEngine.ZODIAC_ORDER:
            prior_p = len(z_to_nums.get(z, [])) / 49.0
            a0, b0 = prior_weight * prior_p, prior_weight * (1.0 - prior_p)
            posterior_expectations[z] = (a0 + sub_seq.count(z)) / (a0 + b0 + w_len)
            omissions, cur_om = [], 0
            for item in full_seq:
                if item == z:
                    if cur_om > 0: omissions.append(cur_om)
                    cur_om = 0
                else: cur_om += 1
            mean_om = np.mean(omissions) if omissions else 11.0
            std_om = np.std(omissions) if len(omissions) > 1 and np.std(omissions) > 0 else 3.0
            omission_zscores[z] = (cur_om - mean_om) / std_om

        sorted_post = sorted(posterior_expectations.items(), key=lambda x: x[1], reverse=True)
        total_mass = sum(posterior_expectations.values())
        mci = sum(x[1] for x in sorted_post[:3]) / total_mass if total_mass > 0 else 0.25
        max_cold_z, max_zscore = max(omission_zscores.items(), key=lambda x: x[1])

        if mci >= 0.36 and max_zscore < 2.2:
            return {"regime": "MOMENTUM_ATTACK", "desc": f"动量聚集态 (MCI={mci:.1%})", "mci": mci, "max_zscore": max_zscore, "picks": [x[0] for x in sorted_post[:6]], "bet_multiplier": 1.0}
        sorted_cold = sorted(omission_zscores.items(), key=lambda x: x[1], reverse=True)
        picks = [sorted_cold[0][0], sorted_cold[1][0], sorted_cold[2][0]]
        for z, _ in sorted_post:
            if z not in picks and len(picks) < 6: picks.append(z)
        return {"regime": "COLD_DEFENSE", "desc": f"极冷均值回归 ({max_cold_z} Z={max_zscore:.2f})", "mci": mci, "max_zscore": max_zscore, "picks": picks, "bet_multiplier": 0.5}


class AdvancedSarmaEngine:
    @staticmethod
    def arma_score(seq, zodiac, lambda_factor=0.92):
        if len(seq) < 10: return 0.5
        bin_seq = [1 if z == zodiac else 0 for z in seq]
        s1 = s2 = s3 = w = 0.0
        for i in range(2, len(bin_seq)):
            decay = lambda_factor ** (len(bin_seq) - 1 - i)
            s1 += bin_seq[i - 1] * decay; s2 += bin_seq[i - 2] * decay; s3 += bin_seq[i - 3] * decay; w += decay
        if w == 0: return 0.5
        return max(0.0, min(1.0, 0.5 * (s1/w) * bin_seq[-1] + 0.3 * (s2/w) * bin_seq[-2] + 0.2 * (s3/w) * bin_seq[-3]))

    @staticmethod
    def bayes_score(seq, zodiac, z_map):
        prior = z_map.get(zodiac, 4) / 49.0
        w30 = seq[-30:] if len(seq) >= 30 else seq
        post = (prior * 10.0 + w30.count(zodiac)) / (10.0 + len(w30))
        return max(0.0, min(1.0, post / (prior + 0.1)))

    @staticmethod
    def momentum_score(seq, zodiac, z_map, lambda_factor=0.92):
        if len(seq) < 5: return 0.5
        base = z_map.get(zodiac, 4) / 49.0
        ewma = base
        for z in seq:
            ewma = lambda_factor * ewma + (1.0 - lambda_factor) * (1.0 if z == zodiac else 0.0)
        return max(0.0, min(1.0, ewma / (base + 0.01)))

    @staticmethod
    def extreme_score(seq, zodiac):
        if len(seq) < 15: return 0.5
        omissions, cur = [], 0
        for z in seq:
            if z == zodiac:
                if cur > 0: omissions.append(cur)
                cur = 0
            else: cur += 1
        if cur > 0: omissions.append(cur)
        if len(omissions) < 2: return 0.5
        z_val = (cur - np.mean(omissions)) / (np.std(omissions) or 1.0)
        return 1.0 / (1.0 + np.exp(-z_val * 0.8))

    @classmethod
    def get_sarma_scores(cls, seq, z_map):
        return {z: cls.arma_score(seq, z)*0.3 + cls.bayes_score(seq, z, z_map)*0.25 + cls.momentum_score(seq, z, z_map)*0.25 + cls.extreme_score(seq, z)*0.2 for z in ZodiacCalendarEngine.ZODIAC_ORDER}


class AnalyticsEngine:
    @staticmethod
    def ensure_chrono(df):
        if df is None or df.empty: return df
        if "期数" in df.columns and len(df) > 1 and df.iloc[0]["期数"] > df.iloc[-1]["期数"]:
            return df.iloc[::-1].reset_index(drop=True)
        return df.copy().reset_index(drop=True)

    @staticmethod
    def get_metrics(df, pos_col="特码"):
        if df is None or len(df) == 0: return pd.DataFrame()
        head_z = ZodiacCalendarEngine.get_zodiac_by_date(df.iloc[0].get("开奖时间", ""))
        _, z_to_nums = ZodiacCalendarEngine.build_zodiac_mapping(head_z)
        z_col = "特码生肖" if pos_col == "特码" else f"{pos_col}肖"
        series_zodiac = list(df[z_col]) if z_col in df.columns else [num_to_zodiac(val) for val in df[pos_col]]
        metrics = []
        for z in ZodiacCalendarEngine.ZODIAC_ORDER:
            count, cur_om, omissions = 0, 0, []
            for item in series_zodiac:
                if item == z: count += 1; omissions.append(cur_om); cur_om = 0
                else: cur_om += 1
            avg_om = np.mean(omissions) if omissions else len(df)
            st = "长冷/警惕" if cur_om >= avg_om * 1.8 else ("高热动量" if cur_om <= 1 and count >= (len(df)/12)*1.1 else "温态平稳")
            metrics.append({"生肖": z, "包含码数": len(z_to_nums.get(z, [])), "出现次数": count, "当前遗漏": cur_om, "平均遗漏": round(avg_om, 1), "状态": st})
        return pd.DataFrame(metrics).sort_values(by="当前遗漏", ascending=True)

    @staticmethod
    def get_half_wave_metrics(df):
        if df is None or len(df) == 0 or "特码" not in df.columns: return pd.DataFrame()
        series_hw = [LottoAttrClassifier.get_half_wave(v) for v in df["特码"]]
        metrics = []
        for hw in ["红单", "红双", "蓝单", "蓝双", "绿单", "绿双"]:
            cnt, cur_om, omissions = 0, 0, []
            for item in series_hw:
                if item == hw: cnt += 1; omissions.append(cur_om); cur_om = 0
                else: cur_om += 1
            metrics.append({"半波": hw, "开出次数": cnt, "当前遗漏": cur_om, "平均遗漏": round(np.mean(omissions) if omissions else len(df), 1)})
        return pd.DataFrame(metrics).sort_values(by="当前遗漏", ascending=True)

    @staticmethod
    def get_bs_oe_metrics(df):
        if df is None or len(df) == 0 or "特码" not in df.columns: return pd.DataFrame()
        series_bsoe = [LottoAttrClassifier.get_bs_oe(v) for v in df["特码"]]
        metrics = []
        for b in ["大单", "大双", "小单", "小双"]:
            cnt, cur_om, omissions = 0, 0, []
            for item in series_bsoe:
                if item == b: cnt += 1; omissions.append(cur_om); cur_om = 0
                else: cur_om += 1
            metrics.append({"两面形态": b, "开出次数": cnt, "当前遗漏": cur_om, "平均遗漏": round(np.mean(omissions) if omissions else len(df), 1)})
        return pd.DataFrame(metrics).sort_values(by="当前遗漏", ascending=True)

    @staticmethod
    def predict_smart_six(chrono_df, z_map, count=6, lock_head=True, pos_col="特码"):
        head_z = ZodiacCalendarEngine.get_zodiac_by_date(chrono_df.iloc[-1].get("开奖时间", "") if not chrono_df.empty else "")
        z_col = "特码生肖" if pos_col == "特码" else f"{pos_col}肖"
        seq = list(chrono_df[z_col]) if z_col in chrono_df.columns else [num_to_zodiac(val) for val in chrono_df[pos_col]]
        if not seq:
            return ([head_z] + [z for z in ZodiacCalendarEngine.ZODIAC_ORDER if z != head_z][:count-1]) if lock_head else ZodiacCalendarEngine.ZODIAC_ORDER[:count]
        scores = {}
        for z in ZodiacCalendarEngine.ZODIAC_ORDER:
            om = 0
            for item in reversed(seq):
                if item == z: break
                om += 1
            exp = len(seq) * (z_map.get(z, 4) / 49.0)
            scores[z] = (om * 1.5) - ((seq.count(z) - exp) / (np.sqrt(exp) if exp > 0 else 1.0) * 2.0)
        sorted_z = [x[0] for x in sorted(scores.items(), key=lambda x: x[1], reverse=True)]
        if lock_head:
            return [head_z] + [z for z in sorted_z if z != head_z][:count-1]
        return sorted_z[:count]

    @staticmethod
    def run_prediction(df, algo_idx=1, count=6, lock_head=True, pos_col="特码"):
        if df is None or len(df) == 0: return []
        chrono_df = AnalyticsEngine.ensure_chrono(df)
        head_z = ZodiacCalendarEngine.get_zodiac_by_date(chrono_df.iloc[-1].get("开奖时间", ""))
        _, z_to_nums = ZodiacCalendarEngine.build_zodiac_mapping(head_z)
        z_map = {z: len(nums) for z, nums in z_to_nums.items()}
        z_col = "特码生肖" if pos_col == "特码" else f"{pos_col}肖"
        seq = list(chrono_df[z_col]) if z_col in chrono_df.columns else [num_to_zodiac(val) for val in chrono_df[pos_col]]
        last_z = seq[-1] if seq else head_z

        if algo_idx == 1:
            return AnalyticsEngine.predict_smart_six(chrono_df, z_map, count, lock_head, pos_col)
        scores = {z: 0.0 for z in ZodiacCalendarEngine.ZODIAC_ORDER}
        if algo_idx == 2:
            for i in range(len(seq) - 1):
                if seq[i] == last_z: scores[seq[i + 1]] += 6.0
        elif algo_idx == 3:
            scores = AdvancedSarmaEngine.get_sarma_scores(seq, z_map)
        elif algo_idx == 4:
            mk = {z: 0 for z in ZodiacCalendarEngine.ZODIAC_ORDER}
            for i in range(len(seq) - 1):
                if seq[i] == last_z: mk[seq[i + 1]] += 1
            sarma = AdvancedSarmaEngine.get_sarma_scores(seq, z_map)
            six = AnalyticsEngine.predict_smart_six(chrono_df, z_map, 6, False, pos_col)
            for z, _ in sorted(mk.items(), key=lambda x: x[1], reverse=True)[:6]: scores[z] += 1.4
            for z, _ in sorted(sarma.items(), key=lambda x: x[1], reverse=True)[:6]: scores[z] += 1.3
            for z in six: scores[z] += 1.5
        sorted_z = [x[0] for x in sorted(scores.items(), key=lambda x: x[1], reverse=True)]
        if lock_head:
            return [head_z] + [z for z in sorted_z if z != head_z][:count-1]
        return sorted_z[:count]

    @staticmethod
    def compute_adaptive_bets(base_bet, actual_codes_count, stages=3, odds=48.0, mode="断缆对冲"):
        bets, cum_cost = [], 0.0
        odds = float(odds) if odds > 0 else 48.0
        for s in range(1, stages + 1):
            if "断缆对冲" in mode:
                target_profit = 600.0 * (base_bet / 10.0) if base_bet > 0 else 600.0
                denom = odds - actual_codes_count
                b = max(1.0, float(np.ceil((target_profit + cum_cost) / denom))) if denom > 0 else float(base_bet * (2 ** (s - 1)))
            elif s == 1: b = float(base_bet)
            elif s == 2: b = float(base_bet * 2.0)
            elif "防守" in mode or "微损" in mode:
                denom = odds - actual_codes_count
                b = max(1.0, float(np.ceil((cum_cost / denom) * 1.02))) if denom > 0 else float(base_bet * 4.0)
            elif "固定收益" in mode: b = float(base_bet * (4.5 if s == 3 else 10.0))
            else: b = float(base_bet * (2 ** (s - 1)))
            bets.append(b); cum_cost += b * actual_codes_count
        return bets

    @staticmethod
    def simulate_walk_forward_backtest(raw_df, span_limit, algo_idx, mode_text, lock_head, use_circuit_breaker, odds=48.0):
        odds = float(odds) if odds > 0 else 48.0
        default_codes = 25 if lock_head else 24
        default_bets = AnalyticsEngine.compute_adaptive_bets(10.0, default_codes, 3, odds, mode_text)
        if raw_df is None or len(raw_df) < 5:
            return {"rounds": 0, "win_rounds": 0, "loss_rounds": 0, "consec_bust": 0, "turnover": 0.0, "pnl": 0.0, "bets": default_bets, "codes_in_round": default_codes, "details": [], "all_details": [], "pending_steps": 0, "pending_round": None}

        full_chrono_df = AnalyticsEngine.ensure_chrono(raw_df)
        total_len = len(full_chrono_df)
        min_allowed_period = int(raw_df.iloc[0]["期数"]) - span_limit
        all_details, in_cooldown, pending_round = [], False, None
        codes_count, bets = default_codes, default_bets
        i, round_idx = 5, 1

        while i < total_len:
            train_data = full_chrono_df.iloc[:i]
            head_z = ZodiacCalendarEngine.get_zodiac_by_date(str(train_data.iloc[-1].get("开奖时间", "")))
            _, z_to_nums = ZodiacCalendarEngine.build_zodiac_mapping(head_z)
            regime_info = BayesianRegimeEngine.compute_regime(train_data, head_z)

            if regime_info["regime"] == "COLD_DEFENSE" and use_circuit_breaker:
                picks, mult = regime_info["picks"], regime_info["bet_multiplier"]
            else:
                picks, mult = AnalyticsEngine.run_prediction(train_data, algo_idx, 6, lock_head, "特码"), 1.0

            picks_str = "-".join(picks)
            round_codes = set(n for z in picks for n in z_to_nums.get(z, []))
            codes_count = len(round_codes)
            bets = AnalyticsEngine.compute_adaptive_bets(10.0 * mult, codes_count, 3, odds, mode_text)

            r_cost, won, hit_step, last_code, last_z, steps_run = 0.0, False, 0, 0, "", 0
            for s in range(min(3, total_len - i)):
                steps_run += 1
                row_cur = full_chrono_df.iloc[i + s]
                act_code = int(row_cur["特码"])
                act_z = row_cur["特码生肖"] or num_to_zodiac(act_code, str(row_cur.get("开奖时间", "")))
                r_cost += bets[s] * codes_count
                if act_z in picks:
                    r_pnl = bets[s] * odds - r_cost
                    won, hit_step, last_code, last_z = True, s + 1, act_code, act_z
                    break

            if won:
                i += hit_step; settle_p = int(full_chrono_df.iloc[i - 1]["期数"]); status_txt = f"第 {hit_step} 期命中"
            elif steps_run == 3:
                r_pnl = -r_cost; last_code = int(full_chrono_df.iloc[i + 2]["特码"])
                last_z = num_to_zodiac(last_code, str(full_chrono_df.iloc[i + 2].get("开奖时间", "")))
                i += 3; settle_p = int(full_chrono_df.iloc[i - 1]["期数"]); status_txt = "3期断缆"
            else:
                if not in_cooldown: pending_round = {"round_title": f"第 {round_idx} 轮", "picks_str": picks_str, "steps_done": steps_run, "cost": r_cost}
                break

            if in_cooldown:
                all_details.append({"round_title": "虚拟试探", "period_display": f"{settle_p}期", "settle_period": settle_p, "picks_str": picks_str, "hit_code": last_code, "hit_z": last_z, "status_txt": "虚拟命中(解封)" if won else "虚拟断缆", "cost": 0.0, "pnl": 0.0, "is_cooldown": True, "won": won})
                if won: in_cooldown = False
                continue

            all_details.append({"round_title": f"第 {round_idx} 轮", "period_display": f"{settle_p}期", "settle_period": settle_p, "picks_str": picks_str, "hit_code": last_code, "hit_z": last_z, "status_txt": status_txt, "cost": r_cost, "pnl": r_pnl, "is_cooldown": False, "won": won})
            if not won and use_circuit_breaker and regime_info["regime"] == "COLD_DEFENSE": in_cooldown = True
            round_idx += 1

        filtered = [d for d in all_details if d.get("settle_period", 0) > min_allowed_period] or (all_details[-1:] if all_details else [])
        real = [d for d in filtered if not d.get("is_cooldown", False)]
        win_r = sum(1 for d in real if d["won"])
        return {"rounds": len(real), "win_rounds": win_r, "loss_rounds": len(real)-win_r, "consec_bust": 0, "turnover": sum(d["cost"] for d in real), "pnl": sum(d["pnl"] for d in real), "bets": bets, "codes_in_round": codes_count, "details": filtered, "all_details": all_details, "pending_steps": max(0, total_len - i) if not in_cooldown else 0, "pending_round": pending_round}

    @staticmethod
    def get_multi_dim_metrics(df, span_limit=30):
        if df is None or len(df) == 0: return []
        calc_df = df.head(span_limit); actual_span = len(calc_df)
        latest_date = df.iloc[0].get("开奖时间", ""); all_sp = df["特码"].astype(int).tolist()

        all_wx = [LottoAttrClassifier.get_wuxing(n, latest_date) for n in all_sp]
        sub_wx = all_wx[:actual_span]
        best_wx = sorted([{"name": wx, "cnt": sub_wx.count(wx), "om": next((idx for idx, w in enumerate(all_wx) if w == wx), len(all_wx)), "score": next((idx for idx, w in enumerate(all_wx) if w == wx), len(all_wx))*1.5 + (sub_wx.count(wx)/actual_span)*10} for wx in ["金","木","水","火","土"]], key=lambda x: x["score"], reverse=True)[:2]
        wx_names = [x["name"] for x in best_wx]; wx_cnt = sum(x["cnt"] for x in best_wx)

        all_hw = [LottoAttrClassifier.get_half_wave(n) for n in all_sp]
        sub_hw = all_hw[:actual_span]
        best_hw = sorted([{"name": hw, "cnt": sub_hw.count(hw), "om": next((idx for idx, h in enumerate(all_hw) if h == hw), len(all_hw)), "score": next((idx for idx, h in enumerate(all_hw) if h == hw), len(all_hw))*1.6 + (sub_hw.count(hw)/actual_span)*10} for hw in ["红单","红双","蓝单","蓝双","绿单","绿双"]], key=lambda x: x["score"], reverse=True)[:2]
        hw_names = [x["name"] for x in best_hw]; hw_cnt = sum(x["cnt"] for x in best_hw)

        sub_dx = ["大" if n >= 25 else "小" for n in all_sp[:actual_span] if n != 49]
        rec_dx = "大" if sub_dx and sub_dx[0] == "小" else "小"
        sub_ds = ["单" if n % 2 != 0 else "双" for n in all_sp[:actual_span] if n != 49]
        rec_ds = "单" if sub_ds and sub_ds[0] == "双" else "双"

        return [
            {"dim": "五行轮转", "val": f"【{','.join(wx_names)}】", "cnt": f"{wx_cnt}次", "om": f"{min(x['om'] for x in best_wx)}期", "rate": f"{(wx_cnt/actual_span)*100:.1f}%", "raw_type": "五行", "raw_vals": wx_names},
            {"dim": "精选半波", "val": f"【{','.join(hw_names)}】", "cnt": f"{hw_cnt}次", "om": f"{min(x['om'] for x in best_hw)}期", "rate": f"{(hw_cnt/actual_span)*100:.1f}%", "raw_type": "半波", "raw_vals": hw_names},
            {"dim": "两面:大小", "val": f"【{rec_dx}】", "cnt": f"{sub_dx.count(rec_dx)}次", "om": "0期", "rate": f"{(sub_dx.count(rec_dx)/max(1,len(sub_dx)))*100:.1f}%", "raw_type": "大小", "raw_vals": [rec_dx]},
            {"dim": "两面:单双", "val": f"【{rec_ds}】", "cnt": f"{sub_ds.count(rec_ds)}次", "om": "0期", "rate": f"{(sub_ds.count(rec_ds)/max(1,len(sub_ds)))*100:.1f}%", "raw_type": "单双", "raw_vals": [rec_ds]}
        ]


# ==========================================
# 二、 平码系统核心引擎 (位运算高速版)
# ==========================================
class ZodiacComboEngine:
    _COMBO_CACHE = {}

    @classmethod
    def get_combos_with_masks(cls, combo_size):
        if combo_size not in cls._COMBO_CACHE:
            z_bit = ZodiacCalendarEngine.ZODIAC_TO_BIT
            cls._COMBO_CACHE[combo_size] = [(combo, sum(z_bit[z] for z in combo)) for combo in itertools.combinations(ZodiacCalendarEngine.ZODIAC_ORDER, combo_size)]
        return cls._COMBO_CACHE[combo_size]

    @staticmethod
    def ensure_chrono(df):
        if df is None or df.empty: return df
        if "期数" in df.columns and len(df) > 1 and df.iloc[0]["期数"] > df.iloc[-1]["期数"]:
            return df.iloc[::-1].reset_index(drop=True)
        return df.copy().reset_index(drop=True)

    @staticmethod
    def get_row_all_zodiacs(row):
        d_date = str(row.get("开奖时间", ""))
        z_set = set()
        for col, z_col in [("平一","平一肖"),("平二","平二肖"),("平三","平三肖"),("平四","平四肖"),("平五","平五肖"),("平六","平六肖"),("特码","特码生肖")]:
            z = str(row.get(z_col, "")).strip() or num_to_zodiac(row.get(col, 0), d_date)
            if z in ZodiacCalendarEngine.ZODIAC_ORDER: z_set.add(z)
        return z_set

    @staticmethod
    def sets_to_masks(draw_sets):
        z_bit = ZodiacCalendarEngine.ZODIAC_TO_BIT
        return [sum(z_bit[z] for z in s) for s in draw_sets]

    @staticmethod
    def get_merged_single_zodiac_metrics(df):
        if df is None or len(df) == 0: return pd.DataFrame()
        draw_sets = [ZodiacComboEngine.get_row_all_zodiacs(row) for _, row in ZodiacComboEngine.ensure_chrono(df).iterrows()]
        metrics = []
        for z in ZodiacCalendarEngine.ZODIAC_ORDER:
            hit, cur_om, max_om, omissions = 0, 0, 0, []
            for s in draw_sets:
                if z in s: hit += 1; omissions.append(cur_om); max_om = max(max_om, cur_om); cur_om = 0
                else: cur_om += 1
            max_om = max(max_om, cur_om); avg_om = np.mean(omissions) if omissions else len(draw_sets)
            st = "极冷/警惕" if cur_om >= max(3, avg_om*1.8) else ("高热连出" if cur_om == 0 and hit >= len(draw_sets)*0.48 else "温态平稳")
            metrics.append({"生肖": z, "出现期数": hit, "当前遗漏": cur_om, "平均遗漏": round(avg_om, 1), "最大遗漏": max_om, "冷热评级": st})
        return pd.DataFrame(metrics).sort_values(by=["当前遗漏", "出现期数"], ascending=[False, True]).reset_index(drop=True)

    @staticmethod
    def get_combo_omission_metrics(df, combo_size=2, top_n=30):
        if df is None or len(df) == 0: return pd.DataFrame()
        draw_masks = ZodiacComboEngine.sets_to_masks([ZodiacComboEngine.get_row_all_zodiacs(row) for _, row in ZodiacComboEngine.ensure_chrono(df).iterrows()])
        metrics = []
        for combo, c_mask in ZodiacComboEngine.get_combos_with_masks(combo_size):
            hit, cur_om, max_om, omissions = 0, 0, 0, []
            for d_mask in draw_masks:
                if (d_mask & c_mask) == c_mask: hit += 1; omissions.append(cur_om); max_om = max(max_om, cur_om); cur_om = 0
                else: cur_om += 1
            max_om = max(max_om, cur_om); avg_om = np.mean(omissions) if omissions else len(draw_masks)
            score = (cur_om / (avg_om + 1.0)) * 50.0 + (hit / max(1, len(draw_masks))) * 50.0
            metrics.append({"生肖组合": "-".join(combo), "出现次数": hit, "当前遗漏": cur_om, "平均遗漏": round(avg_om, 1), "最大遗漏": max_om, "综合热度分": round(score, 1)})
        return pd.DataFrame(metrics).sort_values(by=["当前遗漏", "出现次数"], ascending=[False, False]).head(top_n).reset_index(drop=True)

    @staticmethod
    def _predict_by_masks(draw_masks, algo_idx=1, combo_size=2):
        if not draw_masks: return [], 0
        w_short = draw_masks[-12:] if len(draw_masks) >= 12 else draw_masks
        weights_s = [0.85 ** (len(w_short) - 1 - i) for i in range(len(w_short))]
        all_combos = ZodiacComboEngine.get_combos_with_masks(combo_size)
        best_combo, best_mask, best_score = all_combos[0][0], all_combos[0][1], -1.0
        for combo, c_mask in all_combos:
            if algo_idx == 2:
                sc = sum(1 for d in draw_masks[-25:] if (d & c_mask) == c_mask)
            elif algo_idx == 3 and len(draw_masks) >= 6:
                last1 = draw_masks[-1]
                sc = sum((draw_masks[i] & last1).bit_count() for i in range(len(draw_masks)-1) if (draw_masks[i] & last1).bit_count() >= 2 and (draw_masks[i+1] & c_mask) == c_mask)
            else:
                sc = sum(weights_s[i] for i, d in enumerate(w_short) if (d & c_mask) == c_mask)
            if sc > best_score: best_score, best_combo, best_mask = sc, combo, c_mask
        return list(best_combo), best_mask

    @staticmethod
    def predict_zodiac_combos(df, algo_idx=1, combo_size=2, dan_zodiac=None, tuo_count=2):
        if df is None or len(df) == 0: return [], []
        draw_masks = ZodiacComboEngine.sets_to_masks([ZodiacComboEngine.get_row_all_zodiacs(row) for _, row in ZodiacComboEngine.ensure_chrono(df).iterrows()])
        if dan_zodiac and dan_zodiac in ZodiacCalendarEngine.ZODIAC_ORDER:
            z_bit = ZodiacCalendarEngine.ZODIAC_TO_BIT; dan_bit = z_bit[dan_zodiac]; w12 = draw_masks[-12:]
            scored = sorted([(tz, sum(0.85**(len(w12)-1-i) for i, d in enumerate(w12) if (d & (dan_bit|z_bit[tz])) == (dan_bit|z_bit[tz]))) for tz in ZodiacCalendarEngine.ZODIAC_ORDER if tz != dan_zodiac], key=lambda x: x[1], reverse=True)
            tuo = [x[0] for x in scored[:max(1, tuo_count)]]
            return [dan_zodiac] + tuo, [[dan_zodiac, tz] for tz in tuo]
        picks, _ = ZodiacComboEngine._predict_by_masks(draw_masks, algo_idx, combo_size)
        return picks, [picks]

    @staticmethod
    def compute_adaptive_bets(base_bet, combo_count=1, stages=3, odds=12.0, mode="断缆对冲模式"):
        bets, cum_cost = [], 0.0; odds = float(odds) if odds > 0 else 12.0; combo_count = max(1, int(combo_count))
        for s in range(1, stages + 1):
            if "断缆对冲" in mode:
                denom = odds - combo_count
                b = max(1.0, float(np.ceil((600.0*(base_bet/10.0) + cum_cost) / denom))) if denom > 0 else float(base_bet * (2**(s-1)))
            elif s == 1: b = float(base_bet)
            elif s == 2: b = float(base_bet * 2.0)
            else: b = float(base_bet * (2**(s-1)))
            bets.append(b); cum_cost += b * combo_count
        return bets

    @staticmethod
    def simulate_combo_backtest(raw_df, span_limit, algo_idx, combo_size, stages, mode_text, odds=12.0):
        odds = float(odds) if odds > 0 else 12.0
        bets = ZodiacComboEngine.compute_adaptive_bets(10.0, 1, stages, odds, mode_text)
        if raw_df is None or len(raw_df) < 6:
            return {"rounds": 0, "win_rounds": 0, "loss_rounds": 0, "turnover": 0.0, "pnl": 0.0, "bets": bets, "details": []}
        full_chrono = ZodiacComboEngine.ensure_chrono(raw_df)
        draw_sets = [ZodiacComboEngine.get_row_all_zodiacs(row) for _, row in full_chrono.iterrows()]
        draw_masks = ZodiacComboEngine.sets_to_masks(draw_sets)
        periods = [int(row["期数"]) for _, row in full_chrono.iterrows()]
        min_p = int(raw_df.iloc[0]["期数"]) - span_limit
        all_details, i, r_idx = [], 5, 1
        while i < len(full_chrono):
            picks, p_mask = ZodiacComboEngine._predict_by_masks(draw_masks[:i], algo_idx, combo_size)
            r_cost, won, hit_s, last_z = 0.0, False, 0, ""
            can_run = min(stages, len(full_chrono) - i)
            for s in range(can_run):
                last_z = "-".join(sorted(list(draw_sets[i+s]))); r_cost += bets[s]
                if (draw_masks[i+s] & p_mask) == p_mask:
                    r_pnl = bets[s]*odds - r_cost; won, hit_s = True, s+1; break
            if won: i += hit_s; settle_p = periods[i-1]; st = f"第{hit_s}期中"
            elif can_run == stages: r_pnl = -r_cost; i += stages; settle_p = periods[i-1]; st = f"{stages}期断缆"
            else: break
            all_details.append({"round_title": f"第{r_idx}轮", "period_display": f"{settle_p}期", "settle_period": settle_p, "picks_str": "-".join(picks), "draw_z_str": last_z, "status_txt": st, "cost": r_cost, "pnl": r_pnl, "won": won})
            r_idx += 1
        filt = [d for d in all_details if d["settle_period"] > min_p] or (all_details[-1:] if all_details else [])
        win_r = sum(1 for d in filt if d["won"])
        return {"rounds": len(filt), "win_rounds": win_r, "loss_rounds": len(filt)-win_r, "turnover": sum(d["cost"] for d in filt), "pnl": sum(d["pnl"] for d in filt), "bets": bets, "details": filt}
