import json, os, sys
sys.stdout.reconfigure(encoding="utf-8")
d = r"C:\QuantDesk\research_opt\audit"
for f in ("live_vs_backtest.md", "findings.json"):
    p = os.path.join(d, f)
    b = open(p, "rb").read()
    print(f, len(b), "BOM" if b[:3] == b"\xef\xbb\xbf" else "noBOM", "CRLF" if b"\r\n" in b else "LF")
    t = b.decode("utf-8")
    print("  chars", len(t), "lines", t.count("\n") + 1)
j = json.load(open(os.path.join(d, "findings.json"), encoding="utf-8"))
print("findings", len(j["findings"]), "high", sum(1 for x in j["findings"] if x["severity"] == "high"))
md = open(os.path.join(d, "live_vs_backtest.md"), encoding="utf-8").read()
for k in ("3226", "H1", "M12", "待验证", "### 高", "## 8."):
    print(k, k in md)
