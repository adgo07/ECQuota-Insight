"""保留旧命令入口，防止按历史说明误写现行标准库。"""


def main() -> None:
    raise SystemExit(
        "历史范围更新工具已退役。旧版 46 项范围包含已退出本产品的 GB 47834—2026，禁止用旧清单覆盖当前目录。"
        "请从现行批准映射和 data/definitions 开展独立标准开发任务。"
    )


if __name__ == "__main__":
    main()
