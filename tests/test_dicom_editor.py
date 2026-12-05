import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from pydicom import dcmread as read_dicom
from pydicom.dataset import FileDataset, FileMetaDataset
from pydicom.uid import ExplicitVRLittleEndian, generate_uid

from dicom_editor import DICOM_VRS, apply_operations, create_operation, parse_tag, process_source


def write_test_dicom(path: Path) -> None:
    meta = FileMetaDataset()
    meta.MediaStorageSOPClassUID = generate_uid()
    meta.MediaStorageSOPInstanceUID = generate_uid()
    meta.TransferSyntaxUID = ExplicitVRLittleEndian
    dataset = FileDataset(str(path), {}, file_meta=meta, preamble=b"\0" * 128)
    dataset.SOPClassUID = meta.MediaStorageSOPClassUID
    dataset.SOPInstanceUID = meta.MediaStorageSOPInstanceUID
    dataset.PatientName = "Original^Name"
    dataset.save_as(path, enforce_file_format=True)


class DicomEditorTests(unittest.TestCase):
    def test_parse_tag_accepts_hex_and_keyword(self) -> None:
        self.assertEqual(parse_tag("(0010,0010)"), parse_tag("PatientName"))
        self.assertEqual(parse_tag("00100010"), parse_tag("PatientName"))

    def test_apply_add_modify_delete(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "sample.dcm"
            write_test_dicom(path)
            from pydicom import dcmread

            dataset = dcmread(path)
            apply_operations(
                dataset,
                [
                    create_operation("Add", "PatientID", "P-100", "LO"),
                    create_operation("Modify", "PatientName", "Changed^Name", "PN"),
                    create_operation("Delete", "PatientID"),
                ],
            )
            self.assertEqual(dataset.PatientName, "Changed^Name")
            self.assertNotIn(parse_tag("PatientID"), dataset)

    def test_add_private_tag_with_explicit_vr_and_multiple_values(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "sample.dcm"
            write_test_dicom(path)
            from pydicom import dcmread

            dataset = dcmread(path)
            apply_operations(
                dataset,
                [
                    create_operation("Add", "(0011,0010)", "DICOM_TAG_EDITOR", "LO"),
                    create_operation("Add", "(0011,1001)", "one\\two", "LO"),
                ],
            )
            self.assertEqual(list(dataset[parse_tag("(0011,1001)")].value), ["one", "two"])

    def test_single_file_processing_writes_to_output_directory(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "sample.dcm"
            write_test_dicom(source)
            original_bytes = source.read_bytes()
            output = root / "edited"

            result = process_source(
                source,
                output,
                [create_operation("Modify", "PatientName", "Single^Edited", "PN")],
            )

            self.assertEqual((result.processed, result.failed), (1, 0))
            self.assertTrue((output / "sample.dcm").is_file())
            self.assertEqual(source.read_bytes(), original_bytes)

    def test_directory_output_cannot_be_nested_under_input(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "input"
            source.mkdir()

            with self.assertRaisesRegex(ValueError, "不能位于输入文件夹内部"):
                process_source(
                    source,
                    source / "output",
                    [create_operation("Delete", "PatientName")],
                )

    def test_read_failure_is_reported_and_batch_continues(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "input"
            source.mkdir()
            (source / "broken.dcm").write_bytes(b"bad")
            write_test_dicom(source / "good.dcm")
            output = root / "output"
            real_dcmread = read_dicom

            def read_with_failure(path: Path):
                if path.name == "broken.dcm":
                    raise ValueError("invalid test header")
                return real_dcmread(path)

            with patch("dicom_editor.dcmread", side_effect=read_with_failure):
                result = process_source(
                    source,
                    output,
                    [create_operation("Modify", "PatientName", "Batch^Edited", "PN")],
                )

            self.assertEqual((result.processed, result.failed), (1, 1))
            self.assertIn("invalid test header", result.errors[0])
            self.assertTrue((output / "good.dcm").is_file())

    def test_failed_operation_does_not_write_partial_output(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "sample.dcm"
            write_test_dicom(source)
            output = root / "output"

            result = process_source(
                source,
                output,
                [
                    create_operation("Modify", "PatientName", "Changed^Name", "PN"),
                    create_operation("Modify", "PatientID", "Missing", "LO"),
                ],
            )

            self.assertEqual((result.processed, result.failed), (0, 1))
            self.assertFalse((output / "sample.dcm").exists())

    def test_batch_recurses_preserves_original_and_skips_non_dicom(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "input"
            nested = source / "nested"
            nested.mkdir(parents=True)
            dicom_path = nested / "sample.dcm"
            write_test_dicom(dicom_path)
            original_bytes = dicom_path.read_bytes()
            (source / "notes.txt").write_text("not a DICOM file", encoding="utf-8")
            output = root / "output"

            result = process_source(
                source,
                output,
                [create_operation("Modify", "PatientName", "Batch^Edited", "PN")],
            )

            self.assertEqual((result.processed, result.skipped, result.failed), (1, 1, 0))
            self.assertEqual(dicom_path.read_bytes(), original_bytes)
            from pydicom import dcmread

            edited = dcmread(output / "nested" / "sample.dcm")
            self.assertEqual(edited.PatientName, "Batch^Edited")

    def test_existing_tag_rejects_add_without_writing_output(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "sample.dcm"
            write_test_dicom(source)
            output = root / "output"

            result = process_source(
                source,
                output,
                [create_operation("Add", "PatientName", "Duplicate", "PN")],
            )

            self.assertEqual(result.processed, 0)
            self.assertEqual(result.failed, 1)
            self.assertFalse((output / "sample.dcm").exists())

    def test_all_standard_vrs_are_available(self) -> None:
        self.assertEqual(
            set(DICOM_VRS),
            {
                "AE", "AS", "AT", "CS", "DA", "DS", "DT", "FD", "FL", "IS",
                "LO", "LT", "OB", "OD", "OF", "OL", "OV", "OW", "PN", "SH",
                "SL", "SQ", "SS", "ST", "SV", "TM", "UC", "UI", "UL", "UN",
                "UR", "US", "UT", "UV",
            },
        )

    def test_delete_does_not_require_vr_or_value(self) -> None:
        operation = create_operation("Delete", "PatientName", "ignored value", "not a VR")
        self.assertEqual((operation.action, operation.vr, operation.value), ("Delete", "", ""))

    def test_vr_validation_rejects_invalid_values_and_accepts_valid_values(self) -> None:
        self.assertEqual(create_operation("Add", "PatientName", "Smith^Jane", "PN").value, "Smith^Jane")
        self.assertEqual(create_operation("Add", "PatientID", "00123", "LO").value, "00123")
        with self.assertRaisesRegex(ValueError, "VR DA"):
            create_operation("Add", "StudyDate", "2025/99/99", "DA")
        with self.assertRaisesRegex(ValueError, "VR US"):
            create_operation("Add", "Rows", "not-a-number", "US")
        with self.assertRaisesRegex(ValueError, "标准 VR"):
            create_operation("Add", "PatientName", "Smith", "LO")
        with self.assertRaisesRegex(ValueError, "VR US"):
            create_operation("Add", "Rows", "65536", "US")
        self.assertEqual(
            create_operation("Add", "(0011,1001)", "0010,0010", "AT").value,
            "0010,0010",
        )
        self.assertEqual(
            create_operation("Add", "(0011,1010)", "00 FF", "OB").value,
            "00 FF",
        )
        with self.assertRaisesRegex(ValueError, "序列型 Tag"):
            create_operation("Add", "(0011,1011)", "plain text", "SQ")


if __name__ == "__main__":
    unittest.main()
