# 原証拠と再現結果

原 ZIP はバイト列を保持し、SHA-256・長さ・ZIP CRC を照合しています。80 MiB を超える ZIP は連番 part に分割しています。各 *.zip.manifest.json に順序、長さ、SHA-256 があります。

分割されている場合は、新しい出力パスを指定して復元してください。

```bash
python reassemble_evidence.py --manifest evidence.zip.manifest.json --output /tmp/selfgoal-evidence.zip
python reassemble_evidence.py --manifest prepare_evidence.zip.manifest.json --output /tmp/selfgoal-prepare.zip
```

未分割の evidence.zip / prepare_evidence.zip はそのまま利用できます。元証拠内の暗号化 reasoning は原バイトのまま保存し、内容は表示・復号しません。report_ja.md が研究結論、independent_audit.json が独立監査、reproduction_receipt.json が再現の記録です。保存・再現処理の PASS は、研究仮説の PASS を意味しません。新しいモデル API 呼出しは 0 件です。
