import datetime
import io
import json
import os
import sqlite3
import zipfile
from xml.sax.saxutils import escape as xml_escape
import flet as ft
from core_common import LottoDatabase, LottoAttrClassifier, ZodiacCalendarEngine, sync_lottery_data


ZODIAC_ORDER = ["鼠", "牛", "虎", "兔", "龙", "蛇", "马", "羊", "猴", "鸡", "狗", "猪"]
POULTRY_ZODIACS = {"牛", "马", "羊", "鸡", "狗", "猪"}  # 家禽
BEAST_ZODIACS = {"鼠", "虎", "兔", "龙", "蛇", "猴"}    # 野兽

_DATA_DIR = os.getenv("FLET_APP_STORAGE_DATA") or os.getcwd()
os.makedirs(_DATA_DIR, exist_ok=True)
DB_PATH = os.path.join(_DATA_DIR, "lotto_ledger.db")

CARD_SHADOW = [
    ft.BoxShadow(spread_radius=0, blur_radius=14, color="#73000000", offset=ft.Offset(0, 6)),
    ft.BoxShadow(spread_radius=0, blur_radius=1, color="#1FFFFFFF", offset=ft.Offset(0, -1)),
]
BTN_SHADOW = [
    ft.BoxShadow(spread_radius=0, blur_radius=6, color="#55000000", offset=ft.Offset(0, 2)),
]


# ==============================================================================
# 1. 开奖数据解析、生肖展开码数与波色球工具
# ==============================================================================
def get_wave_gradient_colors(num: int) -> tuple:
    """返回质感圆球渐变色 (高光浅色, 主色, 阴影深色, 外边框色)"""
    try:
        c = str(LottoAttrClassifier.get_color(int(num)))
    except Exception:
        c = ""
    if "红" in c or "red" in c.lower():
        return ("#F87171", "#DC2626", "#7F1D1D", "#FCA5A5")
    if "蓝" in c or "blue" in c.lower():
        return ("#60A5FA", "#2563EB", "#1E3A8A", "#93C5FD")
    if "绿" in c or "green" in c.lower():
        return ("#34D399", "#059669", "#064E3B", "#6EE7B7")
    return ("#9CA3AF", "#4B5563", "#1F2937", "#D1D5DB")


def make_lotto_ball(num: int, zodiac: str = "", is_special: bool = False, size: int = 31):
    """构建波色质感圆球，球内显示号码，球下方显示生肖文字"""
    if num > 0:
        hi, mid, lo, rim = get_wave_gradient_colors(num)
        num_txt = str(num).zfill(2)
    else:
        hi, mid, lo, rim = "#4B5563", "#374151", "#1F2937", "#6B7280"
        num_txt = "--"

    ball = ft.Container(
        content=ft.Text(
            num_txt,
            size=11 if size <= 34 else 13,
            weight=ft.FontWeight.BOLD,
            color="#FFFFFF",
        ),
        width=size,
        height=size,
        border_radius=size / 2,
        alignment=ft.Alignment(0, 0),
        gradient=ft.LinearGradient(
            begin=ft.Alignment(-0.8, -0.8),
            end=ft.Alignment(0.8, 0.8),
            colors=[hi, mid, lo],
        ),
        border=ft.Border.all(2, "#FBBF24") if is_special else ft.Border.all(1, rim),
        shadow=BTN_SHADOW,
    )
    if not zodiac:
        return ball
    return ft.Column(
        [
            ball,
            ft.Text(
                zodiac,
                size=10,
                weight=ft.FontWeight.BOLD if is_special else ft.FontWeight.NORMAL,
                color="#FBBF24" if is_special else "#CBD5E1",
                text_align=ft.TextAlign.CENTER,
            ),
        ],
        horizontal_alignment=ft.CrossAxisAlignment.CENTER,
        spacing=2,
    )


def get_zodiac_num_map() -> dict:
    try:
        head_z = ZodiacCalendarEngine.get_zodiac_by_date(None)
        mapping = ZodiacCalendarEngine.build_zodiac_mapping(head_z)[1]
        if isinstance(mapping, dict) and mapping:
            return mapping
    except Exception:
        pass
    return {z: [] for z in ZODIAC_ORDER}


def expand_zodiac_codes(zodiacs: list) -> list:
    """将所选生肖展开为唯一排序后的实际号码列表（马年马5码，其余11肖4码）"""
    zmap = get_zodiac_num_map()
    codes = sorted({int(n) for z in zodiacs for n in zmap.get(z, [])})
    return codes


def normalize_date_str(raw: str) -> str:
    txt = str(raw or "").strip().replace("/", "-")
    if not txt:
        return datetime.date.today().strftime("%Y-%m-%d")
    parts = txt[:10].split("-")
    if len(parts) == 3 and all(p.isdigit() for p in parts):
        return f"{parts[0].zfill(4)}-{parts[1].zfill(2)}-{parts[2].zfill(2)}"
    return datetime.date.today().strftime("%Y-%m-%d")


def extract_draw_row(row) -> dict:
    """提取单期开奖记录中的号码、生肖与标准日期"""
    keys = set(row.index) if hasattr(row, "index") else set(row.keys())

    def safe_int(v, default=0):
        try:
            return int(float(v))
        except Exception:
            return default

    period = safe_int(row["期数"], 0) if "期数" in keys else 0
    period_disp = str(row["期数显示"]) if "期数显示" in keys else str(period)
    sp_num = safe_int(row["特码"], 0) if "特码" in keys else 0
    sp_zod = str(row["特码生肖"]).strip() if "特码生肖" in keys else ""

    flat_zod_cols = ["平一肖", "平二肖", "平三肖", "平四肖", "平五肖", "平六肖"]
    flat_zodiacs = [str(row[c]).strip() for c in flat_zod_cols if c in keys and str(row[c]).strip()]

    flat_num_cols = ["平一", "平二", "平三", "平四", "平五", "平六"]
    flat_nums = [safe_int(row[c], 0) for c in flat_num_cols] if all(c in keys for c in flat_num_cols) else []

    raw_date = ""
    for dc in ["开奖时间", "开奖日期", "日期", "draw_date", "date"]:
        if dc in keys and str(row[dc]).strip():
            raw_date = str(row[dc]).strip()
            break

    return {
        "period": period,
        "period_display": period_disp,
        "sp_num": sp_num,
        "sp_zod": sp_zod,
        "flat_nums": [n for n in flat_nums if n > 0],
        "flat_zodiacs": flat_zodiacs,
        "draw_date": normalize_date_str(raw_date),
    }


def evaluate_bet_against_draw(detail: dict, draw: dict) -> tuple:
    """特码系统自动验奖"""
    cat = detail["bet_category"]
    targets = json.loads(detail["targets_json"])
    single_stake = float(detail["single_stake"])
    odds = float(detail["odds"])

    if cat == "number":
        target_ints = {int(x) for x in targets}
        if draw["sp_num"] in target_ints:
            return True, 1, f"中特码 {str(draw['sp_num']).zfill(2)}", round(single_stake * odds, 2)
        return False, 0, f"开特 {str(draw['sp_num']).zfill(2)}", 0.0
    else:
        target_codes = set(expand_zodiac_codes(targets))
        if (draw["sp_num"] in target_codes) or (draw["sp_zod"] and draw["sp_zod"] in targets):
            return True, 1, f"中特肖 {draw['sp_zod']}({str(draw['sp_num']).zfill(2)})", round(single_stake * odds, 2)
        return False, 0, f"开特肖 {draw['sp_zod']}({str(draw['sp_num']).zfill(2)})", 0.0


# ==============================================================================
# 2. Excel (.xlsx) 专业报表导出引擎
# ==============================================================================
def _col_letter(idx_1based: int) -> str:
    res = ""
    n = idx_1based
    while n > 0:
        n, rem = divmod(n - 1, 26)
        res = chr(65 + rem) + res
    return res


def _build_fallback_xlsx_bytes(sheets: list) -> bytes:
    """纯标准库最小化 OpenXML (.xlsx) 生成器（无外部依赖兜底）"""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        sheet_overrides = "\n".join(
            f'<Override PartName="/xl/worksheets/sheet{i}.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
            for i in range(1, len(sheets) + 1)
        )
        zf.writestr(
            "[Content_Types].xml",
            f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            f'<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
            f'<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
            f'<Default Extension="xml" ContentType="application/xml"/>'
            f'<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
            f'{sheet_overrides}'
            f'</Types>',
        )
        zf.writestr(
            "_rels/.rels",
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/>'
            '</Relationships>',
        )
        sheets_xml = "\n".join(
            f'<sheet name="{xml_escape(name[:31])}" sheetId="{i}" r:id="rId{i}"/>'
            for i, (name, _) in enumerate(sheets, 1)
        )
        zf.writestr(
            "xl/workbook.xml",
            f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            f'<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
            f'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
            f'<sheets>{sheets_xml}</sheets></workbook>',
        )
        rels_xml = "\n".join(
            f'<Relationship Id="rId{i}" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet{i}.xml"/>'
            for i in range(1, len(sheets) + 1)
        )
        zf.writestr(
            "xl/_rels/workbook.xml.rels",
            f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            f'<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">{rels_xml}</Relationships>',
        )
        for s_idx, (_, rows) in enumerate(sheets, 1):
            row_nodes = []
            for r_i, row in enumerate(rows, 1):
                cells = []
                for c_i, val in enumerate(row, 1):
                    ref = f"{_col_letter(c_i)}{r_i}"
                    if isinstance(val, (int, float)) and not isinstance(val, bool):
                        cells.append(f'<c r="{ref}" t="n"><v>{val}</v></c>')
                    else:
                        txt = xml_escape("" if val is None else str(val))
                        cells.append(f'<c r="{ref}" t="inlineStr"><is><t>{txt}</t></is></c>')
                row_nodes.append(f'<row r="{r_i}">{"".join(cells)}</row>')
            zf.writestr(
                f"xl/worksheets/sheet{s_idx}.xml",
                f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                f'<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
                f'<sheetData>{"".join(row_nodes)}</sheetData></worksheet>',
            )
    return buf.getvalue()


def build_bet_details_excel_bytes(
    details: list,
    cust_agg: dict,
    cal_map: dict,
    board_month: str,
    scope_label: str,
    cust_label: str,
) -> bytes:
    """构建带 3 个工作表（投注明细、客户周期汇总、月历汇总）的 .xlsx 字节流"""
    now_str = datetime.datetime.now().strftime("%Y-%m-%d %H:%M")
    status_zh = {"pending": "待开奖", "won": "已中奖", "lost": "未中奖"}

    detail_headers = [
        "流水号", "任务号", "追号期次", "客户名称", "彩种", "玩法类型",
        "投注目标", "展开码数", "目标期数", "单码基准(元)", "投注倍率",
        "单码实投(元)", "当期总投入(元)", "赔率", "结算状态", "开奖核对",
        "派彩金额(元)", "客户净盈亏(元)", "记账日期", "下单时间", "结算时间",
    ]
    detail_rows = []
    tot_stake_settled = 0.0
    tot_stake_all = 0.0
    tot_payout = 0.0
    tot_net = 0.0

    for d in details:
        lot_zh = "澳门彩" if d["lottery_type"] == "am" else "香港彩"
        cat_zh = "特肖包码" if d["bet_category"] == "zodiac" else "特码直选"
        try:
            t_str = ",".join(str(x) for x in json.loads(d["targets_json"]))
        except Exception:
            t_str = str(d["targets_json"])
        st_zh = status_zh.get(d["status"], d["status"])
        stake = round(float(d["total_stake"]), 2)
        payout = round(float(d["payout"]), 2)
        net = round(float(d["net_pnl"]), 2) if d["status"] != "pending" else 0.0
        tot_stake_all += stake
        if d["status"] != "pending":
            tot_stake_settled += stake
            tot_payout += payout
            tot_net += net

        detail_rows.append([
            f"#{d['task_id']}-S{d['stage_no']}",
            int(d["task_id"]),
            f"第{d['stage_no']}期",
            d["customer_name"],
            lot_zh,
            cat_zh,
            t_str,
            int(d["unit_count"]),
            int(d["target_period"]),
            round(float(d["base_amount"]), 2),
            round(float(d["multiplier"]), 2),
            round(float(d["single_stake"]), 2),
            stake,
            round(float(d["odds"]), 2),
            st_zh,
            d["hit_detail"] or "—",
            payout,
            net if d["status"] != "pending" else 0.0,
            normalize_date_str(d["draw_date"] or d["created_at"]),
            d["created_at"],
            d["settled_at"] or "—",
        ])

    cust_headers = ["客户名称", "总单数", "已结单数", "胜出单数", "胜率(%)", "已结总投入(元)", "总派彩(元)", "客户净盈亏(元)", "在途挂单(元)"]
    cust_rows = []
    for cn, ca in sorted(cust_agg.items(), key=lambda x: x[1]["payout"] - x[1]["stake"], reverse=True):
        c_net = round(ca["payout"] - ca["stake"], 2)
        wr = round((ca["won"] / ca["settled"] * 100) if ca["settled"] else 0.0, 1)
        cust_rows.append([
            cn, ca["cnt"], ca["settled"], ca["won"], wr,
            round(ca["stake"], 2), round(ca["payout"], 2), c_net, round(ca["pending"], 2),
        ])

    cal_headers = ["日期", "注单数", "已结投入(元)", "派彩(元)", "当日净盈亏(元)", "在途挂单(元)"]
    cal_rows = []
    for dt_k in sorted(cal_map.keys(), reverse=True):
        cm = cal_map[dt_k]
        d_net = round(cm["payout"] - cm["stake"], 2)
        cal_rows.append([dt_k, cm["cnt"], round(cm["stake"], 2), round(cm["payout"], 2), d_net, round(cm["pending"], 2)])

    try:
        import openpyxl
        from openpyxl.styles import Alignment, Border, Font, PatternFill, Side

        wb = openpyxl.Workbook()
        thin = Side(style="thin", color="CBD5E1")
        cell_border = Border(left=thin, right=thin, top=thin, bottom=thin)
        title_font = Font(name="Microsoft YaHei", size=13, bold=True, color="FFFFFF")
        title_fill = PatternFill("solid", fgColor="0F172A")
        hdr_font = Font(name="Microsoft YaHei", size=10, bold=True, color="FFFFFF")
        hdr_fill = PatternFill("solid", fgColor="1E3A8A")
        zebra_fill = PatternFill("solid", fgColor="F8FAFC")
        sum_fill = PatternFill("solid", fgColor="FEF3C7")
        sum_font = Font(name="Microsoft YaHei", size=10, bold=True, color="0F172A")
        body_font = Font(name="Microsoft YaHei", size=10, color="1E293B")
        win_font = Font(name="Microsoft YaHei", size=10, bold=True, color="059669")
        loss_font = Font(name="Microsoft YaHei", size=10, bold=True, color="DC2626")

        def write_sheet(ws, banner_txt, headers, data_rows, sum_row=None, pnl_col_idx=None):
            n_cols = len(headers)
            ws.merge_cells(start_row=1, start_column=1, end_row=1, end_column=n_cols)
            c1 = ws.cell(row=1, column=1, value=banner_txt)
            c1.font = title_font
            c1.fill = title_fill
            c1.alignment = Alignment(horizontal="left", vertical="center")
            ws.row_dimensions[1].height = 28

            for ci, h in enumerate(headers, 1):
                c = ws.cell(row=2, column=ci, value=h)
                c.font = hdr_font
                c.fill = hdr_fill
                c.border = cell_border
                c.alignment = Alignment(horizontal="center", vertical="center")
            ws.row_dimensions[2].height = 24

            for r_off, row in enumerate(data_rows, 3):
                ws.row_dimensions[r_off].height = 21
                for ci, v in enumerate(row, 1):
                    c = ws.cell(row=r_off, column=ci, value=v)
                    c.border = cell_border
                    if r_off % 2 == 0:
                        c.fill = zebra_fill
                    if pnl_col_idx and ci == pnl_col_idx and isinstance(v, (int, float)):
                        c.font = win_font if v > 0 else (loss_font if v < 0 else body_font)
                    else:
                        c.font = body_font
                    if isinstance(v, (int, float)):
                        c.alignment = Alignment(horizontal="right", vertical="center")
                        c.number_format = "#,##0.##"
                    else:
                        c.alignment = Alignment(horizontal="center", vertical="center")

            if sum_row:
                sr = len(data_rows) + 3
                ws.row_dimensions[sr].height = 24
                for ci, v in enumerate(sum_row, 1):
                    c = ws.cell(row=sr, column=ci, value=v)
                    c.fill = sum_fill
                    c.border = cell_border
                    if pnl_col_idx and ci == pnl_col_idx and isinstance(v, (int, float)):
                        c.font = win_font if v > 0 else (loss_font if v < 0 else sum_font)
                    else:
                        c.font = sum_font
                    if isinstance(v, (int, float)):
                        c.alignment = Alignment(horizontal="right", vertical="center")
                        c.number_format = "#,##0.##"
                    else:
                        c.alignment = Alignment(horizontal="center", vertical="center")

            for ci in range(1, n_cols + 1):
                max_w = 0
                for ri in range(2, len(data_rows) + (4 if sum_row else 3)):
                    val = ws.cell(row=ri, column=ci).value
                    txt = "" if val is None else str(val)
                    w = sum(2 if ord(ch) > 127 else 1 for ch in txt)
                    if w > max_w:
                        max_w = w
                ws.column_dimensions[_col_letter(ci)].width = max(10, min(36, max_w + 4))
            ws.freeze_panes = "A3"

        ws1 = wb.active
        ws1.title = "客户投注明细"
        detail_sum = ["合计", f"{len(detail_rows)}笔", "", "", "", "", "", "", "", "", "", "",
                      round(tot_stake_all, 2), "", f"已结:{round(tot_stake_settled,0):.0f}", "",
                      round(tot_payout, 2), round(tot_net, 2), "", "", ""]
        write_sheet(
            ws1,
            f"六合客户系统 · 客户投注明细表  |  口径：{scope_label}  |  客户：{cust_label}  |  导出：{now_str}",
            detail_headers,
            detail_rows,
            sum_row=detail_sum,
            pnl_col_idx=18,
        )

        ws2 = wb.create_sheet("客户周期汇总")
        c_sum = [
            "合计", sum(r[1] for r in cust_rows), sum(r[2] for r in cust_rows), sum(r[3] for r in cust_rows),
            round((sum(r[3] for r in cust_rows) / max(1, sum(r[2] for r in cust_rows)) * 100), 1),
            round(sum(r[5] for r in cust_rows), 2), round(sum(r[6] for r in cust_rows), 2),
            round(sum(r[7] for r in cust_rows), 2), round(sum(r[8] for r in cust_rows), 2),
        ]
        write_sheet(
            ws2,
            f"客户周期汇总  |  口径：{scope_label}  |  导出：{now_str}",
            cust_headers,
            cust_rows,
            sum_row=c_sum,
            pnl_col_idx=8,
        )

        ws3 = wb.create_sheet("月历汇总")
        m_sum = [
            f"{board_month} 合计", sum(r[1] for r in cal_rows),
            round(sum(r[2] for r in cal_rows), 2), round(sum(r[3] for r in cal_rows), 2),
            round(sum(r[4] for r in cal_rows), 2), round(sum(r[5] for r in cal_rows), 2),
        ]
        write_sheet(
            ws3,
            f"客户月历汇总 ({board_month})  |  客户：{cust_label}  |  导出：{now_str}",
            cal_headers,
            cal_rows,
            sum_row=m_sum,
            pnl_col_idx=5,
        )

        out = io.BytesIO()
        wb.save(out)
        return out.getvalue()
    except ImportError:
        return _build_fallback_xlsx_bytes([
            ("客户投注明细", [detail_headers] + detail_rows),
            ("客户周期汇总", [cust_headers] + cust_rows),
            ("月历汇总", [cal_headers] + cal_rows),
        ])


# ==============================================================================
# 3. 客户投注、追号跟踪与全量勾稽数据库 (SQLite)
# ==============================================================================
class LedgerDatabase:
    @staticmethod
    def _conn():
        conn = sqlite3.connect(DB_PATH)
        conn.row_factory = sqlite3.Row
        return conn

    @staticmethod
    def init_db():
        with LedgerDatabase._conn() as conn:
            conn.execute("""
                CREATE TABLE IF NOT EXISTS customers (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    name TEXT UNIQUE NOT NULL,
                    note TEXT DEFAULT '',
                    created_at TEXT NOT NULL
                )
            """)
            conn.execute("""
                CREATE TABLE IF NOT EXISTS bet_tasks (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    system_type TEXT NOT NULL,
                    lottery_type TEXT NOT NULL,
                    customer_name TEXT NOT NULL,
                    bet_category TEXT NOT NULL,
                    targets_json TEXT NOT NULL,
                    unit_count INTEGER NOT NULL,
                    base_amount REAL NOT NULL,
                    odds REAL NOT NULL,
                    current_stage INTEGER NOT NULL DEFAULT 1,
                    current_period INTEGER NOT NULL,
                    status TEXT NOT NULL,
                    total_cost REAL NOT NULL DEFAULT 0,
                    total_payout REAL NOT NULL DEFAULT 0,
                    net_pnl REAL NOT NULL DEFAULT 0,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                )
            """)
            conn.execute("""
                CREATE TABLE IF NOT EXISTS bet_details (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    task_id INTEGER NOT NULL,
                    system_type TEXT NOT NULL,
                    lottery_type TEXT NOT NULL,
                    customer_name TEXT NOT NULL,
                    bet_category TEXT NOT NULL,
                    targets_json TEXT NOT NULL,
                    unit_count INTEGER NOT NULL,
                    stage_no INTEGER NOT NULL,
                    target_period INTEGER NOT NULL,
                    base_amount REAL NOT NULL,
                    multiplier REAL NOT NULL,
                    single_stake REAL NOT NULL,
                    total_stake REAL NOT NULL,
                    odds REAL NOT NULL,
                    status TEXT NOT NULL,
                    hit_count INTEGER NOT NULL DEFAULT 0,
                    hit_detail TEXT DEFAULT '',
                    payout REAL NOT NULL DEFAULT 0,
                    net_pnl REAL NOT NULL DEFAULT 0,
                    draw_date TEXT DEFAULT '',
                    created_at TEXT NOT NULL,
                    settled_at TEXT DEFAULT ''
                )
            """)
            conn.commit()
        LedgerDatabase.reconcile_zodiac_units()

    @staticmethod
    def reconcile_zodiac_units():
        with LedgerDatabase._conn() as conn:
            rows = conn.execute(
                "SELECT * FROM bet_details WHERE system_type = 'special' AND bet_category = 'zodiac'"
            ).fetchall()
            touched_tasks = set()
            for r in rows:
                try:
                    targets = json.loads(r["targets_json"])
                    correct_units = len(expand_zodiac_codes(targets))
                except Exception:
                    continue
                if correct_units <= 0:
                    continue
                old_units = int(r["unit_count"])
                single_stake = float(r["single_stake"])
                expected_stake = round(correct_units * single_stake, 2)
                if old_units != correct_units or abs(float(r["total_stake"]) - expected_stake) > 0.01:
                    if r["status"] == "pending":
                        new_pnl = 0.0
                    elif r["status"] == "won":
                        new_pnl = round(float(r["payout"]) - expected_stake, 2)
                    else:
                        new_pnl = round(-expected_stake, 2)
                    conn.execute(
                        "UPDATE bet_details SET unit_count = ?, total_stake = ?, net_pnl = ? WHERE id = ?",
                        (correct_units, expected_stake, new_pnl, int(r["id"])),
                    )
                    conn.execute(
                        "UPDATE bet_tasks SET unit_count = ? WHERE id = ?",
                        (correct_units, int(r["task_id"])),
                    )
                    touched_tasks.add(int(r["task_id"]))
            for tid in touched_tasks:
                LedgerDatabase._recalc_task(conn, tid)
            conn.commit()

    @staticmethod
    def add_customer(name: str, note: str = "") -> tuple:
        clean = name.strip()
        if not clean:
            return False, "客户名称不能为空"
        now = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        try:
            with LedgerDatabase._conn() as conn:
                conn.execute(
                    "INSERT INTO customers (name, note, created_at) VALUES (?, ?, ?)",
                    (clean, note.strip(), now),
                )
                conn.commit()
            return True, f"客户 [{clean}] 已保存"
        except sqlite3.IntegrityError:
            return False, f"客户 [{clean}] 已存在"

    @staticmethod
    def get_customers() -> list:
        with LedgerDatabase._conn() as conn:
            rows = conn.execute("SELECT * FROM customers ORDER BY id DESC").fetchall()
            return [dict(r) for r in rows]

    @staticmethod
    def delete_customer(name: str):
        with LedgerDatabase._conn() as conn:
            conn.execute("DELETE FROM customers WHERE name = ?", (name,))
            conn.commit()

    @staticmethod
    def _recalc_task(conn, task_id: int):
        rows = conn.execute("SELECT * FROM bet_details WHERE task_id = ? ORDER BY stage_no ASC, id ASC", (task_id,)).fetchall()
        if not rows:
            conn.execute("DELETE FROM bet_tasks WHERE id = ?", (task_id,))
            return
        total_cost = sum(float(r["total_stake"]) for r in rows)
        settled_cost = sum(float(r["total_stake"]) for r in rows if r["status"] != "pending")
        total_payout = sum(float(r["payout"]) for r in rows if r["status"] != "pending")
        net_pnl = round(total_payout - settled_cost, 2)
        last = rows[-1]
        now = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")

        task_row = conn.execute("SELECT status FROM bet_tasks WHERE id = ?", (task_id,)).fetchone()
        cur_status = task_row["status"] if task_row else "active_pending"
        if last["status"] == "pending":
            new_status = "active_pending"
        elif last["status"] == "won":
            new_status = cur_status if cur_status in ("won_closed", "won_archived") else "won_pending_archive"
        elif cur_status != "stopped_closed":
            new_status = "awaiting_confirm"
        else:
            new_status = "stopped_closed"

        conn.execute(
            """
            UPDATE bet_tasks
            SET current_stage = ?, current_period = ?, status = ?,
                total_cost = ?, total_payout = ?, net_pnl = ?, updated_at = ?
            WHERE id = ?
            """,
            (
                int(last["stage_no"]),
                int(last["target_period"]),
                new_status,
                round(total_cost, 2),
                round(total_payout, 2),
                net_pnl,
                now,
                task_id,
            ),
        )

    @staticmethod
    def create_bet_order(
        lottery_type: str,
        customer_name: str,
        bet_category: str,
        targets: list,
        base_amount: float,
        multiplier: float,
        odds: float,
        target_period: int,
    ) -> int:
        now = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        today = datetime.date.today().strftime("%Y-%m-%d")
        unit_count = len(expand_zodiac_codes(targets)) if bet_category == "zodiac" else len(targets)
        single_stake = round(base_amount * multiplier, 2)
        total_stake = round(unit_count * single_stake, 2)
        targets_json = json.dumps(targets, ensure_ascii=False)

        with LedgerDatabase._conn() as conn:
            cur = conn.execute(
                """
                INSERT INTO bet_tasks (
                    system_type, lottery_type, customer_name, bet_category, targets_json,
                    unit_count, base_amount, odds, current_stage, current_period,
                    status, total_cost, total_payout, net_pnl, created_at, updated_at
                ) VALUES ('special', ?, ?, ?, ?, ?, ?, ?, 1, ?, 'active_pending', ?, 0, 0, ?, ?)
                """,
                (
                    lottery_type, customer_name, bet_category, targets_json,
                    unit_count, round(base_amount, 2), round(odds, 2), int(target_period),
                    total_stake, now, now,
                ),
            )
            task_id = cur.lastrowid
            conn.execute(
                """
                INSERT INTO bet_details (
                    task_id, system_type, lottery_type, customer_name, bet_category, targets_json,
                    unit_count, stage_no, target_period, base_amount, multiplier,
                    single_stake, total_stake, odds, status, hit_count, hit_detail,
                    payout, net_pnl, draw_date, created_at, settled_at
                ) VALUES (?, 'special', ?, ?, ?, ?, ?, 1, ?, ?, ?, ?, ?, ?, 'pending', 0, '', 0, 0, ?, ?, '')
                """,
                (
                    task_id, lottery_type, customer_name, bet_category, targets_json,
                    unit_count, int(target_period), round(base_amount, 2), round(multiplier, 2),
                    single_stake, total_stake, round(odds, 2), today, now,
                ),
            )
            conn.commit()
            return task_id

    @staticmethod
    def confirm_next_stage(task_id: int, next_period: int, multiplier: float, base_amount: float, odds: float) -> bool:
        now = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        today = datetime.date.today().strftime("%Y-%m-%d")
        with LedgerDatabase._conn() as conn:
            task = conn.execute("SELECT * FROM bet_tasks WHERE id = ?", (task_id,)).fetchone()
            if not task:
                return False
            next_stage = int(task["current_stage"]) + 1
            unit_count = int(task["unit_count"])
            single_stake = round(base_amount * multiplier, 2)
            total_stake = round(unit_count * single_stake, 2)
            conn.execute(
                """
                INSERT INTO bet_details (
                    task_id, system_type, lottery_type, customer_name, bet_category, targets_json,
                    unit_count, stage_no, target_period, base_amount, multiplier,
                    single_stake, total_stake, odds, status, hit_count, hit_detail,
                    payout, net_pnl, draw_date, created_at, settled_at
                ) VALUES (?, 'special', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'pending', 0, '', 0, 0, ?, ?, '')
                """,
                (
                    task_id, task["lottery_type"], task["customer_name"],
                    task["bet_category"], task["targets_json"], unit_count, next_stage,
                    int(next_period), round(base_amount, 2), round(multiplier, 2),
                    single_stake, total_stake, round(odds, 2), today, now,
                ),
            )
            conn.execute(
                "UPDATE bet_tasks SET base_amount = ?, odds = ?, status = 'active_pending' WHERE id = ?",
                (round(base_amount, 2), round(odds, 2), task_id),
            )
            LedgerDatabase._recalc_task(conn, task_id)
            conn.commit()
            return True

    @staticmethod
    def update_pending_detail(detail_id: int, target_period: int, multiplier: float, base_amount: float, odds: float):
        with LedgerDatabase._conn() as conn:
            row = conn.execute("SELECT * FROM bet_details WHERE id = ?", (detail_id,)).fetchone()
            if not row or row["status"] != "pending":
                return False
            single_stake = round(base_amount * multiplier, 2)
            total_stake = round(int(row["unit_count"]) * single_stake, 2)
            conn.execute(
                """
                UPDATE bet_details
                SET target_period = ?, base_amount = ?, multiplier = ?,
                    single_stake = ?, total_stake = ?, odds = ?
                WHERE id = ?
                """,
                (int(target_period), round(base_amount, 2), round(multiplier, 2), single_stake, total_stake, round(odds, 2), detail_id),
            )
            LedgerDatabase._recalc_task(conn, int(row["task_id"]))
            conn.commit()
            return True

    @staticmethod
    def archive_won_task(task_id: int):
        now = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        with LedgerDatabase._conn() as conn:
            conn.execute("UPDATE bet_tasks SET status = 'won_archived', updated_at = ? WHERE id = ?", (now, task_id))
            conn.commit()

    @staticmethod
    def stop_task(task_id: int):
        now = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        with LedgerDatabase._conn() as conn:
            conn.execute("UPDATE bet_tasks SET status = 'stopped_closed', updated_at = ? WHERE id = ?", (now, task_id))
            conn.commit()

    @staticmethod
    def delete_task(task_id: int):
        with LedgerDatabase._conn() as conn:
            conn.execute("DELETE FROM bet_details WHERE task_id = ?", (task_id,))
            conn.execute("DELETE FROM bet_tasks WHERE id = ?", (task_id,))
            conn.commit()

    @staticmethod
    def delete_tasks_by_ids(task_ids: list) -> int:
        ids = [int(x) for x in task_ids]
        if not ids:
            return 0
        with LedgerDatabase._conn() as conn:
            for i in range(0, len(ids), 400):
                chunk = ids[i : i + 400]
                q = ",".join("?" for _ in chunk)
                conn.execute(f"DELETE FROM bet_details WHERE task_id IN ({q})", chunk)
                conn.execute(f"DELETE FROM bet_tasks WHERE id IN ({q})", chunk)
            conn.commit()
        return len(ids)

    @staticmethod
    def delete_detail(detail_id: int):
        with LedgerDatabase._conn() as conn:
            row = conn.execute("SELECT task_id FROM bet_details WHERE id = ?", (detail_id,)).fetchone()
            if not row:
                return
            task_id = int(row["task_id"])
            conn.execute("DELETE FROM bet_details WHERE id = ?", (detail_id,))
            LedgerDatabase._recalc_task(conn, task_id)
            conn.commit()

    @staticmethod
    def delete_details_by_ids(detail_ids: list) -> int:
        ids = [int(x) for x in detail_ids]
        if not ids:
            return 0
        with LedgerDatabase._conn() as conn:
            touched_tasks = set()
            for i in range(0, len(ids), 400):
                chunk = ids[i : i + 400]
                q = ",".join("?" for _ in chunk)
                rows = conn.execute(f"SELECT DISTINCT task_id FROM bet_details WHERE id IN ({q})", chunk).fetchall()
                for r in rows:
                    touched_tasks.add(int(r["task_id"]))
                conn.execute(f"DELETE FROM bet_details WHERE id IN ({q})", chunk)
            for tid in touched_tasks:
                LedgerDatabase._recalc_task(conn, tid)
            conn.commit()
        return len(ids)

    @staticmethod
    def auto_settle_pending(lottery_type: str, df) -> tuple:
        if df is None or df.empty:
            return 0, 0, 0
        draw_map = {}
        for _, r in df.iterrows():
            info = extract_draw_row(r)
            if info["period"] > 0:
                draw_map[info["period"]] = info

        now = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        settled, won_cnt, lost_cnt = 0, 0, 0
        with LedgerDatabase._conn() as conn:
            pendings = conn.execute(
                "SELECT * FROM bet_details WHERE system_type = 'special' AND lottery_type = ? AND status = 'pending'",
                (lottery_type,),
            ).fetchall()
            touched_tasks = set()
            for p in pendings:
                period = int(p["target_period"])
                if period not in draw_map:
                    continue
                draw = draw_map[period]
                d_dict = dict(p)
                is_won, hit_cnt, hit_txt, payout = evaluate_bet_against_draw(d_dict, draw)
                total_stake = float(p["total_stake"])
                net_pnl = round(payout - total_stake, 2)
                new_status = "won" if is_won else "lost"
                conn.execute(
                    """
                    UPDATE bet_details
                    SET status = ?, hit_count = ?, hit_detail = ?, payout = ?, net_pnl = ?,
                        draw_date = ?, settled_at = ?
                    WHERE id = ?
                    """,
                    (new_status, hit_cnt, hit_txt, payout, net_pnl, draw["draw_date"], now, int(p["id"])),
                )
                touched_tasks.add(int(p["task_id"]))
                settled += 1
                if is_won:
                    won_cnt += 1
                else:
                    lost_cnt += 1
            for tid in touched_tasks:
                LedgerDatabase._recalc_task(conn, tid)
            conn.commit()
        return settled, won_cnt, lost_cnt

    @staticmethod
    def get_tasks(lottery_type: str = None, only_active: bool = False) -> list:
        sql = "SELECT * FROM bet_tasks WHERE system_type = 'special'"
        params = []
        if lottery_type and lottery_type != "all":
            sql += " AND lottery_type = ?"
            params.append(lottery_type)
        if only_active:
            sql += " AND status IN ('active_pending', 'awaiting_confirm', 'won_pending_archive')"
        sql += " ORDER BY id DESC"
        with LedgerDatabase._conn() as conn:
            return [dict(r) for r in conn.execute(sql, params).fetchall()]

    @staticmethod
    def get_details(lottery_type: str = None, customer_name: str = None, status: str = None) -> list:
        sql = "SELECT * FROM bet_details WHERE system_type = 'special'"
        params = []
        if lottery_type and lottery_type != "all":
            sql += " AND lottery_type = ?"
            params.append(lottery_type)
        if customer_name and customer_name != "全部":
            sql += " AND customer_name = ?"
            params.append(customer_name)
        if status and status != "全部":
            sql += " AND status = ?"
            params.append(status)
        sql += " ORDER BY id DESC"
        with LedgerDatabase._conn() as conn:
            return [dict(r) for r in conn.execute(sql, params).fetchall()]

    @staticmethod
    def get_task_details(task_id: int) -> list:
        with LedgerDatabase._conn() as conn:
            rows = conn.execute(
                "SELECT * FROM bet_details WHERE task_id = ? ORDER BY stage_no ASC, id ASC",
                (task_id,),
            ).fetchall()
            return [dict(r) for r in rows]


# ==============================================================================
# 4. 通用 UI 组件（统一等高下拉框、精致按钮、3D立体卡片）
# ==============================================================================
def make_select_box(
    value_key,
    options: list,
    on_select_val,
    hint: str = "请选择",
    width: int = None,
    height: int = 36,
    expand: bool = False,
):
    """
    定制级等高下拉选择器（基于 Flet 1.x PopupMenuButton）：
    - 彻底解决 Material 3 Dropdown 无法缩高、与 TextField 高度不一致、文字裁剪的问题
    - options: [(key, label), ...]
    """
    label_map = {k: lbl for k, lbl in options}
    is_empty = value_key is None or value_key == "" or value_key not in label_map
    cur_lbl = hint if is_empty else label_map[value_key]

    trigger = ft.Container(
        content=ft.Row(
            [
                ft.Text(
                    cur_lbl,
                    size=12,
                    color="#64748B" if is_empty else "#F1F5F9",
                    max_lines=1,
                    overflow=ft.TextOverflow.ELLIPSIS,
                    expand=True,
                ),
                ft.Icon(ft.Icons.ARROW_DROP_DOWN, size=18, color="#94A3B8"),
            ],
            spacing=4,
            vertical_alignment=ft.CrossAxisAlignment.CENTER,
        ),
        width=width,
        height=height,
        bgcolor="#0D131D",
        border=ft.Border.all(1, "#334155"),
        border_radius=8,
        padding=ft.Padding.symmetric(horizontal=10, vertical=0),
        alignment=ft.Alignment(-1, 0),
    )

    menu_items = [
        ft.PopupMenuItem(
            content=ft.Row(
                [
                    ft.Icon(
                        ft.Icons.CHECK if k == value_key else ft.Icons.CIRCLE_OUTLINED,
                        size=13,
                        color="#10B981" if k == value_key else "#475569",
                    ),
                    ft.Text(
                        lbl,
                        size=12,
                        weight=ft.FontWeight.BOLD if k == value_key else ft.FontWeight.NORMAL,
                        color="#F8FAFC" if k == value_key else "#CBD5E1",
                    ),
                ],
                spacing=8,
            ),
            on_click=lambda _, val=k: on_select_val(val),
        )
        for k, lbl in options
    ]
    if not menu_items:
        menu_items = [ft.PopupMenuItem(content=ft.Text("暂无可选项", size=12, color="#64748B"))]

    return ft.PopupMenuButton(
        content=trigger,
        items=menu_items,
        bgcolor="#182234",
        padding=0,
        expand=expand,
    )


def make_mini_btn(
    text: str,
    bg: str,
    on_click,
    border_col: str = None,
    fg: str = "#FFFFFF",
    icon=None,
    h_pad: int = 11,
    v_pad: int = 6,
    expand: bool = False,
    width: int = None,
    height: int = None,
    disabled: bool = False,
):
    inner = [
        ft.Text(
            text,
            size=11,
            weight=ft.FontWeight.BOLD,
            color=fg if not disabled else "#64748B",
            max_lines=1,
            overflow=ft.TextOverflow.ELLIPSIS,
        )
    ]
    if icon is not None:
        inner.insert(0, ft.Icon(icon, size=13, color=fg if not disabled else "#64748B"))

    return ft.Container(
        content=ft.Row(inner, spacing=4, alignment=ft.MainAxisAlignment.CENTER, tight=not expand),
        bgcolor=bg if not disabled else "#182130",
        border=ft.Border.all(1, (border_col or bg) if not disabled else "#283548"),
        border_radius=8,
        padding=ft.Padding.symmetric(horizontal=h_pad, vertical=0 if height else v_pad),
        alignment=ft.Alignment(0, 0),
        expand=expand,
        width=width,
        height=height,
        shadow=None if disabled else BTN_SHADOW,
        on_click=None if disabled else on_click,
        ink=not disabled,
    )


def make_clear_pill(on_click_fn, disabled: bool = False):
    return make_mini_btn(
        text="一键清除",
        bg="#450A0A",
        border_col="#991B1B",
        fg="#FCA5A5",
        icon=ft.Icons.DELETE_SWEEP_OUTLINED,
        on_click=on_click_fn,
        h_pad=8,
        v_pad=4,
        disabled=disabled,
    )


def make_table(headers, rows_data, empty_hint="暂无数据", fit_width=False, col_spacing: int = 10):
    if not rows_data:
        return ft.Container(
            content=ft.Text(empty_hint, size=12, color="#64748B"),
            bgcolor="#0D131D",
            border=ft.Border.all(1, "#1E293B"),
            border_radius=10,
            padding=14,
            alignment=ft.Alignment(0, 0),
        )

    def wrap_cell(c):
        return c if isinstance(c, ft.Control) else ft.Text(str(c), size=12, color="#E2E8F0")

    dt = ft.DataTable(
        columns=[ft.DataColumn(ft.Text(h, size=11, weight=ft.FontWeight.BOLD, color="#94A3B8")) for h in headers],
        rows=[ft.DataRow(cells=[ft.DataCell(wrap_cell(c)) for c in r]) for r in rows_data],
        heading_row_color="#182234",
        column_spacing=col_spacing,
        horizontal_margin=9,
        heading_row_height=34,
        data_row_min_height=38,
        divider_thickness=0.6,
    )

    inner = (
        ft.Column([dt], horizontal_alignment=ft.CrossAxisAlignment.STRETCH)
        if fit_width
        else ft.Row([dt], scroll=ft.ScrollMode.AUTO)
    )

    return ft.Container(
        content=inner,
        bgcolor="#0D131D",
        border=ft.Border.all(1, "#1E293B"),
        border_radius=10,
        clip_behavior=ft.ClipBehavior.ANTI_ALIAS,
    )


def make_kpi_card(title: str, value: str, sub: str = "", accent: str = "#60A5FA"):
    return ft.Container(
        content=ft.Column(
            [
                ft.Row(
                    [
                        ft.Container(width=3, height=12, bgcolor=accent, border_radius=2),
                        ft.Text(title, size=11, color="#94A3B8", weight=ft.FontWeight.W_500),
                    ],
                    spacing=6,
                ),
                ft.Text(value, size=18, weight=ft.FontWeight.BOLD, color=accent),
                ft.Text(sub, size=10, color="#64748B") if sub else ft.Container(height=0),
            ],
            spacing=3,
        ),
        gradient=ft.LinearGradient(
            begin=ft.Alignment(0, -1),
            end=ft.Alignment(0, 1),
            colors=["#1B263B", "#101723"],
        ),
        border=ft.Border.all(1, "#273549"),
        border_radius=13,
        padding=11,
        shadow=CARD_SHADOW,
        expand=True,
    )


def make_section_header(title: str, accent: str = "#60A5FA", right_badge: str = "", right_action: ft.Control = None):
    right_items = []
    if right_badge:
        right_items.append(
            ft.Container(
                content=ft.Text(right_badge, size=10, color="#CBD5E1", weight=ft.FontWeight.BOLD),
                bgcolor="#182234",
                border=ft.Border.all(1, "#334155"),
                border_radius=10,
                padding=ft.Padding.symmetric(horizontal=7, vertical=2),
            )
        )
    if right_action is not None:
        right_items.append(right_action)

    items = [
        ft.Row(
            [
                ft.Container(width=3, height=14, bgcolor=accent, border_radius=2),
                ft.Text(title, size=13, weight=ft.FontWeight.BOLD, color="#F8FAFC"),
            ],
            spacing=7,
        )
    ]
    if right_items:
        items.append(ft.Row(right_items, spacing=6, tight=True))
    return ft.Row(items, alignment=ft.MainAxisAlignment.SPACE_BETWEEN, vertical_alignment=ft.CrossAxisAlignment.CENTER)


def make_status_pill(text: str, fg: str, bg: str):
    return ft.Container(
        content=ft.Text(text, size=10, weight=ft.FontWeight.BOLD, color=fg),
        bgcolor=bg,
        border_radius=7,
        padding=ft.Padding.symmetric(horizontal=7, vertical=3),
    )


def make_labeled_control(label: str, ctrl: ft.Control):
    return ft.Column(
        [
            ft.Text(label, size=11, color="#94A3B8", weight=ft.FontWeight.BOLD),
            ctrl,
        ],
        spacing=4,
        horizontal_alignment=ft.CrossAxisAlignment.STRETCH,
        expand=True,
    )


def make_segmented_pill(label: str, active: bool, active_bg: str, on_click):
    return ft.Container(
        content=ft.Text(
            label,
            size=11,
            weight=ft.FontWeight.BOLD if active else ft.FontWeight.W_500,
            color="#FFFFFF" if active else "#94A3B8",
            max_lines=1,
            text_align=ft.TextAlign.CENTER,
        ),
        bgcolor=active_bg if active else "transparent",
        border_radius=8,
        padding=ft.Padding.symmetric(horizontal=10, vertical=5),
        alignment=ft.Alignment(0, 0),
        on_click=on_click,
        ink=True,
    )


def format_targets(targets_json: str, max_len: int = 18) -> str:
    try:
        arr = json.loads(targets_json)
        txt = ",".join(str(x) for x in arr)
        return txt if len(txt) <= max_len else txt[:max_len] + "…"
    except Exception:
        return targets_json


# ==============================================================================
# 5. AI 周期盈利多维分析引擎
# ==============================================================================
class ProfitAnalyticsAI:
    @staticmethod
    def analyze(details: list, tasks: list) -> dict:
        settled = [d for d in details if d["status"] in ("won", "lost")]
        pending = [d for d in details if d["status"] == "pending"]

        total_stake = sum(float(d["total_stake"]) for d in settled)
        total_payout = sum(float(d["payout"]) for d in settled)
        client_net = round(total_payout - total_stake, 2)
        house_net = round(total_stake - total_payout, 2)
        pending_stake = sum(float(d["total_stake"]) for d in pending)

        win_cnt = sum(1 for d in settled if d["status"] == "won")
        win_rate = (win_cnt / len(settled) * 100) if settled else 0.0
        rtp = (total_payout / total_stake * 100) if total_stake > 0 else 0.0

        cust_map = {}
        for d in details:
            c = d["customer_name"]
            if c not in cust_map:
                cust_map[c] = {
                    "orders": 0, "settled_cnt": 0, "won_cnt": 0,
                    "stake": 0.0, "payout": 0.0, "pending_stake": 0.0,
                    "mults": [], "max_stage": 1, "zodiac_cnt": 0, "number_cnt": 0,
                }
            cm = cust_map[c]
            cm["orders"] += 1
            cm["mults"].append(float(d["multiplier"]))
            cm["max_stage"] = max(cm["max_stage"], int(d["stage_no"]))
            if d["bet_category"] == "zodiac":
                cm["zodiac_cnt"] += 1
            else:
                cm["number_cnt"] += 1
            if d["status"] == "pending":
                cm["pending_stake"] += float(d["total_stake"])
            else:
                cm["settled_cnt"] += 1
                cm["stake"] += float(d["total_stake"])
                cm["payout"] += float(d["payout"])
                if d["status"] == "won":
                    cm["won_cnt"] += 1

        cust_profiles = []
        for c, cm in cust_map.items():
            net = round(cm["payout"] - cm["stake"], 2)
            roi = (net / cm["stake"] * 100) if cm["stake"] > 0 else 0.0
            wr = (cm["won_cnt"] / cm["settled_cnt"] * 100) if cm["settled_cnt"] > 0 else 0.0
            avg_m = sum(cm["mults"]) / len(cm["mults"]) if cm["mults"] else 1.0

            tags = []
            if cm["max_stage"] >= 3 or avg_m >= 3.0:
                tags.append("重注追号型")
            elif cm["orders"] >= 5:
                tags.append("高频活跃")
            if cm["zodiac_cnt"] > cm["number_cnt"] * 2:
                tags.append("特肖专精")
            elif cm["number_cnt"] > cm["zodiac_cnt"] * 2:
                tags.append("特码狙击")
            if roi >= 20 and cm["settled_cnt"] >= 2:
                tags.append("高盈利客")
            elif roi <= -30 and cm["settled_cnt"] >= 2:
                tags.append("深亏承压")
            if not tags:
                tags.append("均衡稳健")

            cust_profiles.append({
                "name": c,
                "orders": cm["orders"],
                "stake": round(cm["stake"], 2),
                "payout": round(cm["payout"], 2),
                "net": net,
                "roi": roi,
                "win_rate": wr,
                "avg_mult": avg_m,
                "max_stage": cm["max_stage"],
                "pending_stake": round(cm["pending_stake"], 2),
                "tag": " / ".join(tags[:2]),
            })
        cust_profiles.sort(key=lambda x: x["net"], reverse=True)

        dim_stats = {}
        for d in settled:
            lot_lbl = "澳门" if d["lottery_type"] == "am" else "香港"
            cat_lbl = "特肖" if d["bet_category"] == "zodiac" else "特码"
            k = f"{lot_lbl}·{cat_lbl}"
            if k not in dim_stats:
                dim_stats[k] = {"cnt": 0, "won": 0, "stake": 0.0, "payout": 0.0}
            dim_stats[k]["cnt"] += 1
            dim_stats[k]["stake"] += float(d["total_stake"])
            dim_stats[k]["payout"] += float(d["payout"])
            if d["status"] == "won":
                dim_stats[k]["won"] += 1

        stage_stats = {"第1期首投": [0, 0, 0.0, 0.0], "第2期追号": [0, 0, 0.0, 0.0], "第3期+深追": [0, 0, 0.0, 0.0]}
        for d in settled:
            st_no = int(d["stage_no"])
            bucket = "第1期首投" if st_no == 1 else ("第2期追号" if st_no == 2 else "第3期+深追")
            stage_stats[bucket][0] += 1
            if d["status"] == "won":
                stage_stats[bucket][1] += 1
            stage_stats[bucket][2] += float(d["total_stake"])
            stage_stats[bucket][3] += float(d["payout"])

        target_freq = {}
        zmap = get_zodiac_num_map()
        for d in details:
            is_z = d["bet_category"] == "zodiac"
            cat_lbl = "肖" if is_z else "码"
            try:
                tlist = json.loads(d["targets_json"])
            except Exception:
                tlist = []
            per_code_stake = float(d["single_stake"])
            for t in tlist:
                key = f"{cat_lbl}:{t}"
                if key not in target_freq:
                    target_freq[key] = {"cnt": 0, "stake": 0.0}
                target_freq[key]["cnt"] += 1
                target_freq[key]["stake"] += (len(zmap.get(t, [])) * per_code_stake) if is_z else per_code_stake
        hot_targets = sorted(target_freq.items(), key=lambda x: x[1]["stake"], reverse=True)[:10]

        insights = []
        if not details:
            insights.append(("🔵 数据待积累", "当前筛选范围内暂无投注记录，录入实盘单据后将自动生成客户画像与风控洞察。", "#60A5FA"))
        else:
            if pending_stake > 0:
                insights.append(("🟡 在途敞口提示", f"当前共有 {len(pending)} 笔挂单未开奖，在途本金 {pending_stake:,.0f} 元，开奖同步后将自动归入已结算口径。", "#F59E0B"))

            awaiting_tasks = [t for t in tasks if t["status"] == "awaiting_confirm"]
            if awaiting_tasks:
                sunk = sum(float(t["total_cost"]) for t in awaiting_tasks)
                insights.append(("🔴 连黑追号预警", f"有 {len(awaiting_tasks)} 个追号任务处于【未中待确认下期】状态，累计沉没成本 {sunk:,.0f} 元，请在实战看板确认下期倍率或止损。", "#EF4444"))

            if settled:
                if rtp > 105:
                    insights.append(("🔴 派彩偏高警报", f"当前周期综合返奖率(RTP)达 {rtp:.1f}%，客户净盈利 {client_net:+,.0f} 元，需留意高倍率及高胜率客群的赔率敞口。", "#EF4444"))
                elif rtp < 85:
                    insights.append(("🟢 整体风控健康", f"当前周期综合返奖率为 {rtp:.1f}%，庄家/平台端净盈余 {house_net:+,.0f} 元，整体赔付结构稳健。", "#10B981"))

                best_dim = max(dim_stats.items(), key=lambda x: x[1]["payout"] - x[1]["stake"], default=None)
                if best_dim:
                    b_net = best_dim[1]["payout"] - best_dim[1]["stake"]
                    insights.append(("🔵 玩法盈亏归因", f"客户在【{best_dim[0]}】玩法上净收益最高（{b_net:+,.0f} 元，胜率 {best_dim[1]['won']/best_dim[1]['cnt']*100:.1f}%），可重点跟踪该维度。", "#60A5FA"))

                deep = stage_stats["第3期+深追"]
                if deep[0] > 0:
                    deep_net = deep[3] - deep[2]
                    insights.append(("🟡 深追轮次评估", f"第3期及以上深追共结算 {deep[0]} 笔，投入 {deep[2]:,.0f} 元，客户净盈亏 {deep_net:+,.0f} 元，建议严格设置追号止损上限。", "#F59E0B"))

        return {
            "total_orders": len(details),
            "settled_cnt": len(settled),
            "pending_cnt": len(pending),
            "total_stake": round(total_stake, 2),
            "total_payout": round(total_payout, 2),
            "client_net": client_net,
            "house_net": house_net,
            "pending_stake": round(pending_stake, 2),
            "win_rate": win_rate,
            "rtp": rtp,
            "cust_profiles": cust_profiles,
            "dim_stats": dim_stats,
            "stage_stats": stage_stats,
            "hot_targets": hot_targets,
            "insights": insights,
        }


# ==============================================================================
# 6. Flet 1.x 主界面
# ==============================================================================
def main(page: ft.Page):
    LottoDatabase.init_db()
    LedgerDatabase.init_db()

    page.title = "六合客户系统"
    page.theme_mode = ft.ThemeMode.DARK
    page.bgcolor = "#090D16"
    page.padding = 0

    file_picker = ft.FilePicker()
    if hasattr(page, "services"):
        page.services.append(file_picker)
    elif hasattr(page, "_services"):
        page._services.append(file_picker)
    elif hasattr(page, "overlay"):
        page.overlay.append(file_picker)

    state = {
        "source": "am",            # am / hk
        "tab_idx": 0,              # 0:开奖数据 1:客户录单 2:实战看板 3:周期盈利
        "auto_sync": False,
        "pool_search": "",
        "pool_page": 0,
        "pool_size": 50,
        "selected_customer": "",
        "selected_zodiacs": [],
        "selected_numbers": [],
        "board_scope": "cur_lot",  # cur_lot / all_lot
        "board_cust": "全部",
        "board_subtab": 0,         # 0:实盘跟踪与挂单 1:客户汇总与月历
        "board_month": datetime.date.today().strftime("%Y-%m"),
        "board_month_locked": False,
        "pnl_span": "30",          # 7 / 15 / 30 / 90 / all
        "pnl_scope": "cur_lot",    # cur_lot / all_lot
        "pnl_cust": "全部",
        # 实战看板 & 周期盈利 各栏目折叠状态
        "sec_open": {
            "track": True,
            "pending": False,
            "cust_sum": True,
            "calendar": False,
            "details": False,
            "export": False,
            "profit_insights": True,
            "profit_cust": True,
            "profit_dim": False,
            "profit_stage": False,
            "profit_hot": False,
        },
    }

    status_text = ft.Text("● 就绪", color="#10B981", size=11, weight=ft.FontWeight.BOLD)

    def make_collapsible_card(
        sec_key: str,
        title: str,
        accent: str,
        badge_txt: str,
        body_controls: list,
        right_action: ft.Control = None,
        border_col: str = "#273549",
        grad_colors: list = None,
    ):
        """立体可折叠卡片：未展开朝右(>)，下拉展开朝下(v)"""
        is_open = bool(state["sec_open"].get(sec_key, False))
        body_box = ft.Container(
            content=ft.Column(body_controls, spacing=8),
            visible=is_open,
            padding=ft.Padding.only(top=9),
        )
        chev_icon = ft.Icon(
            icon=ft.Icons.KEYBOARD_ARROW_DOWN if is_open else ft.Icons.KEYBOARD_ARROW_RIGHT,
            size=18,
            color="#94A3B8",
        )

        def toggle_sec(_):
            new_val = not state["sec_open"].get(sec_key, False)
            state["sec_open"][sec_key] = new_val
            body_box.visible = new_val
            chev_icon.icon = ft.Icons.KEYBOARD_ARROW_DOWN if new_val else ft.Icons.KEYBOARD_ARROW_RIGHT
            page.update()

        left_header = ft.Container(
            content=ft.Row(
                [
                    ft.Container(width=3, height=13, bgcolor=accent, border_radius=2),
                    ft.Text(title, size=13, weight=ft.FontWeight.BOLD, color="#F1F5F9", max_lines=1, overflow=ft.TextOverflow.ELLIPSIS),
                    chev_icon,
                ],
                spacing=6,
                vertical_alignment=ft.CrossAxisAlignment.CENTER,
            ),
            expand=True,
            on_click=toggle_sec,
            ink=True,
            padding=ft.Padding.symmetric(vertical=2),
        )

        right_items = []
        if badge_txt:
            right_items.append(
                ft.Container(
                    content=ft.Text(badge_txt, size=10, color="#CBD5E1", weight=ft.FontWeight.BOLD),
                    bgcolor="#182234",
                    border=ft.Border.all(1, "#334155"),
                    border_radius=10,
                    padding=ft.Padding.symmetric(horizontal=7, vertical=2),
                    on_click=toggle_sec,
                )
            )
        if right_action is not None:
            right_items.append(right_action)

        header_row = ft.Row(
            [left_header, ft.Row(right_items, spacing=6, tight=True)],
            alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
            vertical_alignment=ft.CrossAxisAlignment.CENTER,
        )

        return ft.Container(
            content=ft.Column([header_row, body_box], spacing=0),
            gradient=ft.LinearGradient(
                begin=ft.Alignment(0, -1),
                end=ft.Alignment(0, 1),
                colors=grad_colors or ["#1A2334", "#101723"],
            ),
            border=ft.Border.all(1, border_col),
            border_radius=13,
            padding=ft.Padding.symmetric(horizontal=11, vertical=9),
            shadow=CARD_SHADOW,
        )

    def open_dialog(dlg):
        if hasattr(page, "show_dialog"):
            page.show_dialog(dlg)
        elif hasattr(page, "open"):
            page.open(dlg)
        else:
            page.dialog = dlg
            dlg.open = True
            page.update()

    def close_dialog(dlg):
        if hasattr(page, "pop_dialog"):
            page.pop_dialog()
        elif hasattr(page, "close"):
            page.close(dlg)
        else:
            dlg.open = False
            page.update()

    def confirm_action_dialog(title: str, content_ctrl, confirm_text: str, confirm_color: str, on_confirm):
        def _do(_):
            close_dialog(dlg)
            on_confirm()

        dlg = ft.AlertDialog(
            modal=True,
            scrollable=True,
            inset_padding=ft.Padding.symmetric(horizontal=16, vertical=12),
            title_padding=ft.Padding.only(left=16, top=14, right=16, bottom=6),
            content_padding=ft.Padding.only(left=16, top=4, right=16, bottom=10),
            actions_padding=ft.Padding.only(left=16, top=0, right=16, bottom=12),
            title=ft.Text(title, size=15, weight=ft.FontWeight.BOLD),
            content=content_ctrl if isinstance(content_ctrl, ft.Control) else ft.Text(str(content_ctrl), size=13),
            actions=[
                ft.Row(
                    [
                        make_mini_btn("取消", "#334155", lambda _: close_dialog(dlg), expand=True, v_pad=8),
                        make_mini_btn(confirm_text, confirm_color, _do, expand=True, v_pad=8),
                    ],
                    spacing=8,
                )
            ],
        )
        open_dialog(dlg)

    def notify(msg, color="#10B981"):
        status_text.value = f"● {msg}"
        status_text.color = color
        snack = ft.SnackBar(ft.Text(msg), bgcolor="#1E293B")
        if hasattr(page, "show_dialog"):
            page.show_dialog(snack)
        elif hasattr(page, "open"):
            page.open(snack)
        else:
            page.snack_bar = snack
            snack.open = True
        page.update()

    def run_sync_and_settle(show_toast=True):
        status_text.value = "⏳ 正在同步官网开奖数据并自动验奖..."
        status_text.color = "#FBBF24"
        page.update()
        ok, msg = sync_lottery_data(state["source"])
        df_latest = LottoDatabase.get_records(state["source"])
        settled, won_c, lost_c = LedgerDatabase.auto_settle_pending(state["source"], df_latest)
        extra = f" | 自动验奖 {settled} 笔(中{won_c}/未{lost_c})" if settled > 0 else ""
        if show_toast:
            notify(f"{msg}{extra}", "#10B981" if ok else "#EF4444")
        else:
            status_text.value = f"● {msg}{extra}"
            status_text.color = "#10B981" if ok else "#EF4444"

    def on_sync_click(_):
        run_sync_and_settle(show_toast=True)
        render_view()

    # ---------------- 主视图 ----------------
    def build_main_view():
        odds_key = "special_global_odds"
        odds_lock_key = "special_global_odds_locked"
        try:
            cur_odds_int = int(round(float(LottoDatabase.get_config(odds_key, "48"))))
        except Exception:
            cur_odds_int = 48
        is_odds_locked = str(LottoDatabase.get_config(odds_lock_key, "0")) == "1"

        df = LottoDatabase.get_records(state["source"])
        latest_period = int(df.iloc[0]["期数"]) if not df.empty else 0
        default_next_period = latest_period + 1 if latest_period > 0 else 1

        LedgerDatabase.auto_settle_pending(state["source"], df)

        odds_field = ft.TextField(
            value=str(cur_odds_int),
            width=52,
            height=32,
            text_align=ft.TextAlign.CENTER,
            border_color="#10B981" if is_odds_locked else "#F59E0B",
            text_size=12,
            content_padding=3,
            read_only=is_odds_locked,
            keyboard_type=ft.KeyboardType.NUMBER,
        )

        lock_btn = ft.IconButton(
            icon=ft.Icons.LOCK if is_odds_locked else ft.Icons.LOCK_OPEN,
            icon_color="#10B981" if is_odds_locked else "#F59E0B",
            icon_size=16,
            tooltip="点击解锁修改赔率" if is_odds_locked else "输入整数后按回车锁定",
        )

        def lock_odds_value(raw_val: str):
            raw = str(raw_val or "").strip()
            try:
                val_int = int(round(float(raw)))
                if val_int <= 0:
                    raise ValueError
            except Exception:
                notify("基准赔率请输入大于 0 的整数", "#EF4444")
                return
            LottoDatabase.set_config(odds_key, str(val_int))
            LottoDatabase.set_config(odds_lock_key, "1")
            odds_field.value = str(val_int)
            odds_field.read_only = True
            odds_field.border_color = "#10B981"
            lock_btn.icon = ft.Icons.LOCK
            lock_btn.icon_color = "#10B981"
            notify(f"🔒 基准赔率已锁定为 1:{val_int}")

        def on_toggle_lock(_):
            if odds_field.read_only:
                odds_field.read_only = False
                odds_field.border_color = "#F59E0B"
                lock_btn.icon = ft.Icons.LOCK_OPEN
                lock_btn.icon_color = "#F59E0B"
                LottoDatabase.set_config(odds_lock_key, "0")
                notify("🔓 基准赔率已解锁，修改后按回车即可锁定", "#F59E0B")
            else:
                lock_odds_value(odds_field.value)

        odds_field.on_submit = lambda e: lock_odds_value(e.control.value)
        lock_btn.on_click = on_toggle_lock

        def switch_source(src: str):
            if state["source"] == src:
                return
            state["source"] = src
            state["pool_page"] = 0
            if state["auto_sync"]:
                run_sync_and_settle(show_toast=False)
            render_view()

        source_switcher = ft.Container(
            content=ft.Row(
                [
                    make_segmented_pill("澳门彩", state["source"] == "am", "#2563EB", lambda _: switch_source("am")),
                    make_segmented_pill("香港彩", state["source"] == "hk", "#059669", lambda _: switch_source("hk")),
                ],
                spacing=2,
                tight=True,
            ),
            bgcolor="#0B111C",
            border=ft.Border.all(1, "#283548"),
            border_radius=10,
            padding=2,
        )

        top_bar = ft.Container(
            content=ft.Column(
                [
                    ft.Row(
                        [
                            ft.Row(
                                [
                                    ft.Text("🎯 六合客户系统", size=15, weight=ft.FontWeight.BOLD, color="#F8FAFC"),
                                    ft.Container(
                                        content=ft.Text("PRO", size=9, color="#93C5FD", weight=ft.FontWeight.BOLD),
                                        bgcolor="#1E3A8A",
                                        border=ft.Border.all(1, "#3B82F6"),
                                        border_radius=5,
                                        padding=ft.Padding.symmetric(horizontal=5, vertical=1),
                                    ),
                                ],
                                spacing=6,
                            ),
                            source_switcher,
                        ],
                        alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                        vertical_alignment=ft.CrossAxisAlignment.CENTER,
                    ),
                    ft.Row(
                        [
                            ft.Text("赔率 1:", color="#F59E0B", size=11, weight=ft.FontWeight.BOLD),
                            odds_field,
                            lock_btn,
                            make_mini_btn(
                                "同步官网并验奖",
                                "#059669",
                                on_sync_click,
                                border_col="#10B981",
                                icon=ft.Icons.SYNC,
                                v_pad=7,
                                expand=True,
                            ),
                        ],
                        spacing=4,
                        vertical_alignment=ft.CrossAxisAlignment.CENTER,
                    ),
                    status_text,
                ],
                spacing=6,
            ),
            gradient=ft.LinearGradient(
                begin=ft.Alignment(0, -1),
                end=ft.Alignment(0, 1),
                colors=["#1B263B", "#0E1522"],
            ),
            border=ft.Border.all(1, "#273549"),
            border_radius=14,
            padding=ft.Padding.symmetric(horizontal=11, vertical=8),
            shadow=CARD_SHADOW,
        )

        # ======================================================================
        # 页面 0: 开奖数据
        # ======================================================================
        def build_tab_draw_data():
            pool_df = df
            if not df.empty and state["pool_search"].strip():
                kw = state["pool_search"].strip()
                mask = df.apply(lambda r: kw in " ".join(str(v) for v in r.values), axis=1)
                pool_df = df[mask]

            total_pool = len(pool_df)
            p_size = state["pool_size"]
            max_page = max(0, (total_pool - 1) // p_size) if total_pool > 0 else 0
            cur_page = min(state["pool_page"], max_page)
            state["pool_page"] = cur_page

            pool_cards = []
            if not pool_df.empty:
                slice_df = pool_df.iloc[cur_page * p_size : (cur_page + 1) * p_size]
                for _, r in slice_df.iterrows():
                    info = extract_draw_row(r)
                    flat_balls = []
                    for idx in range(6):
                        f_num = info["flat_nums"][idx] if idx < len(info["flat_nums"]) else 0
                        f_zod = info["flat_zodiacs"][idx] if idx < len(info["flat_zodiacs"]) else "—"
                        flat_balls.append(make_lotto_ball(f_num, f_zod, is_special=False, size=31))

                    sp_ball = make_lotto_ball(info["sp_num"], info["sp_zod"] or "—", is_special=True, size=32)

                    card = ft.Container(
                        content=ft.Column(
                            [
                                ft.Row(
                                    [
                                        ft.Container(
                                            content=ft.Text(f"第 {info['period_display']}", size=11, weight=ft.FontWeight.BOLD, color="#93C5FD"),
                                            bgcolor="#182234",
                                            border=ft.Border.all(1, "#283548"),
                                            border_radius=6,
                                            padding=ft.Padding.symmetric(horizontal=7, vertical=2),
                                        ),
                                        ft.Text(info["draw_date"], size=11, color="#64748B"),
                                    ],
                                    alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                                ),
                                ft.Row(
                                    [
                                        ft.Row(flat_balls, spacing=5),
                                        ft.Container(width=1, height=40, bgcolor="#334155"),
                                        sp_ball,
                                    ],
                                    alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                                    vertical_alignment=ft.CrossAxisAlignment.CENTER,
                                    scroll=ft.ScrollMode.AUTO,
                                ),
                            ],
                            spacing=7,
                        ),
                        gradient=ft.LinearGradient(
                            begin=ft.Alignment(0, -1),
                            end=ft.Alignment(0, 1),
                            colors=["#172030", "#101622"],
                        ),
                        border=ft.Border.all(1, "#243247"),
                        border_radius=13,
                        padding=10,
                        shadow=CARD_SHADOW,
                    )
                    pool_cards.append(card)
            else:
                pool_cards.append(
                    ft.Container(
                        content=ft.Text("暂无开奖数据，请先点击【同步官网并验奖】", size=12, color="#64748B"),
                        bgcolor="#111824",
                        border=ft.Border.all(1, "#243247"),
                        border_radius=13,
                        padding=18,
                        alignment=ft.Alignment(0, 0),
                        shadow=CARD_SHADOW,
                    )
                )

            search_tf = ft.TextField(
                value=state["pool_search"],
                hint_text="搜索期数 / 号码 / 生肖...",
                height=34,
                text_size=12,
                content_padding=7,
                expand=True,
                on_submit=lambda e: (state.update({"pool_search": e.control.value, "pool_page": 0}), render_view()),
            )

            auto_sw = ft.Switch(
                label="切换自动同步",
                value=state["auto_sync"],
                on_change=lambda e: state.update({"auto_sync": e.control.value}),
            )

            size_pills = ft.Container(
                content=ft.Row(
                    [
                        make_segmented_pill("50", state["pool_size"] == 50, "#2563EB", lambda _: (state.update({"pool_size": 50, "pool_page": 0}), render_view())),
                        make_segmented_pill("100", state["pool_size"] == 100, "#2563EB", lambda _: (state.update({"pool_size": 100, "pool_page": 0}), render_view())),
                        make_segmented_pill("500", state["pool_size"] == 500, "#2563EB", lambda _: (state.update({"pool_size": 500, "pool_page": 0}), render_view())),
                    ],
                    spacing=2,
                    tight=True,
                ),
                bgcolor="#0D131D",
                border=ft.Border.all(1, "#283548"),
                border_radius=9,
                padding=2,
            )

            return ft.Column(
                [
                    ft.Container(
                        content=ft.Row(
                            [
                                ft.Text(
                                    f"{'澳门彩' if state['source']=='am' else '香港彩'} · 最新第 {latest_period} 期",
                                    size=12,
                                    weight=ft.FontWeight.BOLD,
                                    color="#F1F5F9",
                                ),
                                auto_sw,
                            ],
                            alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                        ),
                        gradient=ft.LinearGradient(begin=ft.Alignment(0, -1), end=ft.Alignment(0, 1), colors=["#182233", "#101723"]),
                        border=ft.Border.all(1, "#273549"),
                        border_radius=13,
                        padding=ft.Padding.symmetric(horizontal=11, vertical=5),
                        shadow=CARD_SHADOW,
                    ),
                    make_section_header("🗄️ 全量数据池", "#10B981", f"{total_pool} 期", right_action=size_pills),
                    ft.Row(
                        [
                            search_tf,
                            make_mini_btn("筛选", "#2563EB", lambda _: (state.update({"pool_search": search_tf.value, "pool_page": 0}), render_view()), border_col="#3B82F6", height=34),
                            make_mini_btn("重置", "#334155", lambda _: (state.update({"pool_search": "", "pool_page": 0}), render_view()), border_col="#475569", height=34),
                        ],
                        spacing=6,
                        vertical_alignment=ft.CrossAxisAlignment.CENTER,
                    ),
                    *pool_cards,
                    ft.Row(
                        [
                            make_mini_btn("◀ 上一页", "#1E293B", lambda _: (state.update({"pool_page": max(0, cur_page - 1)}), render_view()), border_col="#334155", disabled=cur_page <= 0),
                            ft.Text(f"第 {cur_page + 1} / {max_page + 1} 页", size=11, color="#94A3B8"),
                            make_mini_btn("下一页 ▶", "#1E293B", lambda _: (state.update({"pool_page": min(max_page, cur_page + 1)}), render_view()), border_col="#334155", disabled=cur_page >= max_page),
                        ],
                        alignment=ft.MainAxisAlignment.CENTER,
                        spacing=12,
                    ),
                    ft.Container(height=12),
                ],
                scroll=ft.ScrollMode.AUTO,
                spacing=9,
            )

        # ======================================================================
        # 页面 1: 客户录单
        # ======================================================================
        def build_tab_bet_entry():
            customers = LedgerDatabase.get_customers()
            cust_names = [c["name"] for c in customers]
            if state["selected_customer"] not in cust_names:
                state["selected_customer"] = cust_names[0] if cust_names else ""

            new_cust_tf = ft.TextField(
                hint_text="输入新客户名称 (如: 张总)",
                height=36,
                text_size=12,
                content_padding=ft.Padding.symmetric(horizontal=10, vertical=0),
                expand=True,
            )
            cust_dd = make_select_box(
                value_key=state["selected_customer"],
                options=[(n, n) for n in cust_names],
                on_select_val=lambda val: (state.update({"selected_customer": val}), render_view()),
                hint="选择当前投注客户",
                height=36,
                expand=True,
            )

            def on_save_customer(_):
                cname_new = (new_cust_tf.value or "").strip()
                if not cname_new:
                    notify("请输入客户名称后再保存", "#EF4444")
                    return

                def _confirm_save():
                    ok, msg = LedgerDatabase.add_customer(cname_new)
                    if ok:
                        state["selected_customer"] = cname_new
                        notify(msg, "#10B981")
                        render_view()
                    else:
                        notify(msg, "#EF4444")

                confirm_action_dialog(
                    "确认保存客户",
                    f"确认新增并保存投注客户【{cname_new}】？",
                    "确认保存",
                    "#059669",
                    _confirm_save,
                )

            def on_del_customer(_):
                cname = state["selected_customer"]
                if not cname:
                    notify("当前无选中客户", "#EF4444")
                    return

                def _confirm_del():
                    LedgerDatabase.delete_customer(cname)
                    state["selected_customer"] = ""
                    notify(f"已从客户列表移除 [{cname}]（历史台账保留）", "#F59E0B")
                    render_view()

                confirm_action_dialog(
                    "确认移除客户",
                    f"确定将客户【{cname}】从快捷列表中移除吗？\n（该客户已录入的历史投注台账仍会保留）",
                    "确认移除",
                    "#DC2626",
                    _confirm_del,
                )

            # ---------- 12生肖投注选择面板 ----------
            zod_num_map = get_zodiac_num_map()
            zod_period_tf = ft.TextField(value=str(default_next_period), height=36, text_size=12, content_padding=5, text_align=ft.TextAlign.CENTER, keyboard_type=ft.KeyboardType.NUMBER)
            zod_amt_tf = ft.TextField(value="10", height=36, text_size=12, content_padding=5, text_align=ft.TextAlign.CENTER, keyboard_type=ft.KeyboardType.NUMBER)
            zod_mult_tf = ft.TextField(value="1", height=36, text_size=12, content_padding=5, text_align=ft.TextAlign.CENTER, keyboard_type=ft.KeyboardType.NUMBER)
            zod_odds_tf = ft.TextField(value=str(cur_odds_int), height=36, text_size=12, content_padding=5, text_align=ft.TextAlign.CENTER, keyboard_type=ft.KeyboardType.NUMBER)
            zod_summary = ft.Text("", size=11, color="#FBBF24", weight=ft.FontWeight.BOLD)

            zod_tile_refs = {}

            def refresh_zod_summary():
                sel_z = state["selected_zodiacs"]
                codes = expand_zodiac_codes(sel_z)
                code_cnt = len(codes)
                try:
                    amt = float(zod_amt_tf.value or 0)
                    mul = float(zod_mult_tf.value or 0)
                    ods = float(zod_odds_tf.value or 0)
                except Exception:
                    amt, mul, ods = 0.0, 0.0, 0.0
                single_code = amt * mul
                total = code_cnt * single_code
                exp_pay = single_code * ods
                zod_summary.value = (
                    f"已选 {len(sel_z)} 肖({','.join(sel_z) or '未选'}) · 共 {code_cnt} 码 | "
                    f"单码 {single_code:g}元 × {code_cnt}码 = 总额 {total:,.0f}元 | 中奖派彩 {exp_pay:,.0f}元"
                )

            def toggle_zodiac(z):
                sel = state["selected_zodiacs"]
                if z in sel:
                    sel.remove(z)
                    zod_tile_refs[z].bgcolor = "#0D131D"
                    zod_tile_refs[z].border = ft.Border.all(1, "#283548")
                else:
                    sel.append(z)
                    zod_tile_refs[z].bgcolor = "#1E3A8A"
                    zod_tile_refs[z].border = ft.Border.all(2, "#60A5FA")
                refresh_zod_summary()
                page.update()

            zod_rows = []
            for r_idx in range(0, 12, 4):
                row_items = []
                for z in ZODIAC_ORDER[r_idx : r_idx + 4]:
                    is_sel = z in state["selected_zodiacs"]
                    nums_txt = ".".join(str(n).zfill(2) for n in zod_num_map.get(z, []))
                    kind_txt = "家禽" if z in POULTRY_ZODIACS else "野兽"
                    kind_col = "#34D399" if z in POULTRY_ZODIACS else "#F59E0B"
                    box = ft.Container(
                        content=ft.Column(
                            [
                                ft.Row(
                                    [
                                        ft.Text(z, size=14, weight=ft.FontWeight.BOLD, color="#F8FAFC"),
                                        ft.Text(kind_txt, size=9, weight=ft.FontWeight.BOLD, color=kind_col),
                                    ],
                                    alignment=ft.MainAxisAlignment.CENTER,
                                    spacing=3,
                                ),
                                ft.Text(nums_txt or "—", size=9, color="#94A3B8", text_align=ft.TextAlign.CENTER),
                            ],
                            alignment=ft.MainAxisAlignment.CENTER,
                            horizontal_alignment=ft.CrossAxisAlignment.CENTER,
                            spacing=2,
                        ),
                        height=54,
                        expand=True,
                        bgcolor="#1E3A8A" if is_sel else "#0D131D",
                        border=ft.Border.all(2, "#60A5FA") if is_sel else ft.Border.all(1, "#283548"),
                        border_radius=10,
                        alignment=ft.Alignment(0, 0),
                        shadow=BTN_SHADOW,
                        on_click=lambda _, zz=z: toggle_zodiac(zz),
                        ink=True,
                    )
                    zod_tile_refs[z] = box
                    row_items.append(box)
                zod_rows.append(ft.Row(row_items, spacing=6))

            for tf in (zod_amt_tf, zod_mult_tf, zod_odds_tf):
                tf.on_change = lambda _: (refresh_zod_summary(), page.update())
            refresh_zod_summary()

            def clear_zodiacs(_):
                state["selected_zodiacs"] = []
                for z, bx in zod_tile_refs.items():
                    bx.bgcolor = "#0D131D"
                    bx.border = ft.Border.all(1, "#283548")
                refresh_zod_summary()
                page.update()

            def on_submit_zodiac(_):
                cname = state["selected_customer"]
                if not cname:
                    notify("请先新增并选择投注客户", "#EF4444")
                    return
                if not state["selected_zodiacs"]:
                    notify("请至少选择 1 个生肖", "#EF4444")
                    return
                try:
                    amt = float(zod_amt_tf.value)
                    mul = float(zod_mult_tf.value)
                    ods = float(zod_odds_tf.value)
                    prd = int(zod_period_tf.value)
                    if amt <= 0 or mul <= 0 or ods <= 0 or prd <= 0:
                        raise ValueError
                except Exception:
                    notify("请检查期数、金额、倍率、赔率格式（须大于0）", "#EF4444")
                    return

                picks_copy = list(state["selected_zodiacs"])
                codes = expand_zodiac_codes(picks_copy)
                codes_str = ",".join(str(c).zfill(2) for c in codes)
                total_stake = len(codes) * amt * mul
                exp_pay = amt * mul * ods

                def _do_commit_zod():
                    tid = LedgerDatabase.create_bet_order(
                        lottery_type=state["source"],
                        customer_name=cname,
                        bet_category="zodiac",
                        targets=picks_copy,
                        base_amount=amt,
                        multiplier=mul,
                        odds=ods,
                        target_period=prd,
                    )
                    state["selected_zodiacs"] = []
                    notify(f"✔ 生肖单 #{tid} 已提交至实战看板（客户：{cname}，{len(codes)}码共{total_stake:,.0f}元）")
                    state["tab_idx"] = 2
                    render_view()

                confirm_content = ft.Column(
                    [
                        ft.Text(f"客户：{cname}  |  {'澳门彩' if state['source']=='am' else '香港彩'} · 特肖包码", size=13, color="#60A5FA", weight=ft.FontWeight.BOLD),
                        ft.Text(f"目标期数：第 {prd} 期", size=12),
                        ft.Text(f"所选生肖：{', '.join(picks_copy)}（{len(picks_copy)}肖 · 展开 {len(codes)} 码）", size=12),
                        ft.Text(f"展开号码：{codes_str}", size=11, color="#9CA3AF"),
                        ft.Text(f"单码 {amt:g} 元 × {mul:g} 倍 | 赔率 1:{ods:g}", size=12),
                        ft.Text(f"本次总投注：{total_stake:,.0f} 元 | 中奖派彩：{exp_pay:,.0f} 元", size=13, color="#FBBF24", weight=ft.FontWeight.BOLD),
                    ],
                    tight=True,
                    spacing=5,
                )
                confirm_action_dialog("确认提交生肖注单", confirm_content, "确认提交", "#2563EB", _do_commit_zod)

            zodiac_panel = ft.Container(
                content=ft.Column(
                    [
                        make_section_header(
                            "🐲 12生肖投注选择面板（按码数计注）",
                            "#60A5FA",
                            right_action=make_mini_btn("清空", "#334155", clear_zodiacs, border_col="#475569", h_pad=9, v_pad=4),
                        ),
                        *zod_rows,
                        ft.Row(
                            [
                                make_labeled_control("目标期数", zod_period_tf),
                                make_labeled_control("单码金额", zod_amt_tf),
                                make_labeled_control("投注倍率", zod_mult_tf),
                                make_labeled_control("赔率", zod_odds_tf),
                            ],
                            spacing=6,
                        ),
                        ft.Container(content=zod_summary, bgcolor="#0D131D", border=ft.Border.all(1, "#1E293B"), padding=8, border_radius=9),
                        make_mini_btn("📥 生肖投注提交至【实战看板】", "#2563EB", on_submit_zodiac, border_col="#3B82F6", v_pad=8, expand=True),
                    ],
                    spacing=8,
                ),
                gradient=ft.LinearGradient(begin=ft.Alignment(0, -1), end=ft.Alignment(0, 1), colors=["#182233", "#101723"]),
                border=ft.Border.all(1, "#273549"),
                border_radius=14,
                padding=11,
                shadow=CARD_SHADOW,
            )

            # ---------- 49个号码盘 (质感圆球) ----------
            num_period_tf = ft.TextField(value=str(default_next_period), height=36, text_size=12, content_padding=5, text_align=ft.TextAlign.CENTER, keyboard_type=ft.KeyboardType.NUMBER)
            num_amt_tf = ft.TextField(value="50", height=36, text_size=12, content_padding=5, text_align=ft.TextAlign.CENTER, keyboard_type=ft.KeyboardType.NUMBER)
            num_mult_tf = ft.TextField(value="1", height=36, text_size=12, content_padding=5, text_align=ft.TextAlign.CENTER, keyboard_type=ft.KeyboardType.NUMBER)
            num_odds_tf = ft.TextField(value=str(cur_odds_int), height=36, text_size=12, content_padding=5, text_align=ft.TextAlign.CENTER, keyboard_type=ft.KeyboardType.NUMBER)
            num_summary = ft.Text("", size=11, color="#10B981", weight=ft.FontWeight.BOLD)

            num_tile_refs = {}

            def style_num_ball(ball_ctrl, n_int: int, is_sel: bool):
                hi, mid, lo, rim = get_wave_gradient_colors(n_int)
                if is_sel:
                    ball_ctrl.gradient = ft.LinearGradient(
                        begin=ft.Alignment(-0.8, -0.8),
                        end=ft.Alignment(0.8, 0.8),
                        colors=["#FDE68A", "#F59E0B", "#B45309"],
                    )
                    ball_ctrl.border = ft.Border.all(2.5, "#FFFFFF")
                else:
                    ball_ctrl.gradient = ft.LinearGradient(
                        begin=ft.Alignment(-0.8, -0.8),
                        end=ft.Alignment(0.8, 0.8),
                        colors=[hi, mid, lo],
                    )
                    ball_ctrl.border = ft.Border.all(1.5, rim)

            def refresh_num_summary():
                cnt = len(state["selected_numbers"])
                try:
                    amt = float(num_amt_tf.value or 0)
                    mul = float(num_mult_tf.value or 0)
                    ods = float(num_odds_tf.value or 0)
                except Exception:
                    amt, mul, ods = 0.0, 0.0, 0.0
                total = cnt * amt * mul
                exp_pay = amt * mul * ods
                preview = ",".join(state["selected_numbers"][:8]) + ("…" if cnt > 8 else "")
                num_summary.value = (
                    f"已选 {cnt} 码: {preview or '未选择'} | "
                    f"总额 {total:,.0f}元 | 中特码派彩 {exp_pay:,.0f}元"
                )

            def toggle_number(n_str):
                sel = state["selected_numbers"]
                num_i = int(n_str)
                if n_str in sel:
                    sel.remove(n_str)
                    style_num_ball(num_tile_refs[n_str], num_i, False)
                else:
                    sel.append(n_str)
                    sel.sort()
                    style_num_ball(num_tile_refs[n_str], num_i, True)
                refresh_num_summary()
                page.update()

            num_rows = []
            for start in range(1, 50, 7):
                row_items = []
                for n in range(start, min(50, start + 7)):
                    n_str = str(n).zfill(2)
                    is_sel = n_str in state["selected_numbers"]
                    ball = ft.Container(
                        content=ft.Text(n_str, size=13, weight=ft.FontWeight.BOLD, color="#FFFFFF"),
                        width=37,
                        height=37,
                        border_radius=18.5,
                        alignment=ft.Alignment(0, 0),
                        shadow=BTN_SHADOW,
                        on_click=lambda _, ns=n_str: toggle_number(ns),
                        ink=True,
                    )
                    style_num_ball(ball, n, is_sel)
                    num_tile_refs[n_str] = ball
                    row_items.append(ft.Container(content=ball, expand=True, alignment=ft.Alignment(0, 0)))
                num_rows.append(ft.Row(row_items, spacing=4))

            for tf in (num_amt_tf, num_mult_tf, num_odds_tf):
                tf.on_change = lambda _: (refresh_num_summary(), page.update())
            refresh_num_summary()

            def clear_numbers(_):
                state["selected_numbers"] = []
                for n_str, bx in num_tile_refs.items():
                    style_num_ball(bx, int(n_str), False)
                refresh_num_summary()
                page.update()

            def on_submit_numbers(_):
                cname = state["selected_customer"]
                if not cname:
                    notify("请先新增并选择投注客户", "#EF4444")
                    return
                if not state["selected_numbers"]:
                    notify("请至少选择 1 个号码", "#EF4444")
                    return
                try:
                    amt = float(num_amt_tf.value)
                    mul = float(num_mult_tf.value)
                    ods = float(num_odds_tf.value)
                    prd = int(num_period_tf.value)
                    if amt <= 0 or mul <= 0 or ods <= 0 or prd <= 0:
                        raise ValueError
                except Exception:
                    notify("请检查期数、金额、倍率、赔率格式（须大于0）", "#EF4444")
                    return

                picks_copy = list(state["selected_numbers"])
                total_stake = len(picks_copy) * amt * mul
                exp_pay = amt * mul * ods

                def _do_commit_num():
                    tid = LedgerDatabase.create_bet_order(
                        lottery_type=state["source"],
                        customer_name=cname,
                        bet_category="number",
                        targets=picks_copy,
                        base_amount=amt,
                        multiplier=mul,
                        odds=ods,
                        target_period=prd,
                    )
                    state["selected_numbers"] = []
                    notify(f"✔ 号码单 #{tid} 已提交至实战看板（客户：{cname}）")
                    state["tab_idx"] = 2
                    render_view()

                confirm_content = ft.Column(
                    [
                        ft.Text(f"客户：{cname}  |  {'澳门彩' if state['source']=='am' else '香港彩'} · 特码", size=13, color="#10B981", weight=ft.FontWeight.BOLD),
                        ft.Text(f"目标期数：第 {prd} 期", size=12),
                        ft.Text(f"所选号码：{', '.join(picks_copy)}（共 {len(picks_copy)} 码）", size=12),
                        ft.Text(f"单码 {amt:g} 元 × {mul:g} 倍 | 赔率 1:{ods:g}", size=12),
                        ft.Text(f"本次总投注：{total_stake:,.0f} 元 | 中1码派彩：{exp_pay:,.0f} 元", size=13, color="#FBBF24", weight=ft.FontWeight.BOLD),
                    ],
                    tight=True,
                    spacing=5,
                )
                confirm_action_dialog("确认提交号码注单", confirm_content, "确认提交", "#059669", _do_commit_num)

            number_panel = ft.Container(
                content=ft.Column(
                    [
                        make_section_header(
                            "🔢 49个号码投注盘（质感圆球）",
                            "#10B981",
                            right_action=make_mini_btn("清空", "#334155", clear_numbers, border_col="#475569", h_pad=9, v_pad=4),
                        ),
                        *num_rows,
                        ft.Row(
                            [
                                make_labeled_control("目标期数", num_period_tf),
                                make_labeled_control("单码金额", num_amt_tf),
                                make_labeled_control("投注倍率", num_mult_tf),
                                make_labeled_control("赔率", num_odds_tf),
                            ],
                            spacing=6,
                        ),
                        ft.Container(content=num_summary, bgcolor="#0D131D", border=ft.Border.all(1, "#1E293B"), padding=8, border_radius=9),
                        make_mini_btn("📥 号码投注提交至【实战看板】", "#059669", on_submit_numbers, border_col="#10B981", v_pad=8, expand=True),
                    ],
                    spacing=8,
                ),
                gradient=ft.LinearGradient(begin=ft.Alignment(0, -1), end=ft.Alignment(0, 1), colors=["#182233", "#101723"]),
                border=ft.Border.all(1, "#273549"),
                border_radius=14,
                padding=11,
                shadow=CARD_SHADOW,
            )

            return ft.Column(
                [
                    ft.Container(
                        content=ft.Column(
                            [
                                make_section_header("👤 投注客户档案管理", "#FBBF24", f"{len(cust_names)} 位"),
                                ft.Column(
                                    [
                                        ft.Text("新增客户", size=11, color="#94A3B8", weight=ft.FontWeight.BOLD),
                                        ft.Row(
                                            [
                                                new_cust_tf,
                                                make_mini_btn("保存客户", "#059669", on_save_customer, border_col="#10B981", width=78, height=36),
                                            ],
                                            spacing=8,
                                            vertical_alignment=ft.CrossAxisAlignment.CENTER,
                                        ),
                                    ],
                                    spacing=4,
                                ),
                                ft.Column(
                                    [
                                        ft.Text("当前投注客户", size=11, color="#94A3B8", weight=ft.FontWeight.BOLD),
                                        ft.Row(
                                            [
                                                cust_dd,
                                                make_mini_btn("移除客户", "#991B1B", on_del_customer, border_col="#DC2626", fg="#FCA5A5", width=78, height=36),
                                            ],
                                            spacing=8,
                                            vertical_alignment=ft.CrossAxisAlignment.CENTER,
                                        ),
                                    ],
                                    spacing=4,
                                ),
                            ],
                            spacing=8,
                        ),
                        gradient=ft.LinearGradient(begin=ft.Alignment(0, -1), end=ft.Alignment(0, 1), colors=["#182233", "#101723"]),
                        border=ft.Border.all(1, "#334155"),
                        border_radius=14,
                        padding=11,
                        shadow=CARD_SHADOW,
                    ),
                    zodiac_panel,
                    number_panel,
                    ft.Container(height=12),
                ],
                scroll=ft.ScrollMode.AUTO,
                spacing=11,
            )

        # ======================================================================
        # 页面 2: 实战看板
        # ======================================================================
        def open_chase_confirm_dialog(task: dict):
            t_details = LedgerDatabase.get_task_details(int(task["id"]))
            last_d = t_details[-1] if t_details else None
            if not last_d:
                return

            targets_txt = format_targets(task["targets_json"], 40)
            is_zod = task["bet_category"] == "zodiac"
            cat_lbl = f"特肖({task['unit_count']}码)" if is_zod else f"特码({task['unit_count']}码)"
            is_awaiting = task["status"] == "awaiting_confirm"

            if is_awaiting:
                prev_mult = float(last_d["multiplier"])
                suggested_mult = round(prev_mult * 2, 2)
                suggested_period = max(default_next_period, int(last_d["target_period"]) + 1)

                prd_tf = ft.TextField(value=str(suggested_period), height=36, text_size=12, content_padding=6, keyboard_type=ft.KeyboardType.NUMBER)
                mult_tf = ft.TextField(value=f"{suggested_mult:g}", height=36, text_size=12, content_padding=6, border_color="#F59E0B", keyboard_type=ft.KeyboardType.NUMBER)
                amt_tf = ft.TextField(value=f"{float(task['base_amount']):g}", height=36, text_size=12, content_padding=6, keyboard_type=ft.KeyboardType.NUMBER)
                ods_tf = ft.TextField(value=f"{float(task['odds']):g}", height=36, text_size=12, content_padding=6, keyboard_type=ft.KeyboardType.NUMBER)
                calc_preview = ft.Text("", size=11, color="#10B981", weight=ft.FontWeight.BOLD)

                def update_calc(_=None):
                    try:
                        m = float(mult_tf.value or 0)
                        a = float(amt_tf.value or 0)
                        o = float(ods_tf.value or 0)
                        uc = int(task["unit_count"])
                        next_stake = uc * a * m
                        new_cum = float(task["total_cost"]) + next_stake
                        exp_pay = a * m * o
                        exp_net = exp_pay - new_cum
                        calc_preview.value = (
                            f"第 {int(task['current_stage'])+1} 期投入 ({uc}码): {next_stake:,.0f} 元\n"
                            f"追号累计总成本: {new_cum:,.0f} 元\n"
                            f"中奖预计派彩: {exp_pay:,.0f} 元 | 净盈亏: {exp_net:+,.0f} 元"
                        )
                    except Exception:
                        calc_preview.value = "请输入有效数字"
                    page.update()

                for tf in (mult_tf, amt_tf, ods_tf):
                    tf.on_change = update_calc
                update_calc()

                def on_confirm_next(_):
                    try:
                        np = int(prd_tf.value)
                        nm = float(mult_tf.value)
                        na = float(amt_tf.value)
                        no = float(ods_tf.value)
                        if np <= 0 or nm <= 0 or na <= 0 or no <= 0:
                            raise ValueError
                    except Exception:
                        notify("请填写正确的期数、倍率、金额与赔率", "#EF4444")
                        return
                    LedgerDatabase.confirm_next_stage(int(task["id"]), np, nm, na, no)
                    close_dialog(dlg)
                    notify(f"✔ 任务 #{task['id']} 已生成第 {int(task['current_stage'])+1} 期挂单（倍率 {nm:g}x）")
                    render_view()

                def on_stop_chase(_):
                    LedgerDatabase.stop_task(int(task["id"]))
                    close_dialog(dlg)
                    notify(f"已终止任务 #{task['id']} 的后续追号", "#F59E0B")
                    render_view()

                dlg = ft.AlertDialog(
                    modal=True,
                    scrollable=True,
                    inset_padding=ft.Padding.symmetric(horizontal=14, vertical=10),
                    title_padding=ft.Padding.only(left=16, top=12, right=16, bottom=4),
                    content_padding=ft.Padding.only(left=16, top=4, right=16, bottom=8),
                    actions_padding=ft.Padding.only(left=16, top=0, right=16, bottom=12),
                    title=ft.Text(f"追号确认 · 第 {int(task['current_stage'])+1} 期下注", size=15, weight=ft.FontWeight.BOLD),
                    content=ft.Column(
                        [
                            ft.Text(f"#{task['id']} | {task['customer_name']} | {cat_lbl} | {targets_txt}", size=12, color="#60A5FA", weight=ft.FontWeight.BOLD),
                            ft.Text(
                                f"第{task['current_stage']}期({last_d['target_period']})未中 · {prev_mult:g}x · 已投 {float(task['total_cost']):,.0f} 元",
                                size=11,
                                color="#EF4444",
                            ),
                            ft.Row([make_labeled_control("下期期数", prd_tf), make_labeled_control("修正投注倍率", mult_tf)], spacing=8),
                            ft.Row([make_labeled_control("单码金额", amt_tf), make_labeled_control("赔率", ods_tf)], spacing=8),
                            ft.Container(content=calc_preview, bgcolor="#0D131D", padding=8, border_radius=8),
                        ],
                        tight=True,
                        spacing=6,
                    ),
                    actions=[
                        ft.Row(
                            [
                                make_mini_btn("终止追号", "#475569", on_stop_chase, expand=True, v_pad=8),
                                make_mini_btn("取消", "#334155", lambda _: close_dialog(dlg), expand=True, v_pad=8),
                                make_mini_btn("✅ 确认下期", "#059669", on_confirm_next, border_col="#10B981", expand=True, v_pad=8),
                            ],
                            spacing=6,
                        )
                    ],
                )
                open_dialog(dlg)
            else:
                prd_tf = ft.TextField(value=str(last_d["target_period"]), height=36, text_size=12, content_padding=6, keyboard_type=ft.KeyboardType.NUMBER)
                mult_tf = ft.TextField(value=f"{float(last_d['multiplier']):g}", height=36, text_size=12, content_padding=6, border_color="#F59E0B", keyboard_type=ft.KeyboardType.NUMBER)
                amt_tf = ft.TextField(value=f"{float(last_d['base_amount']):g}", height=36, text_size=12, content_padding=6, keyboard_type=ft.KeyboardType.NUMBER)
                ods_tf = ft.TextField(value=f"{float(last_d['odds']):g}", height=36, text_size=12, content_padding=6, keyboard_type=ft.KeyboardType.NUMBER)
                calc_preview = ft.Text("", size=11, color="#10B981", weight=ft.FontWeight.BOLD)

                prev_sunk = max(0.0, float(task["total_cost"]) - float(last_d["total_stake"]))

                def update_pending_calc(_=None):
                    try:
                        m = float(mult_tf.value or 0)
                        a = float(amt_tf.value or 0)
                        o = float(ods_tf.value or 0)
                        uc = int(task["unit_count"])
                        cur_stake = uc * a * m
                        new_cum = prev_sunk + cur_stake
                        exp_pay = a * m * o
                        exp_net = exp_pay - new_cum
                        calc_preview.value = (
                            f"当期挂单投入 ({uc}码): {cur_stake:,.0f} 元\n"
                            f"任务累计总投入: {new_cum:,.0f} 元\n"
                            f"若中奖预计派彩: {exp_pay:,.0f} 元 | 净盈亏: {exp_net:+,.0f} 元"
                        )
                    except Exception:
                        calc_preview.value = "请输入有效数字"
                    page.update()

                for tf in (mult_tf, amt_tf, ods_tf):
                    tf.on_change = update_pending_calc
                update_pending_calc()

                def on_save_edit(_):
                    try:
                        np = int(prd_tf.value)
                        nm = float(mult_tf.value)
                        na = float(amt_tf.value)
                        no = float(ods_tf.value)
                        if np <= 0 or nm <= 0 or na <= 0 or no <= 0:
                            raise ValueError
                    except Exception:
                        notify("请输入有效数字", "#EF4444")
                        return
                    LedgerDatabase.update_pending_detail(int(last_d["id"]), np, nm, na, no)
                    close_dialog(dlg)
                    notify(f"✔ 已更新任务 #{task['id']} 当期挂单信息")
                    render_view()

                stage_note = (
                    f"第{last_d['stage_no']}期挂单（前{int(last_d['stage_no'])-1}期未中 · 往期成本 {prev_sunk:,.0f} 元）"
                    if int(last_d["stage_no"]) > 1
                    else "第1期挂单（待开奖自动验奖）"
                )

                dlg = ft.AlertDialog(
                    modal=True,
                    scrollable=True,
                    inset_padding=ft.Padding.symmetric(horizontal=14, vertical=10),
                    title_padding=ft.Padding.only(left=16, top=12, right=16, bottom=4),
                    content_padding=ft.Padding.only(left=16, top=4, right=16, bottom=8),
                    actions_padding=ft.Padding.only(left=16, top=0, right=16, bottom=12),
                    title=ft.Text(f"挂单任务确认 · #{task['id']}", size=15, weight=ft.FontWeight.BOLD),
                    content=ft.Column(
                        [
                            ft.Text(f"{task['customer_name']} | {cat_lbl} | 第{last_d['stage_no']}期 | {targets_txt}", size=12, color="#60A5FA", weight=ft.FontWeight.BOLD),
                            ft.Text(stage_note, size=11, color="#FBBF24"),
                            ft.Row([make_labeled_control("当期期数", prd_tf), make_labeled_control("修正倍率", mult_tf)], spacing=8),
                            ft.Row([make_labeled_control("单码金额", amt_tf), make_labeled_control("赔率", ods_tf)], spacing=8),
                            ft.Container(content=calc_preview, bgcolor="#0D131D", padding=8, border_radius=8),
                        ],
                        tight=True,
                        spacing=6,
                    ),
                    actions=[
                        ft.Row(
                            [
                                make_mini_btn("关闭", "#334155", lambda _: close_dialog(dlg), expand=True, v_pad=8),
                                make_mini_btn("保存倍率修改", "#059669", on_save_edit, border_col="#10B981", expand=True, v_pad=8),
                            ],
                            spacing=8,
                        )
                    ],
                )
                open_dialog(dlg)

        def build_tab_live_board():
            scope_lot = state["source"] if state["board_scope"] == "cur_lot" else "all"
            scope_lbl = "当前彩种" if state["board_scope"] == "cur_lot" else "全彩种(澳+港)"

            all_details = LedgerDatabase.get_details(lottery_type=scope_lot)
            all_tasks = LedgerDatabase.get_tasks(lottery_type=scope_lot)
            saved_custs = {c["name"] for c in LedgerDatabase.get_customers()}
            cust_opts = ["全部"] + sorted(list(saved_custs | {d["customer_name"] for d in all_details}))
            if state["board_cust"] not in cust_opts:
                state["board_cust"] = "全部"

            filtered_details = [d for d in all_details if state["board_cust"] == "全部" or d["customer_name"] == state["board_cust"]]
            filtered_tasks = [t for t in all_tasks if state["board_cust"] == "全部" or t["customer_name"] == state["board_cust"]]

            settled_d = [d for d in filtered_details if d["status"] in ("won", "lost")]
            pending_d = [d for d in filtered_details if d["status"] == "pending"]
            sum_stake = sum(float(d["total_stake"]) for d in settled_d)
            sum_payout = sum(float(d["payout"]) for d in settled_d)
            sum_net = round(sum_payout - sum_stake, 2)
            pending_amt = sum(float(d["total_stake"]) for d in pending_d)
            win_cnt = sum(1 for d in settled_d if d["status"] == "won")
            win_rate = (win_cnt / len(settled_d) * 100) if settled_d else 0.0

            summary_cards = ft.Column(
                [
                    ft.Row(
                        [
                            make_kpi_card("已结算总投注", f"{sum_stake:,.0f} 元", f"已结算 {len(settled_d)} 笔", "#60A5FA"),
                            make_kpi_card("累计中奖派彩", f"{sum_payout:,.0f} 元", f"命中 {win_cnt} 笔 ({win_rate:.1f}%)", "#FBBF24"),
                        ],
                        spacing=8,
                    ),
                    ft.Row(
                        [
                            make_kpi_card("客户净盈亏", f"{sum_net:+,.0f} 元", "派彩 - 已结本金", "#10B981" if sum_net >= 0 else "#EF4444"),
                            make_kpi_card("当期在途挂单", f"{pending_amt:,.0f} 元", f"待开奖 {len(pending_d)} 笔", "#A78BFA"),
                        ],
                        spacing=8,
                    ),
                ],
                spacing=8,
            )

            def on_manual_auto_settle(_):
                settled, w, l = LedgerDatabase.auto_settle_pending(state["source"], df)
                if settled == 0:
                    notify("暂无可自动匹配开奖数据的挂单，请先同步最新官网期数", "#F59E0B")
                else:
                    notify(f"⚡ 自动验奖完成：结算 {settled} 笔（中奖 {w} / 未中 {l}）", "#10B981")
                    render_view()

            def confirm_delete_detail(d: dict):
                cat_lbl = f"特肖({d['unit_count']}码)" if d["bet_category"] == "zodiac" else f"特码({d['unit_count']}码)"
                confirm_action_dialog(
                    "确认删除挂单流水",
                    ft.Column(
                        [
                            ft.Text(f"流水号：#{d['task_id']}-S{d['stage_no']}  |  客户：{d['customer_name']}", size=13, color="#FBBF24", weight=ft.FontWeight.BOLD),
                            ft.Text(f"期数：第 {d['target_period']} 期 · {cat_lbl}", size=12),
                            ft.Text(f"投注内容：{format_targets(d['targets_json'], 30)}", size=12),
                            ft.Text(f"当期金额：{float(d['total_stake']):,.0f} 元", size=12, color="#EF4444"),
                            ft.Text("删除后将同步重算主单据累计金额，是否继续？", size=11, color="#9CA3AF"),
                        ],
                        tight=True,
                        spacing=4,
                    ),
                    "确认删除",
                    "#DC2626",
                    lambda: (LedgerDatabase.delete_detail(int(d["id"])), notify(f"已删除流水 #{d['id']}", "#F59E0B"), render_view()),
                )

            def confirm_delete_task(t: dict):
                confirm_action_dialog(
                    "确认删除追号任务",
                    f"确定删除客户【{t['customer_name']}】的任务 #{t['id']}（含全部期次流水，累计 {float(t['total_cost']):,.0f} 元）吗？",
                    "确认删除",
                    "#DC2626",
                    lambda: (LedgerDatabase.delete_task(int(t["id"])), notify(f"已删除追号任务 #{t['id']}", "#F59E0B"), render_view()),
                )

            def confirm_batch_clear_tasks(task_list: list, sec_title: str):
                if not task_list:
                    return
                total_c = sum(float(t["total_cost"]) for t in task_list)
                confirm_action_dialog(
                    f"一键清除 · {sec_title}",
                    ft.Column(
                        [
                            ft.Text(f"范围：{scope_lbl} | 客户：{state['board_cust']}", size=12, color="#60A5FA", weight=ft.FontWeight.BOLD),
                            ft.Text(f"即将永久删除 {len(task_list)} 个实盘跟踪任务及其全部关联期次流水（累计投入 {total_c:,.0f} 元）。", size=12, color="#FCA5A5"),
                            ft.Text("此操作不可恢复，是否确认清除？", size=11, color="#9CA3AF"),
                        ],
                        tight=True,
                        spacing=5,
                    ),
                    "确认清除",
                    "#DC2626",
                    lambda: (
                        LedgerDatabase.delete_tasks_by_ids([int(t["id"]) for t in task_list]),
                        notify(f"已一键清除 {len(task_list)} 个{sec_title}记录", "#F59E0B"),
                        render_view(),
                    ),
                )

            def confirm_batch_clear_details(detail_list: list, sec_title: str, extra_desc: str = ""):
                if not detail_list:
                    return
                tot_s = sum(float(d["total_stake"]) for d in detail_list)
                confirm_action_dialog(
                    f"一键清除 · {sec_title}",
                    ft.Column(
                        [
                            ft.Text(f"范围：{scope_lbl} | 客户：{state['board_cust']}", size=12, color="#60A5FA", weight=ft.FontWeight.BOLD),
                            ft.Text(f"{extra_desc + '，' if extra_desc else ''}即将永久删除 {len(detail_list)} 笔流水记录（涉及金额 {tot_s:,.0f} 元）。", size=12, color="#FCA5A5"),
                            ft.Text("删除后将同步重算主单据与汇总，且不可恢复，是否确认？", size=11, color="#9CA3AF"),
                        ],
                        tight=True,
                        spacing=5,
                    ),
                    "确认清除",
                    "#DC2626",
                    lambda: (
                        LedgerDatabase.delete_details_by_ids([int(d["id"]) for d in detail_list]),
                        notify(f"已一键清除 {len(detail_list)} 笔{sec_title}记录", "#F59E0B"),
                        render_view(),
                    ),
                )

            sub_idx = state["board_subtab"]
            sub_switcher = ft.Container(
                content=ft.Row(
                    [
                        ft.Container(
                            content=ft.Text("📌 实盘跟踪与挂单", size=12, weight=ft.FontWeight.BOLD, color="white" if sub_idx == 0 else "#94A3B8", max_lines=1),
                            bgcolor="#2563EB" if sub_idx == 0 else "transparent",
                            border_radius=9,
                            height=33,
                            expand=True,
                            alignment=ft.Alignment(0, 0),
                            on_click=lambda _: (state.update({"board_subtab": 0}), render_view()),
                            ink=True,
                        ),
                        ft.Container(
                            content=ft.Text("📑 客户汇总与月历", size=12, weight=ft.FontWeight.BOLD, color="white" if sub_idx == 1 else "#94A3B8", max_lines=1),
                            bgcolor="#059669" if sub_idx == 1 else "transparent",
                            border_radius=9,
                            height=33,
                            expand=True,
                            alignment=ft.Alignment(0, 0),
                            on_click=lambda _: (state.update({"board_subtab": 1}), render_view()),
                            ink=True,
                        ),
                    ],
                    spacing=4,
                ),
                bgcolor="#0D131D",
                border=ft.Border.all(1, "#273549"),
                border_radius=11,
                padding=3,
                shadow=BTN_SHADOW,
            )

            sub_sections = []
            if sub_idx == 0:
                active_tasks = [
                    t for t in filtered_tasks
                    if t["status"] in ("active_pending", "awaiting_confirm", "won_pending_archive")
                ]

                track_cards = []
                for t in active_tasks:
                    lot_lbl = "澳门" if t["lottery_type"] == "am" else "香港"
                    cat_lbl = f"特肖({t['unit_count']}码)" if t["bet_category"] == "zodiac" else f"特码({t['unit_count']}码)"
                    t_status = t["status"]
                    targets_full = format_targets(t["targets_json"], 28)

                    if t_status == "won_pending_archive":
                        st_badge = make_status_pill(f"🎉 已中奖 · 派{float(t['total_payout']):,.0f}元", "#10B981", "#064E3B")
                        accent_border = "#059669"
                        btns = [
                            make_mini_btn(
                                "🏆 中奖归档",
                                "#059669",
                                lambda _, tk=t: (
                                    LedgerDatabase.archive_won_task(int(tk["id"])),
                                    notify(f"🏆 任务 #{tk['id']} 已中奖归档，并自动清除该项挂单", "#10B981"),
                                    render_view(),
                                ),
                                border_col="#10B981",
                                h_pad=10,
                                v_pad=5,
                            ),
                        ]
                    elif t_status == "awaiting_confirm":
                        st_badge = make_status_pill(f"第{t['current_stage']}期未中 · 待确认", "#F59E0B", "#451A03")
                        accent_border = "#B45309"
                        btns = [
                            make_mini_btn("确认下期", "#059669", lambda _, tk=t: open_chase_confirm_dialog(tk), border_col="#10B981", h_pad=10, v_pad=5),
                            make_mini_btn("删除", "#991B1B", lambda _, tk=t: confirm_delete_task(tk), border_col="#DC2626", fg="#FCA5A5", h_pad=10, v_pad=5),
                        ]
                    else:
                        st_badge = make_status_pill(f"第{t['current_stage']}期 · 待开奖", "#60A5FA", "#172554")
                        accent_border = "#283548"
                        btns = [
                            make_mini_btn("确认/调倍", "#2563EB", lambda _, tk=t: open_chase_confirm_dialog(tk), border_col="#3B82F6", h_pad=10, v_pad=5),
                            make_mini_btn("删除", "#991B1B", lambda _, tk=t: confirm_delete_task(tk), border_col="#DC2626", fg="#FCA5A5", h_pad=10, v_pad=5),
                        ]

                    track_cards.append(
                        ft.Container(
                            content=ft.Column(
                                [
                                    ft.Row(
                                        [
                                            ft.Row(
                                                [
                                                    ft.Text(f"#{t['id']}", size=12, weight=ft.FontWeight.BOLD, color="#60A5FA"),
                                                    ft.Text(t["customer_name"], size=13, weight=ft.FontWeight.BOLD, color="#F8FAFC"),
                                                    ft.Container(
                                                        content=ft.Text(f"{lot_lbl}·{cat_lbl}", size=10, color="#CBD5E1"),
                                                        bgcolor="#182234",
                                                        border_radius=6,
                                                        padding=ft.Padding.symmetric(horizontal=6, vertical=2),
                                                    ),
                                                ],
                                                spacing=6,
                                            ),
                                            st_badge,
                                        ],
                                        alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                                        vertical_alignment=ft.CrossAxisAlignment.CENTER,
                                    ),
                                    ft.Row(
                                        [
                                            ft.Text(f"目标：{targets_full}", size=12, color="#CBD5E1", expand=True),
                                            ft.Text(f"第{t['current_period']}期 · 累计 {float(t['total_cost']):,.0f}元", size=11, weight=ft.FontWeight.BOLD, color="#FBBF24"),
                                        ],
                                        alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                                    ),
                                    ft.Row(btns, alignment=ft.MainAxisAlignment.END, spacing=6),
                                ],
                                spacing=6,
                            ),
                            bgcolor="#0D131D",
                            border=ft.Border.all(1, accent_border),
                            border_radius=11,
                            padding=10,
                            shadow=BTN_SHADOW,
                        )
                    )
                if not track_cards:
                    track_cards.append(
                        ft.Container(
                            content=ft.Text("暂无进行中或待归档的实盘任务", size=12, color="#64748B"),
                            bgcolor="#0D131D",
                            border=ft.Border.all(1, "#1E293B"),
                            border_radius=10,
                            padding=14,
                            alignment=ft.Alignment(0, 0),
                        )
                    )

                pending_cards = []
                for d in pending_d:
                    lot_lbl = "澳门" if d["lottery_type"] == "am" else "香港"
                    cat_lbl = f"特肖({d['unit_count']}码)" if d["bet_category"] == "zodiac" else f"特码({d['unit_count']}码)"
                    pending_cards.append(
                        ft.Container(
                            content=ft.Column(
                                [
                                    ft.Row(
                                        [
                                            ft.Row(
                                                [
                                                    ft.Text(f"#{d['task_id']}-S{d['stage_no']}", size=12, weight=ft.FontWeight.BOLD, color="#A78BFA"),
                                                    ft.Text(d["customer_name"], size=13, weight=ft.FontWeight.BOLD, color="#F8FAFC"),
                                                    ft.Container(
                                                        content=ft.Text(f"{lot_lbl}·{cat_lbl}", size=10, color="#CBD5E1"),
                                                        bgcolor="#182234",
                                                        border_radius=6,
                                                        padding=ft.Padding.symmetric(horizontal=6, vertical=2),
                                                    ),
                                                ],
                                                spacing=6,
                                            ),
                                            ft.Text(f"第{d['target_period']}期", size=11, weight=ft.FontWeight.BOLD, color="#60A5FA"),
                                        ],
                                        alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                                    ),
                                    ft.Row(
                                        [
                                            ft.Column(
                                                [
                                                    ft.Text(f"投注：{format_targets(d['targets_json'], 26)}", size=12, color="#CBD5E1"),
                                                    ft.Text(
                                                        f"单码 {float(d['base_amount']):g}元 × {float(d['multiplier']):g}倍  |  总额 {float(d['total_stake']):,.0f}元",
                                                        size=11,
                                                        weight=ft.FontWeight.BOLD,
                                                        color="#FBBF24",
                                                    ),
                                                ],
                                                spacing=2,
                                                expand=True,
                                            ),
                                            make_mini_btn("删除", "#991B1B", lambda _, row=d: confirm_delete_detail(row), border_col="#DC2626", fg="#FCA5A5", h_pad=10, v_pad=5),
                                        ],
                                        alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                                        vertical_alignment=ft.CrossAxisAlignment.CENTER,
                                    ),
                                ],
                                spacing=5,
                            ),
                            bgcolor="#0D131D",
                            border=ft.Border.all(1, "#283548"),
                            border_radius=11,
                            padding=10,
                            shadow=BTN_SHADOW,
                        )
                    )
                if not pending_cards:
                    pending_cards.append(
                        ft.Container(
                            content=ft.Text("当前无待开奖挂单", size=12, color="#64748B"),
                            bgcolor="#0D131D",
                            border=ft.Border.all(1, "#1E293B"),
                            border_radius=10,
                            padding=14,
                            alignment=ft.Alignment(0, 0),
                        )
                    )

                sub_sections = [
                    make_section_header("📊 全周期投注汇总", "#60A5FA", "已结与挂单分离"),
                    summary_cards,
                    make_collapsible_card(
                        sec_key="track",
                        title="🎯 实盘单据跟踪明细",
                        accent="#FBBF24",
                        badge_txt=f"{len(active_tasks)} 单",
                        body_controls=track_cards,
                        right_action=make_clear_pill(
                            lambda _: confirm_batch_clear_tasks(active_tasks, "实盘单据跟踪明细"),
                            disabled=not active_tasks,
                        ),
                    ),
                    make_collapsible_card(
                        sec_key="pending",
                        title="📌 当期挂单明细（待开奖）",
                        accent="#A78BFA",
                        badge_txt=f"{len(pending_d)} 笔",
                        body_controls=pending_cards,
                        right_action=make_clear_pill(
                            lambda _: confirm_batch_clear_details(pending_d, "当期挂单明细"),
                            disabled=not pending_d,
                        ),
                    ),
                ]
            else:
                cust_agg = {}
                for d in filtered_details:
                    cn = d["customer_name"]
                    if cn not in cust_agg:
                        cust_agg[cn] = {"cnt": 0, "settled": 0, "won": 0, "stake": 0.0, "payout": 0.0, "pending": 0.0}
                    ca = cust_agg[cn]
                    ca["cnt"] += 1
                    if d["status"] == "pending":
                        ca["pending"] += float(d["total_stake"])
                    else:
                        ca["settled"] += 1
                        ca["stake"] += float(d["total_stake"])
                        ca["payout"] += float(d["payout"])
                        if d["status"] == "won":
                            ca["won"] += 1

                cust_sum_rows = []
                for cn, ca in sorted(cust_agg.items(), key=lambda x: x[1]["payout"] - x[1]["stake"], reverse=True):
                    c_net = ca["payout"] - ca["stake"]
                    wr = (ca["won"] / ca["settled"] * 100) if ca["settled"] else 0.0
                    cust_sum_rows.append([
                        cn,
                        f"{ca['cnt']}",
                        f"{ca['stake']:,.0f}",
                        f"{ca['payout']:,.0f}",
                        ft.Text(f"{c_net:+,.0f}", size=12, weight=ft.FontWeight.BOLD, color="#10B981" if c_net >= 0 else "#EF4444"),
                        f"{wr:.0f}%",
                        f"{ca['pending']:,.0f}",
                    ])

                months_with_data = sorted(
                    {normalize_date_str(d["draw_date"] or d["created_at"])[:7] for d in filtered_details if (d["draw_date"] or d["created_at"])},
                    reverse=True,
                )
                cur_m = datetime.date.today().strftime("%Y-%m")
                if not state["board_month_locked"] and months_with_data and state["board_month"] not in months_with_data:
                    state["board_month"] = months_with_data[0]

                avail_months = sorted(set(months_with_data + [cur_m]), reverse=True)
                if state["board_month"] not in avail_months:
                    state["board_month"] = avail_months[0]

                cal_map = {}
                month_details = []
                m_stake, m_payout, m_cnt = 0.0, 0.0, 0
                for d in filtered_details:
                    dt_str = normalize_date_str(d["draw_date"] or d["created_at"])
                    if not dt_str.startswith(state["board_month"]):
                        continue
                    month_details.append(d)
                    if dt_str not in cal_map:
                        cal_map[dt_str] = {"cnt": 0, "stake": 0.0, "payout": 0.0, "pending": 0.0}
                    cal_map[dt_str]["cnt"] += 1
                    m_cnt += 1
                    if d["status"] == "pending":
                        cal_map[dt_str]["pending"] += float(d["total_stake"])
                    else:
                        cal_map[dt_str]["stake"] += float(d["total_stake"])
                        cal_map[dt_str]["payout"] += float(d["payout"])
                        m_stake += float(d["total_stake"])
                        m_payout += float(d["payout"])

                cal_rows = []
                for dt_k in sorted(cal_map.keys(), reverse=True):
                    cm = cal_map[dt_k]
                    d_net = cm["payout"] - cm["stake"]
                    cal_rows.append([
                        dt_k[5:],
                        f"{cm['cnt']}",
                        f"{cm['stake']:,.0f}",
                        f"{cm['payout']:,.0f}",
                        ft.Text(f"{d_net:+,.0f}", size=12, weight=ft.FontWeight.BOLD, color="#10B981" if d_net >= 0 else "#EF4444"),
                        f"{cm['pending']:,.0f}",
                    ])
                m_net = m_payout - m_stake
                if cal_rows:
                    cal_rows.append([
                        ft.Text("合计", size=12, weight=ft.FontWeight.BOLD, color="#FBBF24"),
                        f"{m_cnt}",
                        f"{m_stake:,.0f}",
                        f"{m_payout:,.0f}",
                        ft.Text(f"{m_net:+,.0f}", size=12, weight=ft.FontWeight.BOLD, color="#10B981" if m_net >= 0 else "#EF4444"),
                        "—",
                    ])

                detail_rows = []
                for d in filtered_details[:120]:
                    cat_lbl = f"特肖({d['unit_count']}码)" if d["bet_category"] == "zodiac" else f"特码({d['unit_count']}码)"
                    st_map = {
                        "pending": ("待开奖", "#60A5FA", "#172554"),
                        "won": ("已中奖", "#10B981", "#064E3B"),
                        "lost": ("未中奖", "#EF4444", "#450A0A"),
                    }
                    st_txt, st_fg, st_bg = st_map.get(d["status"], (d["status"], "#9CA3AF", "#1F2937"))
                    pnl_val = float(d["net_pnl"])
                    pnl_txt = "—" if d["status"] == "pending" else f"{pnl_val:+,.0f}"
                    del_d_btn = make_mini_btn("删", "#7F1D1D", lambda _, row=d: confirm_delete_detail(row), border_col="#DC2626", fg="#FCA5A5", h_pad=8, v_pad=3)
                    detail_rows.append([
                        f"#{d['task_id']}-S{d['stage_no']}",
                        d["customer_name"],
                        f"第{d['target_period']}期",
                        f"{cat_lbl}:{format_targets(d['targets_json'], 12)}",
                        f"{float(d['multiplier']):g}x",
                        f"{float(d['total_stake']):,.0f}",
                        make_status_pill(st_txt, st_fg, st_bg),
                        d["hit_detail"] or "—",
                        f"{float(d['payout']):,.0f}",
                        ft.Text(pnl_txt, size=12, color="#10B981" if pnl_val > 0 else ("#EF4444" if pnl_val < 0 else "#9CA3AF")),
                        del_d_btn,
                    ])

                async def on_export_excel(_):
                    if not filtered_details:
                        notify("当前筛选范围内暂无投注明细可导出", "#F59E0B")
                        return
                    try:
                        excel_bytes = build_bet_details_excel_bytes(
                            details=filtered_details,
                            cust_agg=cust_agg,
                            cal_map=cal_map,
                            board_month=state["board_month"],
                            scope_label=scope_lbl,
                            cust_label=state["board_cust"],
                        )
                        ts = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
                        safe_cust = state["board_cust"].replace("/", "_").replace("\\", "_")
                        fname = f"六合投注明细_{safe_cust}_{ts}.xlsx"

                        save_path = await file_picker.save_file(
                            dialog_title="导出客户投注明细表 (Excel)",
                            file_name=fname,
                            src_bytes=excel_bytes,
                        )
                        if not save_path:
                            notify("已取消导出", "#9CA3AF")
                            return
                        sp_str = str(save_path)
                        if not sp_str.startswith("/document/") and not sp_str.startswith("content://"):
                            parent = os.path.dirname(sp_str)
                            if parent and os.path.isdir(parent):
                                with open(sp_str, "wb") as fp:
                                    fp.write(excel_bytes)
                        notify(f"✔ Excel 报表已导出：{fname} ({len(excel_bytes)/1024:.1f} KB)", "#10B981")
                    except Exception as ex:
                        notify(f"导出失败：{ex}", "#EF4444")

                month_bar = ft.Container(
                    content=ft.Row(
                        [
                            ft.Row(
                                [
                                    ft.Text("月份:", size=12, color="#94A3B8", weight=ft.FontWeight.BOLD),
                                    make_select_box(
                                        value_key=state["board_month"],
                                        options=[(m, m) for m in avail_months],
                                        on_select_val=lambda val: (state.update({"board_month": val, "board_month_locked": True}), render_view()),
                                        width=136,
                                        height=34,
                                    ),
                                ],
                                spacing=8,
                                vertical_alignment=ft.CrossAxisAlignment.CENTER,
                            ),
                            make_status_pill(
                                f"月净利 {m_net:+,.0f}元",
                                "#10B981" if m_net >= 0 else "#EF4444",
                                "#064E3B" if m_net >= 0 else "#450A0A",
                            ),
                        ],
                        alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                        vertical_alignment=ft.CrossAxisAlignment.CENTER,
                    ),
                    bgcolor="#0D131D",
                    border=ft.Border.all(1, "#1E293B"),
                    border_radius=10,
                    padding=ft.Padding.symmetric(horizontal=10, vertical=6),
                )

                sub_sections = [
                    make_collapsible_card(
                        sec_key="cust_sum",
                        title="👥 客户周期汇总",
                        accent="#60A5FA",
                        badge_txt=f"{len(cust_sum_rows)} 人",
                        body_controls=[
                            make_table(
                                ["客户", "单数", "已结投", "派彩", "净盈亏", "胜率", "在途"],
                                cust_sum_rows,
                                "暂无客户投注数据",
                                fit_width=True,
                                col_spacing=8,
                            ),
                        ],
                        right_action=make_clear_pill(
                            lambda _: confirm_batch_clear_details(filtered_details, "客户周期汇总"),
                            disabled=not filtered_details,
                        ),
                    ),
                    make_collapsible_card(
                        sec_key="calendar",
                        title="📅 客户月历汇总",
                        accent="#10B981",
                        badge_txt=f"{state['board_month']} · {m_cnt}笔",
                        body_controls=[
                            month_bar,
                            make_table(
                                ["日期", "单数", "已结投", "派彩", "净盈亏", "在途"],
                                cal_rows,
                                f"{state['board_month']} 暂无记录",
                                fit_width=True,
                                col_spacing=8,
                            ),
                        ],
                        right_action=make_clear_pill(
                            lambda _: confirm_batch_clear_details(
                                month_details,
                                "客户月历汇总",
                                f"月份：{state['board_month']}",
                            ),
                            disabled=not month_details,
                        ),
                    ),
                    make_collapsible_card(
                        sec_key="details",
                        title="📑 客户投注明细表",
                        accent="#60A5FA",
                        badge_txt=f"{len(detail_rows)} 笔",
                        body_controls=[
                            make_table(
                                ["流水", "客户", "期数", "玩法目标", "倍率", "投入", "状态", "开奖核对", "派彩", "净盈亏", "删"],
                                detail_rows,
                                "暂无投注明细",
                            ),
                        ],
                        right_action=make_clear_pill(
                            lambda _: confirm_batch_clear_details(filtered_details, "客户投注明细表"),
                            disabled=not filtered_details,
                        ),
                    ),
                    make_collapsible_card(
                        sec_key="export",
                        title="📤 数据报表导出 (Excel)",
                        accent="#10B981",
                        badge_txt=".xlsx",
                        border_col="#065F46",
                        grad_colors=["#102822", "#0F1723"],
                        body_controls=[
                            ft.Text(
                                f"当前范围共 {len(filtered_details)} 笔投注明细 · 包含【客户投注明细】【客户周期汇总】【月历汇总】3 个工作表",
                                size=11,
                                color="#94A3B8",
                            ),
                            make_mini_btn(
                                "📥 导出投注明细表 (Excel)",
                                "#059669",
                                on_export_excel,
                                border_col="#10B981",
                                v_pad=8,
                                expand=True,
                            ),
                        ],
                    ),
                ]

            filter_card = ft.Container(
                content=ft.Column(
                    [
                        ft.Row(
                            [
                                make_labeled_control(
                                    "看板口径",
                                    make_select_box(
                                        value_key=state["board_scope"],
                                        options=[("cur_lot", "当前彩种"), ("all_lot", "全彩种(澳+港)")],
                                        on_select_val=lambda val: (state.update({"board_scope": val, "board_month_locked": False}), render_view()),
                                        height=36,
                                        expand=True,
                                    ),
                                ),
                                make_labeled_control(
                                    "客户筛选",
                                    make_select_box(
                                        value_key=state["board_cust"],
                                        options=[(c, c) for c in cust_opts],
                                        on_select_val=lambda val: (state.update({"board_cust": val, "board_month_locked": False}), render_view()),
                                        height=36,
                                        expand=True,
                                    ),
                                ),
                            ],
                            spacing=8,
                        ),
                        ft.Row(
                            [
                                make_mini_btn(
                                    "⚡ 一键自动验奖",
                                    "#059669",
                                    on_manual_auto_settle,
                                    border_col="#10B981",
                                    h_pad=18,
                                    v_pad=6,
                                ),
                            ],
                            alignment=ft.MainAxisAlignment.CENTER,
                        ),
                    ],
                    spacing=8,
                ),
                gradient=ft.LinearGradient(begin=ft.Alignment(0, -1), end=ft.Alignment(0, 1), colors=["#182233", "#101723"]),
                border=ft.Border.all(1, "#273549"),
                border_radius=14,
                padding=10,
                shadow=CARD_SHADOW,
            )

            return ft.Column(
                [
                    filter_card,
                    sub_switcher,
                    *sub_sections,
                    ft.Container(height=12),
                ],
                scroll=ft.ScrollMode.AUTO,
                spacing=9,
            )

        # ======================================================================
        # 页面 3: 周期盈利（全模块接入立体折叠下拉卡片）
        # ======================================================================
        def build_tab_profit_ai():
            scope_lot = state["source"] if state["pnl_scope"] == "cur_lot" else "all"

            raw_details = LedgerDatabase.get_details(lottery_type=scope_lot)
            raw_tasks = LedgerDatabase.get_tasks(lottery_type=scope_lot)

            saved_custs = {c["name"] for c in LedgerDatabase.get_customers()}
            cust_opts = ["全部"] + sorted(list(saved_custs | {d["customer_name"] for d in raw_details}))
            if state["pnl_cust"] not in cust_opts:
                state["pnl_cust"] = "全部"

            span_val = state["pnl_span"]
            if span_val != "all":
                days_n = int(span_val)
                cutoff = (datetime.date.today() - datetime.timedelta(days=days_n)).strftime("%Y-%m-%d")
                raw_details = [d for d in raw_details if normalize_date_str(d["draw_date"] or d["created_at"]) >= cutoff]

            if state["pnl_cust"] != "全部":
                raw_details = [d for d in raw_details if d["customer_name"] == state["pnl_cust"]]
                raw_tasks = [t for t in raw_tasks if t["customer_name"] == state["pnl_cust"]]

            ai = ProfitAnalyticsAI.analyze(raw_details, raw_tasks)

            filter_card = ft.Container(
                content=ft.Column(
                    [
                        ft.Row(
                            [
                                make_labeled_control(
                                    "分析周期",
                                    make_select_box(
                                        value_key=state["pnl_span"],
                                        options=[("7", "近7天"), ("15", "近15天"), ("30", "近30天"), ("90", "近90天"), ("all", "全部周期")],
                                        on_select_val=lambda val: (state.update({"pnl_span": val}), render_view()),
                                        height=36,
                                        expand=True,
                                    ),
                                ),
                                make_labeled_control(
                                    "数据口径",
                                    make_select_box(
                                        value_key=state["pnl_scope"],
                                        options=[("cur_lot", "当前彩种"), ("all_lot", "全彩种(澳+港)")],
                                        on_select_val=lambda val: (state.update({"pnl_scope": val}), render_view()),
                                        height=36,
                                        expand=True,
                                    ),
                                ),
                            ],
                            spacing=8,
                        ),
                        make_labeled_control(
                            "指定客户",
                            make_select_box(
                                value_key=state["pnl_cust"],
                                options=[(c, c) for c in cust_opts],
                                on_select_val=lambda val: (state.update({"pnl_cust": val}), render_view()),
                                height=36,
                                expand=True,
                            ),
                        ),
                    ],
                    spacing=8,
                ),
                gradient=ft.LinearGradient(begin=ft.Alignment(0, -1), end=ft.Alignment(0, 1), colors=["#182233", "#101723"]),
                border=ft.Border.all(1, "#273549"),
                border_radius=14,
                padding=10,
                shadow=CARD_SHADOW,
            )

            kpi_row = ft.Column(
                [
                    ft.Row(
                        [
                            make_kpi_card("已结总流水", f"{ai['total_stake']:,.0f}元", f"结算 {ai['settled_cnt']} 笔", "#60A5FA"),
                            make_kpi_card("总派彩金额", f"{ai['total_payout']:,.0f}元", f"返奖率 {ai['rtp']:.1f}%", "#FBBF24"),
                        ],
                        spacing=8,
                    ),
                    ft.Row(
                        [
                            make_kpi_card("客户净盈亏", f"{ai['client_net']:+,.0f}元", f"胜率 {ai['win_rate']:.1f}%", "#10B981" if ai["client_net"] >= 0 else "#EF4444"),
                            make_kpi_card("平台/庄家收支", f"{ai['house_net']:+,.0f}元", f"在途 {ai['pending_stake']:,.0f}元", "#10B981" if ai["house_net"] >= 0 else "#EF4444"),
                        ],
                        spacing=8,
                    ),
                ],
                spacing=8,
            )

            insight_cards = [
                ft.Container(
                    content=ft.Column(
                        [
                            ft.Text(title, size=12, weight=ft.FontWeight.BOLD, color=col),
                            ft.Text(desc, size=12, color="#E2E8F0"),
                        ],
                        spacing=3,
                    ),
                    bgcolor="#0D131D",
                    border=ft.Border.all(1, col),
                    border_radius=10,
                    padding=10,
                )
                for title, desc, col in ai["insights"]
            ]

            cust_rows = [
                [
                    p["name"],
                    f"{p['orders']}笔",
                    f"{p['stake']:,.0f}",
                    f"{p['payout']:,.0f}",
                    ft.Text(f"{p['net']:+,.0f}", size=12, weight=ft.FontWeight.BOLD, color="#10B981" if p["net"] >= 0 else "#EF4444"),
                    f"{p['roi']:+.1f}%",
                    f"{p['win_rate']:.1f}%",
                    f"{p['avg_mult']:.1f}x",
                    f"第{p['max_stage']}期",
                    make_status_pill(p["tag"], "#FBBF24", "#451A03"),
                ]
                for p in ai["cust_profiles"]
            ]

            dim_rows = []
            for k, v in ai["dim_stats"].items():
                d_net = v["payout"] - v["stake"]
                d_wr = (v["won"] / v["cnt"] * 100) if v["cnt"] else 0.0
                d_rtp = (v["payout"] / v["stake"] * 100) if v["stake"] > 0 else 0.0
                dim_rows.append([
                    k,
                    f"{v['cnt']}笔",
                    f"{v['stake']:,.0f}",
                    f"{v['payout']:,.0f}",
                    ft.Text(f"{d_net:+,.0f}", size=12, color="#10B981" if d_net >= 0 else "#EF4444"),
                    f"{d_wr:.1f}%",
                    f"{d_rtp:.1f}%",
                ])

            stage_rows = []
            for b_name, arr in ai["stage_stats"].items():
                cnt, w, st, py = arr
                if cnt == 0:
                    continue
                s_net = py - st
                stage_rows.append([
                    b_name,
                    f"{cnt}笔",
                    f"{w/cnt*100:.1f}%",
                    f"{st:,.0f}",
                    f"{py:,.0f}",
                    ft.Text(f"{s_net:+,.0f}", size=12, color="#10B981" if s_net >= 0 else "#EF4444"),
                ])

            hot_rows = [
                [k, f"{v['cnt']}次", f"{v['stake']:,.0f}元"]
                for k, v in ai["hot_targets"]
            ]

            return ft.Column(
                [
                    filter_card,
                    kpi_row,
                    make_collapsible_card(
                        sec_key="profit_insights",
                        title="🤖 AI 多维智能诊断与风控建议",
                        accent="#FBBF24",
                        badge_txt=f"{len(insight_cards)} 条",
                        body_controls=insight_cards,
                    ),
                    make_collapsible_card(
                        sec_key="profit_cust",
                        title="👤 客户盈利能力与 AI 行为画像榜",
                        accent="#60A5FA",
                        badge_txt=f"{len(cust_rows)} 人",
                        body_controls=[
                            make_table(
                                ["客户", "单数", "已结投入", "总派彩", "客户净利", "ROI", "胜率", "均倍", "最深追", "AI画像"],
                                cust_rows,
                                "暂无客户数据",
                            ),
                        ],
                    ),
                    make_collapsible_card(
                        sec_key="profit_dim",
                        title="🧩 玩法维度归因分析（彩种 × 特肖/特码）",
                        accent="#10B981",
                        badge_txt=f"{len(dim_rows)} 项",
                        body_controls=[
                            make_table(
                                ["玩法维度", "结算笔", "总投入", "总派彩", "客户净利", "胜率", "返奖率"],
                                dim_rows,
                                "暂无已结算玩法数据",
                            ),
                        ],
                    ),
                    make_collapsible_card(
                        sec_key="profit_stage",
                        title="📈 追号轮次深度与倍投效益分析",
                        accent="#A78BFA",
                        badge_txt=f"{len(stage_rows)} 档",
                        body_controls=[
                            make_table(
                                ["追号阶段", "结算笔", "命中率", "投入", "派彩", "客户净利"],
                                stage_rows,
                                "暂无追号结算数据",
                            ),
                        ],
                    ),
                    make_collapsible_card(
                        sec_key="profit_hot",
                        title="🔥 客户高频重仓目标 Top10",
                        accent="#F59E0B",
                        badge_txt=f"{len(hot_rows)} 项",
                        body_controls=[
                            make_table(
                                ["目标(肖/码)", "被投次数", "累计投入"],
                                hot_rows,
                                "暂无目标统计",
                                fit_width=True,
                            ),
                        ],
                    ),
                    ft.Container(height=12),
                ],
                scroll=ft.ScrollMode.AUTO,
                spacing=9,
            )

        page_builders = [
            build_tab_draw_data,
            build_tab_bet_entry,
            build_tab_live_board,
            build_tab_profit_ai,
        ]
        active_idx = max(0, min(3, int(state["tab_idx"])))
        active_content = page_builders[active_idx]()

        return ft.Container(
            content=ft.Column(
                [
                    top_bar,
                    ft.Container(content=active_content, expand=True),
                ],
                expand=True,
                spacing=8,
            ),
            padding=ft.Padding.symmetric(horizontal=10, vertical=6),
            expand=True,
        )

    def render_view():
        page.controls.clear()
        page.navigation_bar = ft.NavigationBar(
            selected_index=state["tab_idx"],
            bgcolor="#0E1522",
            indicator_color="#1D4ED8",
            on_change=lambda e: (state.update({"tab_idx": int(e.control.selected_index)}), render_view()),
            destinations=[
                ft.NavigationBarDestination(
                    icon=ft.Icons.ASSESSMENT_OUTLINED,
                    selected_icon=ft.Icons.ASSESSMENT,
                    label="开奖数据",
                ),
                ft.NavigationBarDestination(
                    icon=ft.Icons.EDIT_NOTE_OUTLINED,
                    selected_icon=ft.Icons.EDIT_NOTE,
                    label="客户录单",
                ),
                ft.NavigationBarDestination(
                    icon=ft.Icons.SHIELD_OUTLINED,
                    selected_icon=ft.Icons.SHIELD,
                    label="实战看板",
                ),
                ft.NavigationBarDestination(
                    icon=ft.Icons.MONETIZATION_ON_OUTLINED,
                    selected_icon=ft.Icons.MONETIZATION_ON,
                    label="周期盈利",
                ),
            ],
        )
        page.add(ft.SafeArea(content=build_main_view(), expand=True))
        page.update()

    render_view()


if __name__ == "__main__":
    if hasattr(ft, "run"):
        ft.run(main)
    else:
        ft.app(target=main)
