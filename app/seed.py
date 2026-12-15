from datetime import date, timedelta
from random import Random


STATIONS = (
    ("ST01", "星汀", "星港站", 230),
    ("ST02", "星汀", "松桥站", 180),
    ("ST03", "岚川", "白帆站", 165),
    ("ST04", "岚川", "云渡站", 155),
    ("ST05", "澄屿", "青丘站", 135),
    ("ST06", "澄屿", "流光站", 110),
)
CHANNELS = ("站点海报", "社群分享", "招聘平台", "员工推荐")
TOPICS = ("面试材料", "薪资结算", "排班时段", "站点位置", "装备要求")
START = date(2026, 11, 16)
DAYS = 28
END = START + timedelta(days=DAYS - 1)


def generate():
    rng = Random(1805)
    sessions, events = [], []
    hours = range(8, 22)
    weights = (2, 6, 9, 8, 4, 4, 6, 8, 10, 6, 5, 8, 4, 2)
    for offset in range(DAYS):
        day = START + timedelta(days=offset)
        demand = (0.77 if day.weekday() > 4 else 1.0) * (1 + offset / 90)
        for i, (station, _, _, _) in enumerate(STATIONS):
            traffic = (1.26, 1.15, 1.01, 1.03, 0.88, 0.82)[i] * demand
            for j, channel in enumerate(CHANNELS):
                total = round((11, 9, 14, 5)[j] * traffic * rng.uniform(0.75, 1.25))
                for _ in range(total):
                    key = len(sessions) + 1
                    start = rng.choices(hours, weights)[0] * 3600 + rng.randrange(3600)
                    end = min(start + rng.randint(90, 1100), 22 * 3600)
                    sessions.append((key, day.isoformat(), channel, station, start, end))
                    events.append((key, "candidate.created", None, None))
                    ai = rng.random() < (0.90, 0.83, 0.94, 0.76)[j]
                    if ai:
                        latency = min(9000, int(rng.lognormvariate(6.6 + 0.09 * j, 0.62)))
                        events.append((key, "ai.replied", latency, None))
                        if rng.random() < 0.18:
                            events.append((key, "quality.sampled", None, None))
                            if rng.random() < 0.045:
                                events.append((key, "quality.violation", None, None))
                            if rng.random() < 0.24:
                                topic = rng.choices(TOPICS, (9, 7, 5, 3, 2))[0]
                                events.append((key, "quality.gap", None, topic))
                    if not ai or rng.random() < 0.087:
                        events.append((key, "handoff.requested", None, None))
                    progression = (
                        ("candidate.completed", (0.74, 0.66, 0.60, 0.87)[j]),
                        ("booking.created", (0.63, 0.54, 0.59, 0.75)[j]),
                        ("booking.attended", (0.78, 0.75, 0.68, 0.83)[j]),
                        ("candidate.hired", (0.46, 0.44, 0.38, 0.58)[j] *
                         (0.97, 0.78, 0.92, 0.64, 0.71, 0.83)[i]),
                    )
                    for step, probability in progression:
                        if rng.random() >= probability:
                            break
                        events.append((key, step, None, None))
    return sessions, events


if __name__ == "__main__":
    from app.analytics import init, options
    from app.db import db

    with db() as connection:
        init(connection)
        print("合成事件数", options(connection)["event_count"])
