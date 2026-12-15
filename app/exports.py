import csv
from datetime import datetime, timezone
from io import BytesIO, StringIO
from uuid import uuid4

import xlsxwriter


CONTENT_TYPES = {
    "csv": "text/csv",
    "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
}


def init(conn):
    conn.execute("""
        CREATE TABLE IF NOT EXISTS export_history (
            id VARCHAR(36) PRIMARY KEY,
            format VARCHAR(4) NOT NULL,
            actor VARCHAR(32) NOT NULL,
            created_at VARCHAR(40) NOT NULL,
            watermark TEXT NOT NULL
        )
    """)


def history(conn):
    return conn.execute("""
        SELECT id, format, actor, created_at, watermark
        FROM export_history ORDER BY created_at DESC, id DESC LIMIT 100
    """).fetchall()


def _tables(data):
    m = data["metrics"]
    q = data["quality"]
    yield "核心指标", [
        ["指标", "数值"],
        ["进线", m["inbound"]],
        ["AI 接待率", f'{m["ai_rate"]:.2%}'],
        ["报名完整率", f'{m["complete_rate"]:.2%}'],
        ["首响均值 (ms)", m["first_avg_ms"]],
        ["首响 P95 (ms)", m["first_p95_ms"]],
        ["预约到面率", f'{m["attendance_rate"]:.2%}'],
        ["转人工率", f'{m["handoff_rate"]:.2%}'],
        ["入职", m["hired"]],
    ]
    yield "招聘漏斗", [["阶段", "人数"]] + [[r["stage"], r["value"]] for r in data["funnel"]]
    yield "渠道效果", [["渠道", "进线", "完成报名", "预约", "到面", "入职"]] + [
        [r[k] for k in ("channel", "inbound", "completed", "booked", "attended", "hired")]
        for r in data["channels"]
    ]
    yield "站点名额", [["城市", "站点", "名额", "入职", "缺口"]] + [
        [r[k] for k in ("city", "label", "quota", "hired", "gap")] for r in data["stations"]
    ]
    yield "会话并发", [["时段", "峰值", "设计容量"]] + [
        [r["time"], r["active"], r["capacity"]] for r in data["concurrency"]
    ]
    yield "AI 质检", [
        ["指标", "数量"], ["抽检", q["sampled"]], ["违规", q["violations"]],
        ["知识缺口主题", "次数"], *[[r["topic"], r["count"]] for r in q["gaps"]],
    ]


def _csv(tables, watermark, scope):
    output = StringIO(newline="")
    writer = csv.writer(output)
    writer.writerow([watermark])
    writer.writerow([scope])
    for title, rows in tables:
        writer.writerow([])
        writer.writerow([title])
        writer.writerows(rows)
    return output.getvalue().encode("utf-8-sig")


def _xlsx(tables, watermark, scope):
    output = BytesIO()
    with xlsxwriter.Workbook(output, {"in_memory": True, "strings_to_formulas": False,
                                      "strings_to_urls": False}) as workbook:
        mark = workbook.add_format({"font_color": "#526783", "italic": True})
        header = workbook.add_format({"bold": True, "bg_color": "#12465A", "font_color": "white"})
        for title, rows in tables:
            sheet = workbook.add_worksheet(title)
            sheet.set_header("&C" + watermark)
            sheet.set_column(0, 0, 24)
            sheet.set_column(1, 5, 17)
            sheet.merge_range(0, 0, 0, 5, watermark, mark)
            sheet.merge_range(1, 0, 1, 5, scope)
            sheet.freeze_panes(3, 0)
            for i, row in enumerate(rows, start=2):
                sheet.write_row(i, 0, row, header if i == 2 else None)
    return output.getvalue()


def create(conn, fmt, actor, data, filters):
    key = str(uuid4())
    stamp = datetime.now(timezone.utc).isoformat()
    watermark = f"模拟招聘数据 | {actor} | {stamp} | {key}"
    scope = "  ".join(f"{label} {filters.get(field) or '全部'}" for field, label in (
        ("channel", "渠道"), ("city", "城市"), ("station", "站点"), ("start", "开始"), ("end", "结束")))
    renderer = _csv if fmt == "csv" else _xlsx
    payload = renderer(_tables(data), watermark, scope)
    conn.execute("INSERT INTO export_history VALUES (?, ?, ?, ?, ?)", (key, fmt, actor, stamp, watermark))
    return key, payload
