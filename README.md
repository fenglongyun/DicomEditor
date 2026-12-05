# DICOM Tag 批量编辑器

一个基于 Python、Tkinter 和 pydicom 的桌面工具，可对单个 DICOM 文件或文件夹中的 DICOM 文件批量增加、修改和删除多个 Tag。

## 功能

- 选择单个 DICOM 文件，或递归扫描文件夹。
- 在一次任务中配置多条 Tag 增加、修改、删除操作。
- Tag 支持 `(0010,0010)`、`00100010` 和标准关键字（如 `PatientName`）。
- VR 提供 DICOM 标准中的全部类型下拉选择；增加和修改操作会校验 Tag 与 VR 是否匹配，并按所选 VR 检查值格式。
- 多值使用反斜杠分隔，例如 `Value1\Value2`。
- 删除操作只需要 Tag 编号，无需填写 VR 或 Tag 值。
- 二进制 VR 使用十六进制字节输入，例如 `00 FF`；SQ 序列 Tag 不能通过文本框编辑。
- 原始文件不会被覆盖。结果写入单独的输出文件夹；文件夹模式保留目录结构。
- 已存在的输出文件不会被覆盖；非 DICOM 文件会跳过，单文件错误会记录在日志中。

## 运行

需要 Python 3.10 或更新版本。Windows 通常已包含 Tkinter。

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
python app.py
```

增加私有 Tag 时请选择正确的 VR。修改和删除仅作用于输入文件中已存在的 Tag；增加仅作用于输入文件中尚不存在的 Tag。一次文件处理中的操作若有失败，该文件不会写入输出目录。

## 构建 Windows 可执行程序

在 Windows PowerShell 中运行：

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements-build.txt
.\build_exe.cmd
```

生成的单文件 GUI 程序位于 `dist\DicomTagEditor.exe`。PyInstaller 需要在 Windows 上构建 Windows 程序；首次启动单文件程序时可能需要几秒钟解压运行依赖。
