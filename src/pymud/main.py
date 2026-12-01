"""pymud 的主函数入口。"""
from __future__ import annotations

import os, sys
from pathlib import Path
from typing import Optional
from argparse import ArgumentParser
from app_framework.core.server import Server
from pymud.app import create_app


def normalize_startup_dir_argv(argv: list[str], init_dir: Path) -> None:
    """把 argv 里 ``-s`` 的值就地改写成绝对路径（幂等）。

    框架的 ``/lifecycle/restart`` 用 ``os.execv`` 原样重放 ``sys.argv`` 实现
    "零停机重启"，而本文件随后就把 cwd ``chdir`` 进了启动目录。若 argv 里留着
    相对的 ``-s ./userscripts``，重放时它会在**已 chdir** 的目录上再解析一次，
    每次重启往下一层漂（``userscripts/userscripts/...``），相对的 ``db_url``
    跟着一起下潜。

    改写成绝对路径后，重放多少次都指向同一目录。
    """
    for i, token in enumerate(argv):
        if token in ("-s", "--startup_dir"):
            if i + 1 < len(argv):
                argv[i + 1] = str(init_dir)
        elif token.startswith("--startup_dir="):
            argv[i] = f"--startup_dir={init_dir}"


def main(init_dir: Optional[str] = None) -> None:
    parser = ArgumentParser(prog="pymud", description="PyMUD命令行参数帮助")

    subparsers = parser.add_subparsers(help="init用于初始化运行环境")
    # par_init = subparsers.add_parser(
    #     "init",
    #     description="初始化pymud运行环境, 包括建立脚本目录, 创建默认配置文件, 创建样例脚本等.",
    # )
    # par_init.add_argument(
    #     "-d",
    #     "--dir",
    #     dest="dir",
    #     metavar="dir",
    #     type=str,
    #     help="指定构建脚本目录的名称, 不指定时会根据操作系统选择不同默认值",
    # )
    # par_init.set_defaults(func=init_pymud_env)

    parser.add_argument(
        "-d",
        "--debug",
        dest="debug",
        action="store_true",
        default=False,
        help="指定以调试模式进入PyMUD。此时，系统log等级将设置为logging.NOTSET, 所有log数据均会被记录。默认不启用。",
    )
    parser.add_argument(
        "-l",
        "--logfile",
        dest="logfile",
        metavar="logfile",
        default="pymud.log",
        help="指定调试模式下记录文件名，不指定时，默认为当前目录下的pymud.log",
    )
    parser.add_argument(
        "-a",
        "--appendmode",
        dest="filemode",
        action="store_true",
        default=True,
        help="指定log文件的访问模式是否为append尾部添加模式，默认为True。当为False时，使用w模式，即每次运行清空之前记录",
    )
    parser.add_argument(
        "-s",
        "--startup_dir",
        dest="startup_dir",
        metavar="startup_dir",
        default=".",
        help="指定启动目录，默认为当前目录。使用该参数可以在任何目录下，通过指定脚本目录来启动",
    )


    args = parser.parse_args()

    init_dir = Path(args.startup_dir).resolve()
    # 必须在 chdir 之前归一化：restart 的 os.execv 会原样重放 argv。
    normalize_startup_dir_argv(sys.argv, init_dir)
    sys.path.append(f"{init_dir}")
    os.chdir(init_dir)

    app = create_app(init_dir)
    server = Server(app)
    server.run()


if __name__ == "__main__":
    main()
