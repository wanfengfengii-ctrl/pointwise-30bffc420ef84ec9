import argparse
import secrets
from contextlib import ExitStack
from pathlib import Path
from threading import Thread

from teaching.server import ServiceConfig, create_bench_server, create_teaching_server


def main(argv=None):
    parser = argparse.ArgumentParser(description="启动透色实验工作台及左右工位")
    parser.add_argument("--host", choices=("127.0.0.1",), default="127.0.0.1")
    parser.add_argument("--port", type=int, required=True)
    parser.add_argument("--data", type=Path, default=Path("lab-data"))
    args = parser.parse_args(argv)
    if not 0 <= args.port <= 65535:
        parser.error("端口须在 0–65535")

    station_key = secrets.token_hex(24)
    bench_config = ServiceConfig(args.data, {}, station_key)
    station_urls = {}
    try:
        with ExitStack() as resources:
            for side in ("left", "right"):
                address = (args.host, 0)
                bench = create_bench_server(bench_config, side, address)
                if bench.server_port == args.port:
                    with bench:
                        bench = create_bench_server(bench_config, side, address)
                resources.enter_context(bench)
                worker = Thread(target=bench.serve_forever, daemon=True)
                worker.start()
                resources.callback(worker.join)
                resources.callback(bench.shutdown)
                station_urls[side] = f"http://{args.host}:{bench.server_port}"

            config = ServiceConfig(args.data, station_urls, station_key)
            with create_teaching_server(config, (args.host, args.port)) as teaching:
                print(f"http://{args.host}:{teaching.server_port}/", flush=True)
                teaching.serve_forever()
    except KeyboardInterrupt:
        return


if __name__ == "__main__":
    main()
