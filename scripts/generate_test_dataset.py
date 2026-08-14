"""
Generate test dataset: burn synthetic PHI text into half of clean DICOM images.
Outputs:
  data/test/with_phi/    - DICOMs with fake patient info burned into pixels
  data/test/without_phi/ - DICOMs with no burned-in text
  data/test/ground_truth.csv
"""
import glob, os, csv, random
import numpy as np
import pydicom
from PIL import Image, ImageDraw, ImageFont
from faker import Faker

fake = Faker()
random.seed(42)

RAW_DIR = "data/raw"
OUT_PHI = "data/test/with_phi"
OUT_CLEAN = "data/test/without_phi"
GT_CSV = "data/test/ground_truth.csv"

os.makedirs(OUT_PHI, exist_ok=True)
os.makedirs(OUT_CLEAN, exist_ok=True)


def fake_phi():
    name = fake.name().upper()
    dob = fake.date_of_birth(minimum_age=18, maximum_age=90).strftime("%m/%d/%Y")
    mrn = f"MRN{random.randint(1000000, 9999999)}"
    accession = f"ACC{random.randint(100000, 999999)}"
    return [name, f"DOB: {dob}", mrn, accession]


def burn_phi_onto_array(arr_uint8, phi_lines):
    """Overlay PHI text in top-left corner, white text, small font."""
    img = Image.fromarray(arr_uint8)
    if img.mode != "RGB":
        img = img.convert("RGB")
    draw = ImageDraw.Draw(img)

    font_size = max(20, arr_uint8.shape[0] // 60)
    try:
        font = ImageFont.truetype("/System/Library/Fonts/Helvetica.ttc", font_size)
    except Exception:
        font = ImageFont.load_default()

    x, y = 10, 10
    for line in phi_lines:
        # shadow for visibility
        draw.text((x + 1, y + 1), line, fill=(0, 0, 0), font=font)
        draw.text((x, y), line, fill=(255, 255, 255), font=font)
        y += font_size + 4

    return np.array(img.convert("L"))


def normalize_to_uint8(pixel_array):
    arr = pixel_array.astype(float)
    arr_min, arr_max = arr.min(), arr.max()
    if arr_max == arr_min:
        return np.zeros_like(arr, dtype=np.uint8)
    return ((arr - arr_min) / (arr_max - arr_min) * 255).astype(np.uint8)


def collect_deid_files():
    files = glob.glob(f"{RAW_DIR}/**/*.dcm", recursive=True)
    deid = []
    for f in files:
        ds = pydicom.dcmread(f, stop_before_pixels=True)
        pid = str(getattr(ds, "PatientID", ""))
        if not pid.startswith("Pseudo"):
            deid.append(f)
    return deid


def save_dcm_with_new_pixels(src_path, new_arr_uint8, dest_path):
    ds = pydicom.dcmread(src_path)
    orig = ds.pixel_array
    # Scale new_arr back to original dtype range
    orig_min, orig_max = orig.min(), orig.max()
    scaled = (new_arr_uint8.astype(float) / 255.0 * (orig_max - orig_min) + orig_min)
    ds.PixelData = scaled.astype(orig.dtype).tobytes()
    ds.save_as(dest_path)


def main():
    files = collect_deid_files()
    # Deduplicate by content size to avoid saving same image twice
    seen = set()
    unique = []
    for f in files:
        key = os.path.getsize(f)
        if key not in seen:
            seen.add(key)
            unique.append(f)
    files = unique

    random.shuffle(files)
    half = len(files) // 2
    phi_files = files[:half]
    clean_files = files[half:]

    print(f"Total unique images: {len(files)}")
    print(f"  With PHI:    {len(phi_files)}")
    print(f"  Without PHI: {len(clean_files)}")

    rows = []

    for i, src in enumerate(phi_files):
        ds = pydicom.dcmread(src, stop_before_pixels=True)
        mod = getattr(ds, "Modality", "UNK")
        fname = f"{mod}_{i:03d}_phi.dcm"
        dest = os.path.join(OUT_PHI, fname)

        phi_lines = fake_phi()
        ds_full = pydicom.dcmread(src)
        arr = normalize_to_uint8(ds_full.pixel_array)
        burned = burn_phi_onto_array(arr, phi_lines)
        save_dcm_with_new_pixels(src, burned, dest)

        rows.append({
            "filename": fname,
            "has_burned_in_phi": True,
            "phi_text": " | ".join(phi_lines),
            "modality": mod,
            "source": os.path.basename(src),
        })
        print(f"  [PHI]   {fname} — {phi_lines[0]}")

    for i, src in enumerate(clean_files):
        ds = pydicom.dcmread(src, stop_before_pixels=True)
        mod = getattr(ds, "Modality", "UNK")
        fname = f"{mod}_{i:03d}_clean.dcm"
        dest = os.path.join(OUT_CLEAN, fname)

        import shutil
        shutil.copy2(src, dest)

        rows.append({
            "filename": fname,
            "has_burned_in_phi": False,
            "phi_text": "",
            "modality": mod,
            "source": os.path.basename(src),
        })
        print(f"  [CLEAN] {fname}")

    with open(GT_CSV, "w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=["filename", "has_burned_in_phi", "phi_text", "modality", "source"])
        writer.writeheader()
        writer.writerows(rows)

    print(f"\nGround truth: {GT_CSV}")


if __name__ == "__main__":
    main()
