from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Literal

from pydicom import dcmread
from pydicom.datadict import dictionary_VR, tag_for_keyword
from pydicom.dataelem import DataElement
from pydicom.dataset import Dataset
from pydicom.errors import InvalidDicomError
from pydicom import config
from pydicom.tag import BaseTag, Tag

Action = Literal["Add", "Modify", "Delete"]
DICOM_VRS = (
    "AE", "AS", "AT", "CS", "DA", "DS", "DT", "FD", "FL", "IS", "LO",
    "LT", "OB", "OD", "OF", "OL", "OV", "OW", "PN", "SH", "SL", "SQ",
    "SS", "ST", "SV", "TM", "UC", "UI", "UL", "UN", "UR", "US", "UT",
    "UV",
)
_INTEGER_VRS = {"SL", "SS", "SV", "UL", "US", "UV"}
_FLOAT_VRS = {"FD", "FL"}
_BINARY_VR_UNITS = {"OB": 1, "OD": 8, "OF": 4, "OL": 4, "OV": 8, "OW": 2, "UN": 1}


@dataclass(frozen=True)
class TagOperation:
    action: Action
    tag: BaseTag
    value: str = ""
    vr: str = ""


@dataclass
class BatchResult:
    processed: int = 0
    skipped: int = 0
    failed: int = 0
    errors: list[str] = field(default_factory=list)


def parse_tag(value: str) -> BaseTag:
    text = value.strip()
    keyword_tag = tag_for_keyword(text)
    if keyword_tag is not None:
        return Tag(keyword_tag)

    if text.startswith("(") and text.endswith(")"):
        parts = text[1:-1].replace(",", " ").split()
        if len(parts) != 2:
            raise ValueError("Tag 格式应为 (0010,0010)、00100010 或标准关键字。")
        group_text, element_text = parts
    else:
        compact = text.replace(",", "").replace(" ", "")
        if len(compact) != 8:
            raise ValueError("Tag 格式应为 (0010,0010)、00100010 或标准关键字。")
        group_text, element_text = compact[:4], compact[4:]

    try:
        return Tag(int(group_text, 16), int(element_text, 16))
    except ValueError as exc:
        raise ValueError("Tag 必须由 8 位十六进制数字组成。") from exc


def create_operation(action: str, tag_text: str, value: str = "", vr: str = "") -> TagOperation:
    if action not in ("Add", "Modify", "Delete"):
        raise ValueError("请选择增加、修改或删除操作。")

    tag = parse_tag(tag_text)
    if action == "Delete":
        return TagOperation(action, tag)

    cleaned_vr = vr.strip().upper()
    if cleaned_vr not in DICOM_VRS:
        raise ValueError("请选择有效的 DICOM VR 类型。")
    if not value.strip():
        raise ValueError("增加或修改操作必须填写 Tag 值。")

    try:
        expected_vrs = dictionary_VR(tag).split(" or ")
    except KeyError:
        expected_vrs = []
    if expected_vrs and cleaned_vr not in expected_vrs:
        raise ValueError(f"{tag} 的标准 VR 为 {' 或 '.join(expected_vrs)}，与所选 {cleaned_vr} 不符。")

    validate_value_for_vr(tag, cleaned_vr, value)
    return TagOperation(action, tag, value, cleaned_vr)


def validate_value_for_vr(tag: BaseTag, vr: str, value: str) -> object:
    if vr == "SQ":
        raise ValueError("SQ 是序列型 Tag，不能用普通文本值编辑。")

    try:
        if vr in _BINARY_VR_UNITS:
            compact = "".join(value.split())
            if len(compact) % 2:
                raise ValueError("二进制 VR 请使用偶数个十六进制字符（例如 00 FF）。")
            try:
                converted: object = bytes.fromhex(compact)
            except ValueError as exc:
                raise ValueError("二进制 VR 请填写十六进制字节（例如 00 FF）。") from exc
            unit = _BINARY_VR_UNITS[vr]
            if len(converted) % unit:
                raise ValueError(f"{vr} 的数据长度必须是 {unit} 字节的整数倍。")
        else:
            values = value.split("\\")
            multiple = len(values) > 1
            if vr in _INTEGER_VRS:
                converted_values = [int(item, 10) for item in values]
            elif vr in _FLOAT_VRS:
                converted_values = [float(item) for item in values]
            elif vr == "AT":
                converted_values = [parse_tag(item) for item in values]
            else:
                converted_values = values

            converted = converted_values if multiple else converted_values[0]

        element = DataElement(tag, vr, converted, validation_mode=config.RAISE)
    except (TypeError, ValueError, OverflowError) as exc:
        raise ValueError(f"值不符合 VR {vr} 的 DICOM 标准：{exc}") from exc

    return element.value


def apply_operations(dataset: Dataset, operations: list[TagOperation]) -> None:
    for operation in operations:
        tag = operation.tag
        exists = tag in dataset

        if operation.action == "Add":
            if exists:
                raise ValueError(f"{tag}: Tag 已存在，不能增加。")
            vr = operation.vr
            if not vr:
                try:
                    vr = dictionary_VR(tag)
                except KeyError as exc:
                    raise ValueError(f"{tag}: 未知 Tag，请手动填写 VR。") from exc
            if " or " in vr:
                raise ValueError(f"{tag}: 此 Tag 的 VR 有歧义，请手动填写 VR。")
            if vr != operation.vr:
                raise ValueError(f"{tag}: 操作中选择的 VR {operation.vr} 与 Tag 的 VR {vr} 不一致。")
            value = validate_value_for_vr(tag, operation.vr, operation.value)
            dataset.add_new(tag, vr, value)
        elif operation.action == "Modify":
            if not exists:
                raise ValueError(f"{tag}: Tag 不存在，不能修改。")
            if dataset[tag].VR != operation.vr:
                raise ValueError(
                    f"{tag}: 文件中的 VR 是 {dataset[tag].VR}，与选择的 {operation.vr} 不一致。"
                )
            dataset[tag].value = validate_value_for_vr(tag, operation.vr, operation.value)
        else:
            if not exists:
                raise ValueError(f"{tag}: Tag 不存在，不能删除。")
            del dataset[tag]


def _is_within(path: Path, parent: Path) -> bool:
    try:
        path.relative_to(parent)
        return True
    except ValueError:
        return False


def process_source(
    source: Path,
    output_dir: Path,
    operations: list[TagOperation],
    progress: Callable[[int, int, str], None] | None = None,
) -> BatchResult:
    source = source.expanduser().resolve()
    output_dir = output_dir.expanduser().resolve()
    if not source.exists():
        raise FileNotFoundError(f"找不到输入路径：{source}")
    if not source.is_file() and not source.is_dir():
        raise ValueError("输入必须是 DICOM 文件或文件夹。")
    if source.is_dir() and _is_within(output_dir, source):
        raise ValueError("输出文件夹不能位于输入文件夹内部，以免重复扫描或覆盖源文件。")
    if not operations:
        raise ValueError("请至少添加一条 Tag 操作。")

    files = [source] if source.is_file() else sorted(path for path in source.rglob("*") if path.is_file())
    result = BatchResult()
    output_dir.mkdir(parents=True, exist_ok=True)

    for index, file_path in enumerate(files, start=1):
        display_path = str(file_path)
        if progress is not None:
            progress(index, len(files), display_path)

        try:
            dataset = dcmread(file_path)
        except InvalidDicomError:
            result.skipped += 1
            continue
        except (OSError, EOFError) as exc:
            result.failed += 1
            result.errors.append(f"{display_path}: {exc}")
            continue
        except Exception as exc:
            result.failed += 1
            result.errors.append(f"{display_path}: {exc}")
            continue

        try:
            apply_operations(dataset, operations)
            relative_path = Path(file_path.name) if source.is_file() else file_path.relative_to(source)
            destination = output_dir / relative_path
            destination.parent.mkdir(parents=True, exist_ok=True)
            if destination.exists():
                raise FileExistsError(f"输出文件已存在：{destination}")

            temporary_path = destination.with_name(destination.name + ".tmp")
            try:
                dataset.save_as(temporary_path, enforce_file_format=True)
                temporary_path.replace(destination)
            finally:
                if temporary_path.exists():
                    temporary_path.unlink()
            result.processed += 1
        except Exception as exc:
            result.failed += 1
            result.errors.append(f"{display_path}: {exc}")

    return result
