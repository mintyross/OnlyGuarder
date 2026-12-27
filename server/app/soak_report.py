"""
Checks the stored footage of the last hours for gaps and late uploads. It only reads.
Run it on the server: python -m app.soak_report --data-dir PATH [--hours 24]
"""

import argparse
import sqlite3
import time
from pathlib import Path
from typing import Optional

# Closing one file and opening the next takes a moment, so shorter gaps are normal
NORMAL_GAP_S = 5
# A segment that arrives later than this waited in the queue of the phone
LATE_UPLOAD_S = 120


def find_gaps(spans: list[tuple[float, float]], start: float, end: float) -> list[tuple[float, float]]:
    """Returns the times between start and end that no span covers, leaving out normal short gaps."""
    gaps = []
    covered_until = start
    for span_start, span_end in sorted(spans):
        if span_start - covered_until > NORMAL_GAP_S:
            gaps.append((covered_until, span_start))
        covered_until = max(covered_until, span_end)
    if end - covered_until > NORMAL_GAP_S:
        gaps.append((covered_until, end))
    return gaps


def report(data_dir: Path, hours: float, now: float) -> str:
    db = sqlite3.connect(f"file:{(data_dir / 'onlyguarder.sqlite3').as_posix()}?mode=ro", uri=True)
    try:
        # The newest segment is still being recorded or sent
        start, end = now - hours * 3600, now - LATE_UPLOAD_S
        rows = db.execute(
            "SELECT guard_id, started_at, ended_at, uploaded_at, path FROM segments "
            "WHERE ended_at > ? AND started_at < ? ORDER BY guard_id, started_at",
            (start, end),
        ).fetchall()
        guards = {row[0] for row in db.execute("SELECT guard_id FROM devices")} | {row[0] for row in rows}
    finally:
        db.close()

    def clock(epoch: float) -> str:
        return time.strftime("%m-%d %H:%M:%S", time.localtime(epoch))

    lines = [f"Footage from {clock(start)} to {clock(end)}"]
    for guard_id in sorted(guards):
        own = [row for row in rows if row[0] == guard_id]
        gaps = find_gaps([(row[1], row[2]) for row in own], start, end)
        missing = sum(gap_end - gap_start for gap_start, gap_end in gaps)
        late = [row[3] - row[2] for row in own if row[3] - row[2] > LATE_UPLOAD_S]
        lost = sum(1 for row in own if not Path(row[4]).exists())
        lines += [
            "",
            f"{guard_id}: {100 * (1 - missing / (end - start)):.2f}% covered, {len(own)} segments",
            f"  sent late from the queue: {len(late)}" + (f", longest wait {max(late) / 60:.0f} min" if late else ""),
            f"  files missing on disk: {lost}",
            f"  gaps longer than {NORMAL_GAP_S} s: {len(gaps)}",
        ]
        lines += [f"    {clock(a)} to {clock(b)} ({b - a:.0f} s)" for a, b in gaps[:50]]
        if len(gaps) > 50:
            lines.append(f"    and {len(gaps) - 50} more")
    return "\n".join(lines)


def main(argv: Optional[list] = None) -> None:
    parser = argparse.ArgumentParser(description="Report gaps in the stored footage.")
    parser.add_argument("--data-dir", type=Path, required=True, help="folder with the database and footage")
    parser.add_argument("--hours", type=float, default=24, help="how far back to look")
    args = parser.parse_args(argv)
    print(report(args.data_dir, args.hours, time.time()))


if __name__ == "__main__":
    main()
