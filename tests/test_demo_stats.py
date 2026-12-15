from demo.deploy.stats import main, parse, report

LOG = """\
1.1.1.1 - - [15/Dec/2026:15:49:16 +0000] "GET /api/examples HTTP/1.1" 200 169 "-" "Mozilla" "1.1.1.1"
1.1.1.1 - - [15/Dec/2026:15:49:17 +0000] "POST /api/review HTTP/1.1" 200 900 "-" "Mozilla" "-"
1.1.1.1 - - [15/Dec/2026:15:49:18 +0000] "POST /api/mask HTTP/1.1" 200 900 "-" "Mozilla" "-"
1.1.1.1 - - [15/Dec/2026:15:49:19 +0000] "GET /dl/windows HTTP/1.1" 302 5 "-" "Mozilla" "-"
1.1.1.1 - - [15/Dec/2026:15:49:20 +0000] "GET /dl/windows HTTP/1.1" 302 5 "-" "Mozilla" "-"
2.2.2.2 - - [15/Dec/2026:16:00:00 +0000] "GET /api/examples HTTP/1.1" 200 169 "-" "Mozilla" "-"
2.2.2.2 - - [16/Dec/2026:08:00:00 +0000] "POST /api/restore HTTP/1.1" 200 900 "-" "Mozilla" "-"
2.2.2.2 - - [16/Dec/2026:08:00:01 +0000] "GET /dl/linux?x=1 HTTP/1.1" 302 5 "-" "Mozilla" "-"
3.3.3.3 - - [16/Dec/2026:08:00:02 +0000] "GET /api/examples HTTP/1.1" 429 169 "-" "Mozilla" "-"
4.4.4.4 - - [16/Dec/2026:08:00:03 +0000] "GET / HTTP/1.1" 404 36 "-" "scanner" "-"
5.5.5.5 - - [16/Dec/2026:08:00:04 +0000] "GET /dl/linux HTTP/1.1" 404 36 "-" "scanner" "-"
not a log line
2026/12/15 15:49:16 [error] 20#20: *93 limiting requests, excess: 10.322 by zone "persona_demo"
"""


def test_counts_distinct_visitors_per_step_and_ignores_refused_and_foreign_lines():
    days = parse(LOG.splitlines())
    assert sorted(days) == ["2026-12-15", "2026-12-16"]
    assert {step: len(ips) for step, ips in days["2026-12-15"].items()} == {
        "visite": 2, "analisi": 1, "maschera": 1, "download Windows": 1}  # two clicks, one visitor
    assert {step: len(ips) for step, ips in days["2026-12-16"].items()} == {"ripristina": 1, "download Linux": 1}


def test_report_has_a_total_row_and_shares_of_visitors():
    text = report(parse(LOG.splitlines()))
    rows = {line.split()[0]: line.split()[1:] for line in text.splitlines() if line[:2] in ("20", "to")}
    assert rows["totale"] == ["2", "1", "1", "1", "1", "1"]
    assert "analisi 50%" in text and "download Linux 50%" in text
    assert "1.1.1.1" not in text and "2.2.2.2" not in text


def test_download_by_someone_not_in_the_log_does_not_push_a_share_over_100():
    text = report(parse([
        '9.9.9.9 - - [15/Dec/2026:10:00:00 +0000] "GET /dl/windows HTTP/1.1" 302 5 "-" "x" "-"',
        '1.1.1.1 - - [15/Dec/2026:10:00:01 +0000] "GET /api/examples HTTP/1.1" 200 5 "-" "x" "-"']))
    assert "download Windows 0%" in text


def test_from_drops_earlier_days(monkeypatch, capsys):
    import io
    monkeypatch.setattr("sys.stdin", io.StringIO(LOG))
    monkeypatch.setattr("sys.argv", ["stats", "--from", "2026-12-16"])
    main()
    out = capsys.readouterr().out
    assert "2026-12-15" not in out and "2026-12-16" in out
