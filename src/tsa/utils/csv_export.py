from __future__ import annotations
import csv
import io

def escape_csv_cell(value: object) -> str:
    if value is None:
        return ""
    elif isinstance(value, (list, tuple)):
        return "; ".join(str(v) for v in value if v is not None)
    else:
        value_str = str(value)
        if any(value_str.startswith(prefix) for prefix in ("=", "+", "-", "@", "\t", "\r")):
            return f"'{value_str}"
        return value_str

def to_csv(headers: list[str], rows: list[list[object]]) -> str:
    buf = io.StringIO()
    csv_writer = csv.writer(buf, lineterminator="\r\n")
    csv_writer.writerow([escape_csv_cell(header) for header in headers])
    for row in rows:
        csv_writer.writerow([escape_csv_cell(cell) for cell in row])
    return buf.getvalue()
