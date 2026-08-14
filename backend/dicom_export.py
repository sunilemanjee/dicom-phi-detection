"""Convert a redacted JPEG to a minimal valid DICOM file."""
import io
import datetime
from pathlib import Path

import numpy as np
from PIL import Image
import pydicom
from pydicom.dataset import Dataset, FileDataset
from pydicom.uid import generate_uid, ExplicitVRLittleEndian


def jpeg_to_dicom(jpeg_path: str | Path, source_file_name: str = "") -> bytes:
    """
    Convert JPEG at jpeg_path to a DICOM byte string.
    Patient fields are set to REDACTED — PHI has been removed by redaction.
    Returns raw bytes suitable for HTTP download.
    """
    img = Image.open(str(jpeg_path)).convert("RGB")
    arr = np.array(img, dtype=np.uint8)
    rows, cols, samples = arr.shape

    file_meta = Dataset()
    file_meta.MediaStorageSOPClassUID = "1.2.840.10008.5.1.4.1.1.7"  # Secondary Capture
    sop_uid = generate_uid()
    file_meta.MediaStorageSOPInstanceUID = sop_uid
    file_meta.TransferSyntaxUID = ExplicitVRLittleEndian
    file_meta.ImplementationClassUID = generate_uid()

    ds = FileDataset(None, {}, file_meta=file_meta, preamble=b"\x00" * 128)
    ds.is_implicit_VR = False
    ds.is_little_endian = True

    now = datetime.datetime.now()
    ds.PatientName = "REDACTED^REDACTED"
    ds.PatientID = "REDACTED"
    ds.PatientBirthDate = ""
    ds.PatientSex = ""

    ds.StudyDate = now.strftime("%Y%m%d")
    ds.StudyTime = now.strftime("%H%M%S")
    ds.AccessionNumber = ""
    ds.ReferringPhysicianName = ""
    ds.StudyDescription = "PHI Redacted DICOM Export"
    ds.SeriesDescription = source_file_name or "redacted"
    ds.Modality = "OT"  # Other — original modality unknown post-redaction
    ds.StudyInstanceUID = generate_uid()
    ds.SeriesInstanceUID = generate_uid()
    ds.SOPClassUID = "1.2.840.10008.5.1.4.1.1.7"
    ds.SOPInstanceUID = sop_uid
    ds.SeriesNumber = 1
    ds.InstanceNumber = 1
    ds.ImageType = ["DERIVED", "SECONDARY"]

    ds.SamplesPerPixel = samples
    ds.PhotometricInterpretation = "RGB"
    ds.PlanarConfiguration = 0  # interleaved RGB
    ds.Rows = rows
    ds.Columns = cols
    ds.BitsAllocated = 8
    ds.BitsStored = 8
    ds.HighBit = 7
    ds.PixelRepresentation = 0
    ds.PixelData = arr.tobytes()

    buf = io.BytesIO()
    pydicom.dcmwrite(buf, ds)
    return buf.getvalue()
