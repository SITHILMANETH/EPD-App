"""Standalone Windows desktop UI for the PM2100 meter reader."""
from __future__ import annotations

import hashlib
import os
from pathlib import Path
import queue
import re
import subprocess
import sys
import threading
import tkinter as tk
from tkinter import filedialog, messagebox, simpledialog, ttk

try:
    from tkinterdnd2 import DND_FILES, TkinterDnD
except ImportError:
    DND_FILES = None
    TkinterDnD = None

from pm2100.excel_export import read_excel_rows, record_excel
from pm2100.main import IMAGE_EXTENSIONS, RETAKE_MESSAGE, load_config, process


def resource_path(name: str) -> Path:
    base = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))
    return base / name


def data_folder() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent / "PM2100_Data"
    return Path(__file__).resolve().parents[1] / "output"


def input_image_folder() -> Path:
    """Return the folder watched for images added outside the application."""
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent / "PM2100_Data" / "Input_Images"
    return Path(__file__).resolve().parents[1] / "Input_Images"


class MeterReaderApp:
    def __init__(self, root: tk.Tk) -> None:
        self.root = root
        self.output = data_folder()
        self.image_folder = input_image_folder()
        self.image_folder.mkdir(parents=True, exist_ok=True)
        self.workbook = self.output / "meter_readings.xlsx"
        self.config = load_config(resource_path("config.json"))
        self.pending: list[tuple[Path, str | None]] = []
        self.row_ids: dict[str, str] = {}
        self.events: queue.Queue[tuple[str, object]] = queue.Queue()
        self.processing = False
        root.title("PM2100 Meter Reader")
        root.geometry("1000x700")
        root.minsize(800, 560)
        self._build_ui()
        self.refresh_table()
        self.root.after(100, self._poll_events)

    def _build_ui(self) -> None:
        frame = ttk.Frame(self.root, padding=18)
        frame.pack(fill="both", expand=True)
        ttk.Label(frame, text="PM2100 Meter Reader", font=("Segoe UI", 20, "bold")).pack(anchor="w")
        ttk.Label(frame, text="Add or drop meter photographs. Every image and result is recorded in Excel.").pack(anchor="w", pady=(2, 14))
        self.drop_box = tk.Label(frame, text="Drop images here\n\nor click Add Images", relief="ridge",
                                 borderwidth=2, height=7, bg="#f2f6fa", fg="#28445f",
                                 font=("Segoe UI", 12))
        self.drop_box.pack(fill="x")
        self.drop_box.bind("<Button-1>", lambda _event: self.choose_images())
        if DND_FILES is not None:
            self.drop_box.drop_target_register(DND_FILES)
            self.drop_box.dnd_bind("<<Drop>>", self._on_drop)

        controls = ttk.Frame(frame)
        controls.pack(fill="x", pady=10)
        self.add_button = ttk.Button(controls, text="Add Images", command=self.choose_images)
        self.add_button.pack(side="left")
        ttk.Button(controls, text="Process Image Folder", command=self.process_image_folder).pack(
            side="left", padx=(8, 0)
        )
        ttk.Button(controls, text="Retake Selected", command=self.retake_selected).pack(side="left", padx=(8, 0))
        ttk.Button(controls, text="Verify Reading", command=self.verify_selected).pack(side="left", padx=(8, 0))
        ttk.Button(controls, text="Open Excel", command=self.open_excel).pack(side="left", padx=8)
        ttk.Button(controls, text="Open Data Folder", command=self.open_folder).pack(side="left")
        ttk.Button(controls, text="Open Image Folder", command=self.open_image_folder).pack(side="left", padx=(8, 0))
        ttk.Button(controls, text="Refresh", command=self.refresh_table).pack(side="right")

        email_frame = ttk.Frame(frame)
        email_frame.pack(fill="x", pady=(0, 10))
        ttk.Label(email_frame, text="Email address:").pack(side="left")
        self.email_address = tk.StringVar()
        ttk.Entry(email_frame, textvariable=self.email_address, width=42).pack(
            side="left", padx=(8, 8), fill="x", expand=True
        )
        self.email_button = ttk.Button(email_frame, text="Email Excel Data", command=self.email_data)
        self.email_button.pack(side="right")
        self.status = tk.StringVar(value="Ready")
        ttk.Label(frame, textvariable=self.status).pack(anchor="w", pady=(0, 8))
        self.progress = ttk.Progressbar(frame, mode="determinate")
        self.progress.pack(fill="x", pady=(0, 12))

        columns = ("time", "image", "reading", "status", "confidence", "warnings")
        self.table = ttk.Treeview(frame, columns=columns, show="headings", height=14)
        headings = {"time": "Time (UTC)", "image": "Image", "reading": "Reading (kWh)",
                    "status": "Status", "confidence": "Confidence", "warnings": "Notes"}
        widths = {"time": 150, "image": 170, "reading": 110, "status": 120,
                  "confidence": 90, "warnings": 290}
        for column in columns:
            self.table.heading(column, text=headings[column])
            self.table.column(column, width=widths[column], anchor="w")
        scrollbar = ttk.Scrollbar(frame, orient="vertical", command=self.table.yview)
        self.table.configure(yscrollcommand=scrollbar.set)
        self.table.pack(side="left", fill="both", expand=True)
        scrollbar.pack(side="right", fill="y")

    def choose_images(self) -> None:
        names = filedialog.askopenfilenames(title="Select meter images",
            filetypes=[("Image files", "*.jpg *.jpeg *.png *.bmp *.tif *.tiff")])
        self.add_paths([Path(name) for name in names])

    def _on_drop(self, event: object) -> None:
        self.add_paths([Path(name) for name in self.root.tk.splitlist(event.data)])

    def process_image_folder(self) -> None:
        images = sorted(
            path for path in self.image_folder.iterdir()
            if path.is_file() and path.suffix.lower() in IMAGE_EXTENSIONS
        )
        if not images:
            messagebox.showinfo(
                "No images",
                f"Add JPG, PNG, BMP, or TIFF images to:\n\n{self.image_folder}",
            )
            return
        self.add_paths(images)

    def add_paths(self, paths: list[Path]) -> None:
        images = [p for p in paths if p.is_file() and p.suffix.lower() in IMAGE_EXTENSIONS]
        if not images:
            if paths:
                messagebox.showwarning("No images", "Please add JPG, PNG, BMP, or TIFF images.")
            return
        self.pending.extend((path, None) for path in images)
        if not self.processing:
            self.processing = True
            self.add_button.configure(state="disabled")
            threading.Thread(target=self._process_pending, daemon=True).start()

    def retake_selected(self) -> None:
        selected = self.table.selection()
        if not selected:
            messagebox.showinfo("Select a row", "Select a Retake required row first.")
            return
        item = selected[0]
        values = self.table.item(item, "values")
        if len(values) > 3 and values[3] == "Captured":
            if not messagebox.askyesno("Replace reading", "This reading was captured. Replace it anyway?"):
                return
        name = filedialog.askopenfilename(title="Choose the new retake photo",
            filetypes=[("Image files", "*.jpg *.jpeg *.png *.bmp *.tif *.tiff")])
        if not name:
            return
        path = Path(name)
        if path.suffix.lower() not in IMAGE_EXTENSIONS:
            messagebox.showwarning("Not an image", "Please choose a supported image file.")
            return
        self.pending.append((path, self.row_ids[item]))
        if not self.processing:
            self.processing = True
            self.add_button.configure(state="disabled")
            threading.Thread(target=self._process_pending, daemon=True).start()

    def verify_selected(self) -> None:
        """Allow an operator to confirm or correct a selected OCR result."""
        selected = self.table.selection()
        if not selected:
            messagebox.showinfo("Select a row", "Select a reading row first.")
            return
        item = selected[0]
        values = self.table.item(item, "values")
        current = values[2] if len(values) > 2 else ""
        entered = simpledialog.askstring(
            "Verify meter reading",
            "Enter the reading exactly as shown on the meter (kWh):",
            initialvalue=current,
            parent=self.root,
        )
        if entered is None:
            return
        entered = entered.strip().replace(",", "")
        if not re.fullmatch(r"\d+(?:\.\d+)?", entered):
            messagebox.showwarning("Invalid reading", "Enter digits with at most one decimal point.")
            return
        reading = float(entered)
        if not self.config["value_min"] <= reading <= self.config["value_max"]:
            messagebox.showwarning("Invalid reading", "The reading is outside the configured range.")
            return
        image_name = values[1] if len(values) > 1 else "Manually verified"
        result = {
            "success": True,
            "reading_kwh": reading,
            "confidence": 1.0,
            "kwh_indicator_active": True,
            "warnings": ["Operator manually verified the reading"],
            "status": "Manually verified",
        }
        try:
            record_excel(result, image_name, self.row_ids[item], self.workbook)
        except PermissionError:
            messagebox.showerror("Excel file open", "Close meter_readings.xlsx and try again.")
            return
        self.refresh_table()
        self.status.set(f"Manually verified {reading:.3f} kWh")

    def _process_pending(self) -> None:
        batch = self.pending[:]
        self.pending.clear()
        total = len(batch)
        for index, (path, replacement_id) in enumerate(batch, 1):
            self.events.put(("progress", (index - 1, total, f"Reading {path.name}...")))
            try:
                image_id = replacement_id or hashlib.sha256(path.read_bytes()).hexdigest()[:16]
                # Each photograph can be a different panel/meter, so it must not
                # be compared against the preceding photograph's reading.
                result = process(path, self.config, self.output, None, False, separate_debug=True)
            except Exception as exc:
                image_id = hashlib.sha256(str(path).encode()).hexdigest()[:16]
                result = {"success": False, "reading_kwh": None, "confidence": 0.0,
                          "warnings": [str(exc)], "message": RETAKE_MESSAGE}
            try:
                record_excel(result, path.name, image_id, self.workbook)
                message = (f"Captured {result['reading_kwh']:.3f} kWh from {path.name}"
                           if result.get("success") else f"Retake required: {path.name}")
            except PermissionError:
                message = "Close meter_readings.xlsx and add the image again."
            self.events.put(("progress", (index, total, message)))
        self.events.put(("done", total))

    def _poll_events(self) -> None:
        try:
            while True:
                kind, payload = self.events.get_nowait()
                if kind == "progress":
                    current, total, message = payload
                    self.progress.configure(maximum=max(1, total), value=current)
                    self.status.set(message)
                elif kind == "done":
                    self.refresh_table()
                    if self.pending:
                        threading.Thread(target=self._process_pending, daemon=True).start()
                    else:
                        self.processing = False
                        self.add_button.configure(state="normal")
                elif kind == "email_result":
                    success, message = payload
                    self.email_button.configure(state="normal")
                    self.status.set(message)
                    if success:
                        messagebox.showinfo("Email sent", message)
                    else:
                        messagebox.showerror("Email failed", message)
        except queue.Empty:
            pass
        self.root.after(100, self._poll_events)

    def refresh_table(self) -> None:
        for item in self.table.get_children():
            self.table.delete(item)
        self.row_ids.clear()
        try:
            rows = read_excel_rows(self.workbook)
        except PermissionError:
            self.status.set("Close the Excel file to refresh the table.")
            return
        for row in reversed(rows):
            confidence = row.get("Confidence")
            reading = row.get("Reading (kWh)")
            item = self.table.insert("", "end", values=(row.get("Timestamp (UTC)", ""),
                row.get("Image name", ""), f"{float(reading):.3f}" if reading is not None else "",
                row.get("Status", ""), f"{float(confidence):.0%}" if confidence is not None else "",
                row.get("Warnings", "")))
            stored_id = row.get("Image ID")
            if not stored_id:
                stored_id = hashlib.sha256(
                    f"{row.get('Timestamp (UTC)', '')}|{row.get('Image name', '')}".encode()
                ).hexdigest()[:16]
            self.row_ids[item] = str(stored_id)
        self.status.set(f"Ready — {len(rows)} image record(s)")

    def open_excel(self) -> None:
        if not self.workbook.exists():
            messagebox.showinfo("No data", "Add an image first to create the Excel file.")
            return
        os.startfile(self.workbook)

    def open_folder(self) -> None:
        self.output.mkdir(parents=True, exist_ok=True)
        os.startfile(self.output)

    def open_image_folder(self) -> None:
        self.image_folder.mkdir(parents=True, exist_ok=True)
        os.startfile(self.image_folder)

    def email_data(self) -> None:
        recipient = self.email_address.get().strip()
        addresses = [address.strip() for address in recipient.split(";") if address.strip()]
        email_pattern = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
        if not addresses or any(not email_pattern.fullmatch(address) for address in addresses):
            messagebox.showwarning("Invalid address", "Enter a valid email address. Use ; between multiple addresses.")
            return
        if not self.workbook.exists():
            messagebox.showinfo("No data", "Add an image first to create the Excel file.")
            return
        if not messagebox.askyesno(
            "Send Excel data",
            f"Send meter_readings.xlsx to:\n\n{'; '.join(addresses)}?",
        ):
            return
        self.email_button.configure(state="disabled")
        self.status.set("Sending Excel data through Outlook...")
        threading.Thread(
            target=self._send_outlook_email,
            args=(";".join(addresses),),
            daemon=True,
        ).start()

    def _send_outlook_email(self, recipient: str) -> None:
        script = r"""
$ErrorActionPreference = 'Stop'
$outlook = New-Object -ComObject Outlook.Application
$mail = $outlook.CreateItem(0)
$mail.To = $env:PM2100_EMAIL_TO
$mail.Subject = 'PM2100 panel meter readings'
$mail.Body = "Attached is the latest PM2100 panel meter reading data.`r`n`r`nSent from PM2100 Meter Reader."
$mail.Attachments.Add($env:PM2100_EMAIL_FILE) | Out-Null
$mail.Send()
"""
        environment = os.environ.copy()
        environment["PM2100_EMAIL_TO"] = recipient
        environment["PM2100_EMAIL_FILE"] = str(self.workbook.resolve())
        try:
            completed = subprocess.run(
                ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", script],
                capture_output=True,
                text=True,
                timeout=60,
                env=environment,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            if completed.returncode != 0:
                detail = completed.stderr.strip() or "Outlook could not send the message."
                raise RuntimeError(detail)
            self.events.put(("email_result", (True, f"Excel data sent to {recipient}.")))
        except Exception as exc:
            self.events.put(("email_result", (False, str(exc))))


def main() -> None:
    root = TkinterDnD.Tk() if TkinterDnD is not None else tk.Tk()
    MeterReaderApp(root)
    root.mainloop()


if __name__ == "__main__":
    main()
