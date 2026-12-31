"""Transparent batch-local error-rate scoring, not a trained ML model."""
from collections import defaultdict
from statistics import mean, pstdev
from datetime import datetime, timezone

from parser import ERROR_LEVELS


class AnomalyDetector:
    def compute_anomaly_score(self, logs):
        buckets = defaultdict(lambda: defaultdict(list))
        for log in logs:
            stamp = log["timestamp"]
            if not isinstance(stamp, datetime):
                raise TypeError("timestamp must be datetime")
            if stamp.tzinfo is not None:
                stamp = stamp.astimezone(timezone.utc)
            buckets[log["service"]][stamp.replace(minute=0, second=0, microsecond=0)].append(log)

        for windows in buckets.values():
            rates = {hour: sum(row["level"] in ERROR_LEVELS for row in rows) / len(rows)
                     for hour, rows in windows.items()}
            for hour, rows in windows.items():
                rate = rates[hour]
                baseline = [r for h, r in rates.items() if h != hour]
                # Absolute error-rate risk remains useful with insufficient history.
                # Compare against other windows rather than making up a baseline.
                score = rate
                if baseline and rate > mean(baseline):
                    deviation = (rate - mean(baseline)) / max(pstdev(baseline), 0.1)
                    score = max(score, min(1.0, deviation / 2))
                for row in rows:
                    row["anomaly_score"] = round(score, 4)
        return logs
