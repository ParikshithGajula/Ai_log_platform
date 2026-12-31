"""Normalize common text/JSON logs, preserving raw data and UTC timestamps."""
import json
import re
from datetime import datetime, timezone

LEVELS = "ERROR|CRITICAL|FATAL|WARN|WARNING|INFO|DEBUG|TRACE"
ERROR_LEVELS = ("ERROR", "CRITICAL", "FATAL")


def utcnow():
    return datetime.now(timezone.utc)


def normalize_level(level):
    level = str(level).upper()
    return "WARN" if level == "WARNING" else level if level in LEVELS.split("|") else "UNKNOWN"


def utc_timestamp(value, fallback):
    try:
        ts = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        return ts.replace(tzinfo=timezone.utc) if ts.tzinfo is None else ts.astimezone(timezone.utc)
    except (ValueError, TypeError):
        return fallback


class LogParser:
    app = re.compile(rf"^(\d{{4}}-\d{{2}}-\d{{2}}[ T]\d{{2}}:\d{{2}}:\d{{2}}(?:[.,]\d+)?(?:Z|[+-]\d{{2}}:?\d{{2}})?)\s+({LEVELS})\s+(\S+)\s+-\s*(.*)$", re.I)
    bracketed_timestamp = re.compile(rf"^\[([^\]]+)\]\s+\[({LEVELS})\]\s+([^:]+):\s*(.*)$", re.I)
    syslog = re.compile(r"^([A-Za-z]{3}\s+\d{1,2}\s+\d{2}:\d{2}:\d{2})\s+(\S+)\s+([^\s:\[]+)(?:\[\d+\])?:\s*(.*)$")
    bracket = re.compile(rf"^\[({LEVELS})\]\s*(.*)$", re.I)
    apache = re.compile(r'^(\S+) \S+ \S+ \[([^\]]+)\] "(\S+) (\S+)[^"]*" (\d{3})\b')

    @staticmethod
    def _level_from_message(message):
        if re.search(r"\b(?:ERROR|CRITICAL|FATAL|EXCEPTION|FAILED|FAILURE|TIMEOUT)\b", message, re.I):
            return "ERROR"
        if re.search(r"\b(?:WARN|WARNING|RETRY|RETRYING|SLOW|DEGRADED)\b", message, re.I):
            return "WARN"
        return "DEBUG" if re.search(r"\bDEBUG\b", message, re.I) else "INFO"

    def parse_line(self, raw_line, received_at=None):
        now = received_at or utcnow()
        line = raw_line.strip().lstrip("\ufeff")
        result = dict(timestamp=now, timestamp_inferred=True, level="UNKNOWN",
                      service="unrecognized", message=line, host="unknown", raw_line=raw_line)

        def set_timestamp(value):
            ts = utc_timestamp(value, None)
            if ts is not None:
                result.update(timestamp=ts, timestamp_inferred=False)

        if line.startswith("{"):
            try:
                obj = json.loads(line)
                if isinstance(obj, dict) and ("message" in obj or "msg" in obj):
                    result.update(level=normalize_level(obj.get("level", obj.get("severity", ""))),
                                  message=str(obj.get("message", obj.get("msg", ""))),
                                  service=str(obj.get("service") or "unknown"),
                                  host=str(obj.get("host") or "unknown"))
                    set_timestamp(obj.get("timestamp", obj.get("time")))
                    return result
            except (ValueError, TypeError):
                pass
        for pattern in (self.app, self.bracketed_timestamp):
            if m := pattern.match(line):
                set_timestamp(m[1].replace(",", "."))
                result.update(level=normalize_level(m[2]), service=m[3].strip(), message=m[4])
                return result
        if m := self.syslog.match(line):
            try:
                ts = datetime.strptime(f"{now.year} {' '.join(m[1].split())}", "%Y %b %d %H:%M:%S").replace(tzinfo=timezone.utc)
                # Syslog has no year/zone: assume UTC and the most recent calendar year.
                if ts > now:
                    ts = ts.replace(year=ts.year - 1)
                result.update(timestamp=ts, timestamp_inferred=True)
            except ValueError:
                pass
            result.update(host=m[2], service=m[3], message=m[4], level=self._level_from_message(m[4]))
        elif m := self.bracket.match(line):
            result.update(level=normalize_level(m[1]), service="unknown", message=m[2])
        elif m := self.apache.match(line):
            try:
                ts = datetime.strptime(m[2], "%d/%b/%Y:%H:%M:%S %z")
                result.update(timestamp=ts.astimezone(timezone.utc), timestamp_inferred=False)
            except ValueError:
                pass
            status = int(m[5])
            result.update(host=m[1], service="web-server", message=f"{m[3]} {m[4]} → HTTP {status}",
                          level="ERROR" if status >= 500 else "WARN" if status >= 400 else "INFO")
        return result

    def parse_file(self, file_content, received_at=None):
        now = received_at or utcnow()
        return [self.parse_line(line, now) for line in file_content.splitlines() if line.strip()]
