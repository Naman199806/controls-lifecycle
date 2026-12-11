from datetime import datetime, timedelta



def test_exact_duration_beats_minute_rounded_end():
    from parser.tables import read_pasted
    import rules.table_mapping as tm
    text = ("Machine\tStart\tEnd\tDuration (min)\n"
            "Cutter\t2025-09-22 10:58\t2025-09-22 11:01\t3.8\n"      # end - start = 3, duration 3.8: duration wins
            "Cutter\t2025-09-22 12:00\t2025-09-22 12:30\t5.0\n")     # 30 vs 5: disagree, keep the end time
    t = read_pasted(text).sheet(None)
    hdr = list(t.headers)
    mapping = {hdr.index("Machine"): "machine", hdr.index("Start"): "start", hdr.index("End"): "end",
               hdr.index("Duration (min)"): "duration"}
    conv = tm.convert(t, "stops", tm.check_mapping(t.headers, {h: f for h, f in zip(hdr, ["machine", "start", "end", "duration"])}, "stops"),
                      locale="en-US")
    mins = [round((s.end - s.start).total_seconds() / 60, 2) for s in conv.stops]
    assert mins == [3.8, 30.0]
