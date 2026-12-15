from collections import Counter, defaultdict
from datetime import date
from decimal import Decimal, ROUND_HALF_UP
from itertools import batched, chain

from .seed import CHANNELS, END, START, STATIONS, TOPICS, generate


CITIES = tuple(dict.fromkeys(row[1] for row in STATIONS))
STATION_IDS = tuple(row[0] for row in STATIONS)
STAGES = ("进线", "完成报名", "预约", "到面", "入职")
EVENTS = ("candidate.created", "candidate.completed", "booking.created",
          "booking.attended", "candidate.hired")
COUNTS = ("inbound", "completed", "booked", "attended", "hired")
CAPACITY = 18


def init(conn):
    conn.execute("""
        CREATE TABLE IF NOT EXISTS analytics_sessions (
            session_key INTEGER PRIMARY KEY,
            entry_day VARCHAR(10) NOT NULL,
            channel VARCHAR(32) NOT NULL,
            station VARCHAR(12) NOT NULL,
            start_sec INTEGER NOT NULL,
            end_sec INTEGER NOT NULL,
            CHECK (start_sec >= 0 AND start_sec < end_sec AND end_sec <= 86400)
        )
    """)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS analytics_events (
            session_key INTEGER NOT NULL REFERENCES analytics_sessions(session_key),
            kind VARCHAR(32) NOT NULL,
            latency_ms INTEGER,
            topic VARCHAR(32),
            PRIMARY KEY (session_key, kind)
        )
    """)
    if conn.execute("SELECT 1 FROM analytics_sessions LIMIT 1").fetchone():
        return
    sessions, events = generate()
    # Keep one network round trip per batch and stay below SQLite's historic 999-variable limit.
    for table, rows in (("analytics_sessions", sessions), ("analytics_events", events)):
        values = "(" + ", ".join("?" for _ in rows[0]) + ")"
        for batch in batched(rows, 150):
            clauses = ", ".join([values] * len(batch))
            conn.execute(f"INSERT INTO {table} VALUES {clauses}", tuple(chain.from_iterable(batch)))


def options(conn):
    return {
        "channels": list(CHANNELS),
        "cities": list(CITIES),
        "stations": [{"id": key, "label": label, "city": city} for key, city, label, _ in STATIONS],
        "start": START.isoformat(),
        "end": END.isoformat(),
        "event_count": conn.execute("SELECT COUNT(*) AS n FROM analytics_events").fetchone()["n"],
    }


def _date(value):
    try:
        if value is not None and date.fromisoformat(value).isoformat() != value:
            raise ValueError
    except (ValueError, TypeError):
        raise ValueError("日期格式应为 YYYY-MM-DD") from None


def _ratio(numerator, denominator, places=4):
    if not denominator:
        return 0
    value = Decimal(numerator) / denominator
    return float(value.quantize(Decimal(1).scaleb(-places), rounding=ROUND_HALF_UP))


def _metrics(totals, latencies):
    inbound = totals["candidate.created"]
    n = len(latencies)
    latencies.sort()
    return {
        "inbound": inbound,
        "ai_rate": _ratio(n, inbound),
        "complete_rate": _ratio(totals["candidate.completed"], inbound),
        "first_avg_ms": _ratio(sum(latencies), n, 2),
        "first_p95_ms": latencies[(95 * n + 99) // 100 - 1] if n else 0,
        "attendance_rate": _ratio(totals["booking.attended"], totals["booking.created"]),
        "handoff_rate": _ratio(totals["handoff.requested"], inbound),
        "hired": totals["candidate.hired"],
    }


def _hourly_peaks(intervals):
    peaks = Counter()
    for (day, hour), changes in intervals.items():
        active = 0
        # Equal timestamps sort departures before arrivals for half-open intervals.
        for _, delta in sorted(changes):
            active += delta
            peaks[hour] = max(peaks[hour], active)
    return [{"time": f"{hour:02d}:00", "active": peaks[hour], "capacity": CAPACITY}
            for hour in range(8, 22)]


def report(conn, channel=None, city=None, station=None, start=None, end=None):
    from .config import approved_quotas

    for value, choices in ((channel, CHANNELS), (city, CITIES), (station, STATION_IDS)):
        if value is not None and value not in choices:
            raise ValueError("筛选条件超出可选范围")
    _date(start)
    _date(end)
    if start and end and start > end:
        raise ValueError("开始日期应早于或等于结束日期")
    stations = [row for row in STATIONS
                if (not city or row[1] == city) and (not station or row[0] == station)]
    if not stations:
        raise ValueError("站点与城市不匹配")

    conditions = ["s.station IN (" + ",".join("?" for _ in stations) + ")"]
    args = [row[0] for row in stations]
    for clause, value in (("s.channel = ?", channel), ("s.entry_day >= ?", start),
                          ("s.entry_day <= ?", end)):
        if value is not None:
            conditions.append(clause)
            args.append(value)
    rows = conn.execute("""
        SELECT s.channel, s.station, s.entry_day, s.start_sec, s.end_sec,
               e.kind, e.latency_ms, e.topic
        FROM analytics_sessions s JOIN analytics_events e ON e.session_key = s.session_key
        WHERE """ + " AND ".join(conditions), tuple(args)).fetchall()

    totals, hires, gaps = Counter(), Counter(), Counter()
    by_channel = {key: Counter() for key in CHANNELS if not channel or channel == key}
    intervals, latencies = defaultdict(list), []
    for row in rows:
        kind = row["kind"]
        totals[kind] += 1
        by_channel[row["channel"]][kind] += 1
        if kind == "ai.replied":
            latencies.append(row["latency_ms"])
        elif kind == "candidate.hired":
            hires[row["station"]] += 1
        elif kind == "quality.gap" and row["topic"] in TOPICS:
            gaps[row["topic"]] += 1
        elif kind == "candidate.created":
            first, last = row["start_sec"], row["end_sec"]
            for hour in range(first // 3600, (last - 1) // 3600 + 1):
                intervals[row["entry_day"], hour].extend([
                    (max(first, hour * 3600), 1), (min(last, (hour + 1) * 3600), -1),
                ])

    quotas = approved_quotas(conn)
    stations_out = []
    for key, region, label, initial in stations:
        quota = quotas.get(key, initial)
        stations_out.append({
            "id": key, "label": label, "city": region, "quota": quota, "hired": hires[key],
            "gap": max(0, quota - hires[key]),
        })

    return {
        "metrics": _metrics(totals, latencies),
        "funnel": [{"stage": stage, "value": totals[event]} for stage, event in zip(STAGES, EVENTS)],
        "channels": [{"channel": key, **{k: counts[e] for k, e in zip(COUNTS, EVENTS)}}
                     for key, counts in by_channel.items()],
        "stations": stations_out,
        "concurrency": _hourly_peaks(intervals),
        "quality": {
            "sampled": totals["quality.sampled"],
            "violations": totals["quality.violation"],
            "gaps": [{"topic": k, "count": n} for k, n in
                     sorted(gaps.items(), key=lambda pair: (-pair[1], pair[0]))[:5]],
        },
    }
