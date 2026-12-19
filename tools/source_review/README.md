# 原文人工核验工具

这些工具接受本地文件并将结果写入指定输出。运行各脚本的 `--help` 查看参数。提取结果供逐项原文复核。

| 操作 | 脚本 | 额外依赖 |
|---|---|---|
| 从标准原文文本或逐页 JSON 提取限额表候选行 | `extract_standard_table_candidates.py` | 无 |
| 按历史范围清单从汇编文本提取候选行 | `extract_compilation_candidates.py` | 无 |
| 提取 PDF 内嵌图像 | `extract_pdf_images.py` | `pypdf` |
| 渲染 PDF 页面 | `render_pdf_pages.py` | `pypdfium2` |
| 将图像编排为检查图 | `make_contact_sheet.py` | `Pillow` |
