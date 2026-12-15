WITH totals AS (
    SELECT
        COUNT(CASE WHEN kind = 'candidate.created' THEN 1 END) AS inbound,
        COUNT(CASE WHEN kind = 'ai.replied' THEN 1 END) AS answered,
        COUNT(CASE WHEN kind = 'candidate.completed' THEN 1 END) AS completed,
        COUNT(CASE WHEN kind = 'booking.created' THEN 1 END) AS booked,
        COUNT(CASE WHEN kind = 'booking.attended' THEN 1 END) AS attended,
        COUNT(CASE WHEN kind = 'handoff.requested' THEN 1 END) AS transferred,
        COUNT(CASE WHEN kind = 'candidate.hired' THEN 1 END) AS hired
    FROM analytics_events
), ranked AS (
    SELECT latency_ms, ROW_NUMBER() OVER (ORDER BY latency_ms, session_key) AS pos
    FROM analytics_events
    WHERE kind = 'ai.replied'
)
SELECT inbound,
       CAST(COALESCE(ROUND(1.0 * answered / NULLIF(inbound, 0), 4), 0) AS DOUBLE PRECISION) AS ai_rate,
       CAST(COALESCE(ROUND(1.0 * completed / NULLIF(inbound, 0), 4), 0) AS DOUBLE PRECISION) AS complete_rate,
       CAST(COALESCE((SELECT ROUND(AVG(latency_ms), 2) FROM ranked), 0) AS DOUBLE PRECISION) AS first_avg_ms,
       COALESCE((SELECT latency_ms FROM ranked WHERE pos = (95 * answered + 99) / 100), 0) AS first_p95_ms,
       CAST(COALESCE(ROUND(1.0 * attended / NULLIF(booked, 0), 4), 0) AS DOUBLE PRECISION) AS attendance_rate,
       CAST(COALESCE(ROUND(1.0 * transferred / NULLIF(inbound, 0), 4), 0) AS DOUBLE PRECISION) AS handoff_rate,
       hired
FROM totals;
