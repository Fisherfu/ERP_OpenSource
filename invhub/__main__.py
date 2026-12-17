"""命令列入口：python -m invhub <指令>"""
import argparse
import sys
from datetime import date

from .config import Paths, load_config


def main(argv=None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")

    ap = argparse.ArgumentParser(prog="invhub", description="多倉庫進銷存整合 Demo")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("seed", help="產生示範資料（虛構倉庫的報表信件與模擬 ERP）")
    p.add_argument("--days", type=int, default=14)
    p.add_argument("--end", type=date.fromisoformat, help="最後一個報表日期，預設為昨天")
    sub.add_parser("ingest", help="擷取收件匣中的信件與附件")
    p = sub.add_parser("build", help="解析附件並寫入資料庫（增量）")
    p.add_argument("--rebuild", action="store_true", help="清除解析結果後全部重新解析")
    p = sub.add_parser("reconcile", help="與 ERP 庫存比對")
    p.add_argument("--date", help="比對日期，預設為最新報表日期")
    p = sub.add_parser("dashboard", help="產生儀表板（單一 HTML）")
    p.add_argument("--out", help="輸出路徑，預設為 data/output/dashboard.html")
    sub.add_parser("run", help="每日排程：ingest → build → reconcile → dashboard")
    p = sub.add_parser("serve", help="在本機提供儀表板瀏覽")
    p.add_argument("--port", type=int, default=8080)
    p.add_argument("--host", default="127.0.0.1")
    p = sub.add_parser("demo", help="一鍵示範：seed 後執行完整流程")
    p.add_argument("--end", type=date.fromisoformat)
    args = ap.parse_args(argv)

    paths, cfg = Paths.from_env(), load_config()

    if args.cmd in ("seed", "demo"):
        from .mock import seed
        info = seed(paths, days=getattr(args, "days", 14), end=args.end)
        print(f"已產生示範資料：{info['emails']} 封信（{info['start']} ～ {info['end']}），"
              f"ERP 庫存 {info['erp_rows']} 筆 → {paths.data}")
        if args.cmd == "seed":
            return 0
    if args.cmd in ("run", "demo"):
        from .pipeline import run
        ok, body = run(paths, cfg)
        print(body)
        if args.cmd == "demo":
            print(f"\n儀表板：{paths.output / 'dashboard.html'}")
        return 0 if ok else 1
    if args.cmd == "ingest":
        from .ingest import ingest
        print("擷取信件：", ingest(paths, cfg))
    elif args.cmd == "build":
        from .build import build
        print("建立資料庫：", build(paths, cfg, rebuild=args.rebuild))
    elif args.cmd == "reconcile":
        from .reconcile import reconcile
        print("ERP 比對：", reconcile(paths, cfg, as_of=args.date))
    elif args.cmd == "dashboard":
        from .dashboard import export
        print("儀表板：", export(paths, cfg, out=args.out))
    elif args.cmd == "serve":
        from .dashboard import serve
        serve(paths, host=args.host, port=args.port)
    return 0


if __name__ == "__main__":
    sys.exit(main())
