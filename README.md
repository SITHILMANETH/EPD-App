# PM2100 cumulative kWh reader

An OpenCV prototype for Schneider Electric EasyLogic PM2100 photographs. It extracts red LED pixels in HSV, separates the three display rows, groups illuminated segments into digits, applies deterministic seven-segment logic, detects decimal dots, joins rows, validates the cumulative value, and emits JSON. It does not use Tesseract or a neural-network probability.

## Project structure

```text
pm2100/                 Application package
  app.py                Streamlit interface
  desktop_app.py        Standalone Windows interface
  main.py               OCR pipeline and command-line interface
  detector.py           Display localization
  preprocessing.py      Red LED and row extraction
  seven_segment.py      Digit recognition
  excel_export.py       Persistent workbook log
  config.json           Recognition calibration
tests/                  Automated tests
Input_Images/           Local folder linked to batch image processing
run_app.bat             Start the Streamlit interface
run_desktop_app.bat     Start the desktop interface
build_standalone.bat    Build the Windows executable
```

## Setup (Python 3.11+)

From this directory on Windows PowerShell:

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
```

Put photographs in `samples/`; an example photograph is already copied to `samples/meter_01.jpg`. Originals outside this project are not changed.

## Simple drag-and-drop app

Install the requirements, then double-click `run_app.bat` or run:

```powershell
python -m streamlit run pm2100/app.py
```

Drop one or more panel images into the page. Every image is logged in
`output/meter_readings.xlsx`, which is also shown live and can be downloaded from
the page. Clear readings are marked `Captured`; unclear images are marked
`Retake required`. Dropping the exact same image again updates its row rather
than creating a duplicate.

## Standalone Windows desktop app

Run `run_desktop_app.bat` for the browser-free desktop version. Images can be
dropped onto its drop box or selected with **Add Images**. It shows the complete
Excel history and provides buttons to open the workbook and data folder. Enter
one or more recipient addresses in the email field to send the current workbook
through the locally signed-in Microsoft Outlook account.

Images can also be copied into `Input_Images/`. Click **Open Image Folder** to
open it or **Process Image Folder** to process every supported image it contains.
Packaged applications use `PM2100_Data/Input_Images` beside the executable.

The app rejects severely blurred or overexposed photographs with a specific
retake reason. Select any result and click **Verify Reading** to confirm or
correct it before it is used operationally; manually confirmed rows are marked
`Manually verified` in Excel.

To make a single Windows executable, run `build_standalone.bat`. The finished
file is `dist/PM2100_Meter_Reader.exe`. When launched, it keeps the workbook and
debug data in a `PM2100_Data` folder beside the executable.

## Recognition

```powershell
python -m pm2100.main --image samples/meter_01.jpg
python -m pm2100.main --image samples/meter_01.jpg --previous-reading 639600.000
python -m pm2100.main --image samples
```

Pass either one image or a folder. Folder mode processes every supported image in that folder and reports captured and retake-required counts. The program prints `Retake photo: kWh value could not be captured clearly.` for an unreadable image. A successful reading is appended to `output/readings.csv`. Every attempt saves intermediate images under `output/debug/`; failed and low-confidence attempts are never written as successful readings.

## Calibration

```powershell
python -m pm2100.main --image samples/meter_01.jpg --calibrate
```

Inspect `output/debug/calibration_roi.jpg`, `calibration_mask_rows.png`, row-box images, and per-digit segment overlays. Edit `pm2100/config.json` and repeat. Important settings are:

- `display_roi`: normalized `[left, top, right, bottom]` fallback ROI. Automatic quadrilateral detection is tried first.
- `hsv_lower_red_1` / `hsv_upper_red_1` and the corresponding range `2`: OpenCV HSV bounds for red.
- `fallback_rows`: normalized row bands used if the red-pixel projection cannot confidently find three bands.
- `segment_regions` and `segment_on_threshold`: normalized A–G sampling boxes and active-pixel threshold.
- `kwh_indicator_manual`: initial manual state. Set `check_kwh_indicator` to `true` to inspect `kwh_indicator_roi` instead.
- validation limits, expected digit count, maximum increase, and minimum confidence.

The display is perspective-warped to `display_size` before analysis. ROI and indicator coordinates refer to the complete source image; row and segment coordinates are normalized within their respective crops.

## Tests

```powershell
python -m pytest -q
```

If an old `pyreadline` package breaks pytest on a newer Windows Python, use a clean Python 3.11 virtual environment as recommended above (the current machine's global Python 3.14 has that unrelated compatibility issue).

Tests cover all ten segment tuples, concatenation and decimal preservation, malformed OCR, and cumulative-reading validation.

## Current limitations and image collection

This is a calibration-oriented prototype. Strong reflections, clipped LEDs, motion blur, red background reflections, unusual camera angles, or auto-detection selecting the meter face instead of its display can reduce accuracy. The manual ROI is intentionally the reliable fallback. Seven-segment sampling regions may need adjustment after reviewing normalized digit crops. The optional kWh indicator test is a simple red-pixel occupancy check and needs its ROI calibrated per camera setup.

For improvement, collect sharp full-resolution photos across daylight/artificial lighting, viewing angles, distances, and displayed digits. Keep the complete meter and label visible, avoid cropping, and record the verified reading in the filename or a separate CSV. Include several examples of every digit, decimal positions, both indicator states, reflections, and difficult-but-readable cases. Never overwrite the source photographs.
