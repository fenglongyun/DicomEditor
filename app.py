from __future__ import annotations

import queue
import threading
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

from dicom_editor import DICOM_VRS, TagOperation, create_operation, process_source


class DicomTagEditor:
    def __init__(self, root: tk.Tk) -> None:
        self.root = root
        self.root.title("DICOM Tag 批量编辑器")
        self.root.geometry("940x700")
        self.root.minsize(800, 600)
        self.operations: list[TagOperation] = []
        self.events: queue.Queue[tuple[str, object]] = queue.Queue()
        self.worker: threading.Thread | None = None
        self.source_path = tk.StringVar()
        self.output_path = tk.StringVar()
        self.action = tk.StringVar(value="增加")
        self.tag_text = tk.StringVar()
        self.value_text = tk.StringVar()
        self.vr_text = tk.StringVar()
        self.tag_placeholder = "示例：(0010,0010) 或 PatientName"
        self.tag_is_placeholder = True
        self.status_text = tk.StringVar(value="请选择一个 DICOM 文件或文件夹。")
        self.tag_text.set(self.tag_placeholder)
        self._build_ui()
        self.root.after(100, self._poll_events)

    def _build_ui(self) -> None:
        self.root.columnconfigure(0, weight=1)
        self.root.rowconfigure(2, weight=1)

        source_frame = ttk.LabelFrame(self.root, text="输入与输出", padding=10)
        source_frame.grid(row=0, column=0, sticky="ew", padx=12, pady=(12, 6))
        source_frame.columnconfigure(1, weight=1)

        ttk.Label(source_frame, text="输入路径").grid(row=0, column=0, sticky="w", padx=(0, 8), pady=4)
        ttk.Entry(source_frame, textvariable=self.source_path).grid(row=0, column=1, sticky="ew", pady=4)
        ttk.Button(source_frame, text="选择文件", command=self._choose_file).grid(row=0, column=2, padx=4)
        ttk.Button(source_frame, text="选择文件夹", command=self._choose_folder).grid(row=0, column=3, padx=4)

        ttk.Label(source_frame, text="输出文件夹").grid(row=1, column=0, sticky="w", padx=(0, 8), pady=4)
        ttk.Entry(source_frame, textvariable=self.output_path).grid(row=1, column=1, sticky="ew", pady=4)
        ttk.Button(source_frame, text="浏览", command=self._choose_output).grid(row=1, column=2, columnspan=2, sticky="ew", padx=4)
        ttk.Label(
            source_frame,
            text="原始文件不会被覆盖；文件夹模式会保留输入目录中的相对路径。",
            foreground="#555",
        ).grid(row=2, column=1, columnspan=3, sticky="w", pady=(2, 0))

        operation_frame = ttk.LabelFrame(self.root, text="Tag 操作列表", padding=10)
        operation_frame.grid(row=1, column=0, sticky="ew", padx=12, pady=6)
        operation_frame.columnconfigure(1, weight=1)

        ttk.Label(operation_frame, text="操作").grid(row=0, column=0, sticky="w", padx=(0, 6))
        self.action_combo = ttk.Combobox(
            operation_frame,
            textvariable=self.action,
            values=("增加", "修改", "删除"),
            state="readonly",
            width=8,
        )
        self.action_combo.grid(row=0, column=1, sticky="w", padx=(0, 12))
        ttk.Label(operation_frame, text="Tag").grid(row=0, column=2, sticky="w", padx=(0, 6))
        tag_entry = ttk.Entry(operation_frame, textvariable=self.tag_text, width=27)
        tag_entry.grid(row=0, column=3, sticky="ew", padx=(0, 12))
        tag_entry.bind("<FocusIn>", self._clear_tag_placeholder)
        tag_entry.bind("<FocusOut>", self._restore_tag_placeholder)
        ttk.Label(operation_frame, text="VR").grid(row=0, column=4, sticky="w", padx=(0, 6))
        self.vr_combo = ttk.Combobox(
            operation_frame,
            textvariable=self.vr_text,
            values=DICOM_VRS,
            state="readonly",
            width=7,
        )
        self.vr_combo.grid(row=0, column=5, sticky="w", padx=(0, 12))
        ttk.Label(operation_frame, text="值").grid(row=0, column=6, sticky="w", padx=(0, 6))
        self.value_entry = ttk.Entry(operation_frame, textvariable=self.value_text)
        self.value_entry.grid(row=0, column=7, sticky="ew", padx=(0, 8))
        ttk.Button(operation_frame, text="添加操作", command=self._add_operation).grid(row=0, column=8)
        operation_frame.columnconfigure(7, weight=1)
        self.action_combo.bind("<<ComboboxSelected>>", self._update_action_fields)

        ttk.Label(
            operation_frame,
            text="多值用反斜杠分隔；二进制 VR 填十六进制字节（如 00 FF）。SQ 序列值暂不支持文本编辑。",
            foreground="#555",
        ).grid(row=1, column=0, columnspan=9, sticky="w", pady=(6, 8))

        self.operation_table = ttk.Treeview(
            operation_frame,
            columns=("action", "tag", "vr", "value"),
            show="headings",
            height=5,
        )
        for column, title, width in (
            ("action", "操作", 80),
            ("tag", "Tag", 130),
            ("vr", "VR", 70),
            ("value", "值", 400),
        ):
            self.operation_table.heading(column, text=title)
            self.operation_table.column(column, width=width, anchor="w")
        self.operation_table.grid(row=2, column=0, columnspan=9, sticky="ew")
        ttk.Button(operation_frame, text="移除选中操作", command=self._remove_operation).grid(
            row=3, column=8, sticky="e", pady=(8, 0)
        )
        self._update_action_fields()

    def _clear_tag_placeholder(self, _event: tk.Event[tk.Misc]) -> None:
        if self.tag_is_placeholder:
            self.tag_text.set("")
            self.tag_is_placeholder = False

    def _restore_tag_placeholder(self, _event: tk.Event[tk.Misc]) -> None:
        if not self.tag_text.get().strip():
            self.tag_text.set(self.tag_placeholder)
            self.tag_is_placeholder = True

    def _update_action_fields(self, _event: tk.Event[tk.Misc] | None = None) -> None:
        is_delete = self.action.get() == "删除"
        self.vr_combo.configure(state="disabled" if is_delete else "readonly")
        self.value_entry.configure(state="disabled" if is_delete else "normal")
        if is_delete:
            self.vr_text.set("")
            self.value_text.set("")

        log_frame = ttk.LabelFrame(self.root, text="运行日志", padding=10)
        log_frame.grid(row=2, column=0, sticky="nsew", padx=12, pady=6)
        log_frame.rowconfigure(0, weight=1)
        log_frame.columnconfigure(0, weight=1)
        self.log = tk.Text(log_frame, height=10, state="disabled", wrap="word")
        self.log.grid(row=0, column=0, sticky="nsew")
        scroll = ttk.Scrollbar(log_frame, orient="vertical", command=self.log.yview)
        scroll.grid(row=0, column=1, sticky="ns")
        self.log.configure(yscrollcommand=scroll.set)

        bottom = ttk.Frame(self.root, padding=(12, 4, 12, 12))
        bottom.grid(row=3, column=0, sticky="ew")
        bottom.columnconfigure(0, weight=1)
        ttk.Label(bottom, textvariable=self.status_text).grid(row=0, column=0, sticky="w")
        self.start_button = ttk.Button(bottom, text="开始批量处理", command=self._start)
        self.start_button.grid(row=0, column=1, padx=(8, 0))

    def _choose_file(self) -> None:
        selected = filedialog.askopenfilename(
            title="选择 DICOM 文件",
            filetypes=(("DICOM 文件", "*.dcm"), ("所有文件", "*.*")),
        )
        if selected:
            self._set_source(Path(selected))

    def _choose_folder(self) -> None:
        selected = filedialog.askdirectory(title="选择 DICOM 文件夹")
        if selected:
            self._set_source(Path(selected))

    def _set_source(self, source: Path) -> None:
        self.source_path.set(str(source))
        self.output_path.set(str(source.parent / f"{source.stem if source.is_file() else source.name}_edited"))

    def _choose_output(self) -> None:
        selected = filedialog.askdirectory(title="选择输出文件夹")
        if selected:
            self.output_path.set(selected)

    def _add_operation(self) -> None:
        action_map = {"增加": "Add", "修改": "Modify", "删除": "Delete"}
        try:
            operation = create_operation(
                action_map[self.action.get()],
                "" if self.tag_is_placeholder else self.tag_text.get(),
                self.value_text.get(),
                self.vr_text.get(),
            )
        except ValueError as exc:
            messagebox.showerror("操作无效", str(exc), parent=self.root)
            return

        self.operations.append(operation)
        display_vr = operation.vr or "-"
        self.operation_table.insert(
            "",
            "end",
            iid=str(len(self.operations) - 1),
            values=(self.action.get(), str(operation.tag), display_vr, operation.value),
        )
        self.tag_text.set(self.tag_placeholder)
        self.tag_is_placeholder = True
        self.value_text.set("")
        self.vr_text.set("")

    def _remove_operation(self) -> None:
        selected = self.operation_table.selection()
        if not selected:
            return
        indexes = sorted((int(item) for item in selected), reverse=True)
        for index in indexes:
            del self.operations[index]
        self._refresh_operations()

    def _refresh_operations(self) -> None:
        for item in self.operation_table.get_children():
            self.operation_table.delete(item)
        action_labels = {"Add": "增加", "Modify": "修改", "Delete": "删除"}
        for index, operation in enumerate(self.operations):
            self.operation_table.insert(
                "",
                "end",
                iid=str(index),
                values=(
                    action_labels[operation.action],
                    str(operation.tag),
                    operation.vr or "-",
                    operation.value,
                ),
            )

    def _append_log(self, text: str) -> None:
        self.log.configure(state="normal")
        self.log.insert("end", text + "\n")
        self.log.see("end")
        self.log.configure(state="disabled")

    def _start(self) -> None:
        source_text = self.source_path.get().strip()
        output_text = self.output_path.get().strip()
        if not source_text or not output_text:
            messagebox.showerror("路径缺失", "请选择输入路径和输出文件夹。", parent=self.root)
            return
        if not self.operations:
            messagebox.showerror("缺少操作", "请至少添加一条 Tag 操作。", parent=self.root)
            return

        source = Path(source_text)
        output = Path(output_text)
        self.start_button.configure(state="disabled")
        self.status_text.set("正在扫描并处理文件...")
        self._append_log(f"开始处理：{source}")

        operations = list(self.operations)

        def run() -> None:
            try:
                result = process_source(
                    source,
                    output,
                    operations,
                    lambda current, total, name: self.events.put(("progress", (current, total, name))),
                )
                self.events.put(("done", result))
            except Exception as exc:
                self.events.put(("fatal", str(exc)))

        self.worker = threading.Thread(target=run, daemon=True)
        self.worker.start()

    def _poll_events(self) -> None:
        while True:
            try:
                event, payload = self.events.get_nowait()
            except queue.Empty:
                break

            if event == "progress":
                current, total, name = payload
                self.status_text.set(f"正在处理 {current}/{total}：{name}")
            elif event == "done":
                result = payload
                self.start_button.configure(state="normal")
                self.status_text.set(
                    f"完成：成功 {result.processed}，跳过非 DICOM {result.skipped}，失败 {result.failed}"
                )
                self._append_log(
                    f"处理结束：成功 {result.processed}，跳过非 DICOM {result.skipped}，失败 {result.failed}"
                )
                for error in result.errors:
                    self._append_log(f"失败：{error}")
                self._append_log(f"输出位置：{self.output_path.get()}")
            elif event == "fatal":
                self.start_button.configure(state="normal")
                self.status_text.set("处理未完成。")
                self._append_log(f"错误：{payload}")
                messagebox.showerror("处理失败", str(payload), parent=self.root)

        self.root.after(100, self._poll_events)


def main() -> None:
    root = tk.Tk()
    DicomTagEditor(root)
    root.mainloop()


if __name__ == "__main__":
    main()
