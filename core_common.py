import os
import re
import json
import sqlite3
import urllib3
import pandas as pd
from datetime import datetime, date
from bs4 import BeautifulSoup

urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)
import requests


def get_db_path():
    base_dir = os.environ.get("FLET_APP_STORAGE_DATA", ".")
    return os.path.join(base_dir, "lotto_history.db")


class ZodiacCalendarEngine:
    ZODIAC_ORDER = ["鼠", "牛", "虎", "兔", "龙", "蛇", "马", "羊", "猴", "鸡", "狗", "猪"]
    ZODIAC_TO_BIT = {z: (1 << i) for i, z in enumerate(ZODIAC_ORDER)}
    LUNAR_NEW_YEAR_DATES = {
        2024: date(2024, 2, 10), 2025: date(2025, 1, 29),
        2026: date(2026, 2, 17), 2027: date(2027, 2, 6), 2028: date(2028, 1, 26),
    }
    YEAR_HEAD_ZODIAC = {2024: "龙", 2025: "蛇", 2026: "马", 2027: "羊", 2028: "猴"}

    @classmethod
    def get_zodiac_by_date(cls, draw_date_str):
        if not draw_date_str:
            return cls.YEAR_HEAD_ZODIAC.get(datetime.now().year, "马")
        try:
            d = datetime.strptime(str(draw_date_str).strip()[:10], "%Y-%m-%d").date()
            y = d.year
            lunar_new_year = cls.LUNAR_NEW_YEAR_DATES.get(y, date(y, 2, 10))
            if d < lunar_new_year:
                return cls.YEAR_HEAD_ZODIAC.get(y - 1, "蛇")
            return cls.YEAR_HEAD_ZODIAC.get(y, "马")
        except Exception:
            return cls.YEAR_HEAD_ZODIAC.get(datetime.now().year, "马")

    @classmethod
    def build_zodiac_mapping(cls, head_zodiac="马"):
        if head_zodiac not in cls.ZODIAC_ORDER:
            head_zodiac = "马"
        start_idx = cls.ZODIAC_ORDER.index(head_zodiac)
        num_to_z_map = {}
        z_to_nums_map = {z: [] for z in cls.ZODIAC_ORDER}
        for num in range(1, 50):
            z_idx = (start_idx - (num - 1)) % 12
            z_name = cls.ZODIAC_ORDER[z_idx]
            num_to_z_map[num] = z_name
            z_to_nums_map[z_name].append(num)
        return num_to_z_map, z_to_nums_map


def num_to_zodiac(num, draw_date=""):
    try:
        num = int(num)
        head_z = ZodiacCalendarEngine.get_zodiac_by_date(draw_date)
        num_map, _ = ZodiacCalendarEngine.build_zodiac_mapping(head_z)
        return num_map.get(num, "未知")
    except Exception:
        return "未知"


class LottoAttrClassifier:
    RED_BALLS = {1, 2, 7, 8, 12, 13, 18, 19, 23, 24, 29, 30, 34, 35, 40, 45, 46}
    BLUE_BALLS = {3, 4, 9, 10, 14, 15, 20, 25, 26, 31, 32, 36, 37, 41, 42, 47, 48}
    GREEN_BALLS = {5, 6, 11, 16, 17, 21, 22, 27, 28, 33, 38, 39, 43, 44, 49}
    WU_XING_YEARLY = {
        2025: {"金": [1,2,15,16,23,24,31,32,45,46], "木": [5,6,13,14,27,28,35,36,43,44], "水": [11,12,19,20,33,34,41,42], "火": [7,8,21,22,29,30,37,38], "土": [3,4,9,10,17,18,25,26,39,40,47,48,49]},
        2026: {"金": [2,3,16,17,24,25,32,33,46,47], "木": [6,7,14,15,28,29,36,37,44,45], "水": [12,13,20,21,34,35,42,43], "火": [8,9,22,23,30,31,38,39], "土": [1,10,11,18,19,26,27,40,41,48,49]},
        2027: {"金": [3,4,17,18,25,26,33,34,47,48], "木": [7,8,15,16,29,30,37,38,45,46], "水": [13,14,21,22,35,36,43,44], "火": [9,10,23,24,31,32,39,40], "土": [1,2,11,12,19,20,27,28,41,42,49]}
    }

    @classmethod
    def get_color(cls, num):
        try:
            n = int(num)
            if n in cls.RED_BALLS: return "红波"
            if n in cls.BLUE_BALLS: return "蓝波"
            if n in cls.GREEN_BALLS: return "绿波"
        except Exception:
            pass
        return "未知"

    @classmethod
    def get_color_hex(cls, num):
        return {"红波": "#EF4444", "蓝波": "#3B82F6", "绿波": "#10B981"}.get(cls.get_color(num), "#9CA3AF")

    @classmethod
    def get_wuxing(cls, num, draw_date_str=""):
        try:
            n = int(num)
            head_z = ZodiacCalendarEngine.get_zodiac_by_date(draw_date_str)
            y = 2026 if head_z == "马" else (2025 if head_z == "蛇" else 2027)
            for element, nums in cls.WU_XING_YEARLY.get(y, cls.WU_XING_YEARLY[2026]).items():
                if n in nums: return element
        except Exception:
            pass
        return "未知"

    @classmethod
    def get_half_wave(cls, num):
        c = cls.get_color(num)
        if c == "未知": return "未知"
        return f"{c[0]}{'单' if int(num) % 2 != 0 else '双'}"

    @classmethod
    def get_bs_oe(cls, num):
        try:
            n = int(num)
            if n == 49: return "和局(49)"
            return f"{'大' if n >= 25 else '小'}{'单' if n % 2 != 0 else '双'}"
        except Exception:
            return "未知"


class LottoDatabase:
    @classmethod
    def init_db(cls):
        conn = sqlite3.connect(get_db_path())
        cursor = conn.cursor()
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS lottery_records (
                lottery_type TEXT, year TEXT, period INTEGER, period_display TEXT,
                p1 INTEGER, p1_zodiac TEXT, p2 INTEGER, p2_zodiac TEXT,
                p3 INTEGER, p3_zodiac TEXT, p4 INTEGER, p4_zodiac TEXT,
                p5 INTEGER, p5_zodiac TEXT, p6 INTEGER, p6_zodiac TEXT,
                sp INTEGER, sp_zodiac TEXT, draw_date TEXT,
                PRIMARY KEY (lottery_type, period)
            )
        """)
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS live_betting_records (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                system_type TEXT DEFAULT 'special',
                lottery_type TEXT, task_name TEXT, start_period INTEGER,
                target_type TEXT, target_values TEXT, target_codes TEXT,
                stages INTEGER, current_step INTEGER, base_bet REAL,
                plan_mode TEXT, step_bets TEXT, status TEXT,
                accum_cost REAL, total_payout REAL, net_pnl REAL,
                hit_period INTEGER, create_time TEXT, is_archived INTEGER DEFAULT 0
            )
        """)
        cursor.execute("CREATE TABLE IF NOT EXISTS sys_config (key TEXT PRIMARY KEY, value TEXT)")
        conn.commit()
        conn.close()

    @classmethod
    def get_config(cls, key, default=""):
        conn = sqlite3.connect(get_db_path())
        cursor = conn.cursor()
        cursor.execute("SELECT value FROM sys_config WHERE key = ?", (key,))
        row = cursor.fetchone()
        conn.close()
        return row[0] if row else default

    @classmethod
    def set_config(cls, key, value):
        conn = sqlite3.connect(get_db_path())
        cursor = conn.cursor()
        cursor.execute("INSERT OR REPLACE INTO sys_config (key, value) VALUES (?, ?)", (key, str(value)))
        conn.commit()
        conn.close()

    @classmethod
    def save_records(cls, records):
        if not records: return 0
        conn = sqlite3.connect(get_db_path())
        cursor = conn.cursor()
        for r in records:
            cursor.execute("""
                INSERT OR REPLACE INTO lottery_records (
                    lottery_type, year, period, period_display,
                    p1, p1_zodiac, p2, p2_zodiac, p3, p3_zodiac,
                    p4, p4_zodiac, p5, p5_zodiac, p6, p6_zodiac,
                    sp, sp_zodiac, draw_date
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, (
                r.get("彩种", "am"), str(r.get("年份", "2026")), int(r["期数"]), r["期数显示"],
                r["平一"], r.get("平一肖", ""), r["平二"], r.get("平二肖", ""),
                r["平三"], r.get("平三肖", ""), r["平四"], r.get("平四肖", ""),
                r["平五"], r.get("平五肖", ""), r["平六"], r.get("平六肖", ""),
                r["特码"], r.get("特码生肖", ""), r.get("开奖时间", "")
            ))
        conn.commit()
        conn.close()
        return len(records)

    @classmethod
    def clear_records(cls, lottery_type="am"):
        conn = sqlite3.connect(get_db_path())
        cursor = conn.cursor()
        cursor.execute("DELETE FROM lottery_records WHERE lottery_type = ?", (lottery_type,))
        cnt = cursor.rowcount
        conn.commit()
        conn.close()
        return cnt

    @classmethod
    def get_records(cls, lottery_type="am"):
        conn = sqlite3.connect(get_db_path())
        df = pd.read_sql_query("""
            SELECT period, period_display, p1, p1_zodiac, p2, p2_zodiac,
                   p3, p3_zodiac, p4, p4_zodiac, p5, p5_zodiac,
                   p6, p6_zodiac, sp, sp_zodiac, draw_date
            FROM lottery_records WHERE lottery_type = ? ORDER BY period DESC
        """, conn, params=(lottery_type,))
        conn.close()
        if not df.empty:
            df = df.rename(columns={
                "period": "期数", "period_display": "期数显示",
                "p1": "平一", "p1_zodiac": "平一肖", "p2": "平二", "p2_zodiac": "平二肖",
                "p3": "平三", "p3_zodiac": "平三肖", "p4": "平四", "p4_zodiac": "平四肖",
                "p5": "平五", "p5_zodiac": "平五肖", "p6": "平六", "p6_zodiac": "平六肖",
                "sp": "特码", "sp_zodiac": "特码生肖", "draw_date": "开奖时间"
            })
        return df

    @classmethod
    def add_live_bet(cls, bet_data, system_type="special"):
        conn = sqlite3.connect(get_db_path())
        cursor = conn.cursor()
        cursor.execute("""
            INSERT INTO live_betting_records (
                system_type, lottery_type, task_name, start_period, target_type,
                target_values, target_codes, stages, current_step,
                base_bet, plan_mode, step_bets, status, accum_cost,
                total_payout, net_pnl, hit_period, create_time, is_archived
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0)
        """, (
            system_type,
            bet_data.get("lottery_type", "am"), bet_data.get("task_name", "实盘计划"),
            bet_data.get("start_period", 0), bet_data.get("target_type", "生肖"),
            bet_data.get("target_values", ""), json.dumps(bet_data.get("target_codes", [])),
            bet_data.get("stages", 3), 1, bet_data.get("base_bet", 10.0),
            bet_data.get("plan_mode", "断缆对冲模式"), json.dumps(bet_data.get("step_bets", [])),
            "待确认第 1 期下注", 0.0, 0.0, 0.0, 0, datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        ))
        conn.commit()
        conn.close()

    @classmethod
    def get_live_bets(cls, lottery_type="am", only_active=True, system_type="special"):
        conn = sqlite3.connect(get_db_path())
        if only_active:
            sql = "SELECT * FROM live_betting_records WHERE system_type = ? AND lottery_type = ? AND is_archived = 0 ORDER BY id DESC"
        else:
            sql = "SELECT * FROM live_betting_records WHERE system_type = ? AND lottery_type = ? ORDER BY id DESC"
        df = pd.read_sql_query(sql, conn, params=(system_type, lottery_type))
        conn.close()
        return df

    @classmethod
    def clear_live_bets(cls, lottery_type="am", system_type="special"):
        conn = sqlite3.connect(get_db_path())
        cursor = conn.cursor()
        cursor.execute("DELETE FROM live_betting_records WHERE system_type = ? AND lottery_type = ?", (system_type, lottery_type))
        cnt = cursor.rowcount
        conn.commit()
        conn.close()
        return cnt

    @classmethod
    def update_live_bet(cls, task_id, update_dict):
        conn = sqlite3.connect(get_db_path())
        cursor = conn.cursor()
        set_clauses = [f"{k} = ?" for k in update_dict.keys()]
        cursor.execute(f"UPDATE live_betting_records SET {', '.join(set_clauses)} WHERE id = ?", list(update_dict.values()) + [task_id])
        conn.commit()
        conn.close()

    @classmethod
    def archive_live_bet(cls, task_id):
        conn = sqlite3.connect(get_db_path())
        cursor = conn.cursor()
        cursor.execute("UPDATE live_betting_records SET is_archived = 1 WHERE id = ?", (task_id,))
        conn.commit()
        conn.close()

    @classmethod
    def delete_live_bet(cls, task_id):
        conn = sqlite3.connect(get_db_path())
        cursor = conn.cursor()
        cursor.execute("DELETE FROM live_betting_records WHERE id = ?", (task_id,))
        conn.commit()
        conn.close()


class RealHtmlParser:
    @staticmethod
    def _clean_period(p_str):
        nums = re.findall(r'\d+', p_str)
        if not nums: return None
        return int(nums[-1] if len(nums[-1]) <= 4 else nums[-1][-3:])

    @staticmethod
    def parse_html_source(html_text, source_type="am", year="2026"):
        records = []
        soup = BeautifulSoup(html_text, 'html.parser')
        for li in soup.find_all("li"):
            header_el = li.find(["dt", "div", "span"], class_=re.compile(r'(title|info|period|date|head)', re.I)) or li.find("dt")
            text_context = header_el.get_text() if header_el else li.get_text()
            p_match = re.search(r'(\d+)\s*期', text_context) or re.search(r'第\s*(\d+)', text_context)
            if not p_match: continue
            period_num = RealHtmlParser._clean_period(p_match.group(0))
            if not period_num: continue
            date_match = re.search(r'(\d{4}[\-\/]\d{1,2}[\-\/]\d{1,2})', text_context)
            draw_date = date_match.group(1).replace("/", "-") if date_match else ""

            ball_elements = li.find_all(lambda tag: tag.name in ["div", "span"] and any(
                c in tag.get("class", []) for c in ["ball", "ball-te", "b-ball", "num"]
            ))
            valid_balls = [b for b in ball_elements if "+" not in b.get_text()]
            if len(valid_balls) < 7: continue

            balls_data = []
            for b in valid_balls[:7]:
                num_text = re.search(r'\d+', b.get_text())
                num_val = int(num_text.group(0)) if num_text else None
                z_val = b.get("data-name", "")
                if not z_val:
                    b_tag = b.find(["b", "i", "span", "em"])
                    if b_tag and not b_tag.text.strip().isdigit(): z_val = b_tag.text.strip()
                if num_val is not None:
                    zodiac = z_val if (z_val and z_val in ZodiacCalendarEngine.ZODIAC_ORDER) else num_to_zodiac(num_val, draw_date)
                    balls_data.append((num_val, zodiac))

            if len(balls_data) == 7:
                records.append({
                    "彩种": source_type, "年份": year, "期数": period_num,
                    "期数显示": f"{str(period_num).zfill(3)}期",
                    "平一": balls_data[0][0], "平一肖": balls_data[0][1],
                    "平二": balls_data[1][0], "平二肖": balls_data[1][1],
                    "平三": balls_data[2][0], "平三肖": balls_data[2][1],
                    "平四": balls_data[3][0], "平四肖": balls_data[3][1],
                    "平五": balls_data[4][0], "平五肖": balls_data[4][1],
                    "平六": balls_data[5][0], "平六肖": balls_data[5][1],
                    "特码": balls_data[6][0], "特码生肖": balls_data[6][1],
                    "开奖时间": draw_date
                })
        return records


def sync_lottery_data(source_type="am"):
    url = f"https://2026kj.zkclhb.com:2025/{source_type}.html"
    headers = {
        "User-Agent": "Mozilla/5.0 (Linux; Android 13) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Mobile Safari/537.36",
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        "Accept-Language": "zh-CN,zh;q=0.9",
        "Referer": "https://2026kj.zkclhb.com:2025/"
    }
    try:
        session = requests.Session()
        session.trust_env = False
        resp = session.get(url, headers=headers, timeout=15, verify=False)
        if resp.status_code == 200 and len(resp.text) > 500:
            resp.encoding = resp.apparent_encoding or "utf-8"
            recs = RealHtmlParser.parse_html_source(resp.text, source_type, "2026")
            if recs:
                cnt = LottoDatabase.save_records(recs)
                return True, f"同步成功！更新 {cnt} 期 (最新第 {recs[0]['期数']} 期)"
    except Exception as e:
        return False, f"同步失败: {e}"
    return False, "未能解析到有效开奖数据"
