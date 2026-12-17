"""Phase 1 GUI: register a student with 5-10 webcam face photos.

Beginner-friendly flow:
1. Type name, roll number and class.
2. Click 'Start camera'.
3. Click 'Capture photo' (or enable Auto capture) until you have 5-10 photos.
4. Click 'Save student'.

The images are saved in data/faces/<roll_number>/ and their paths are stored
in SQLite. Recognition is handled by recognition.py and builds automatically.
"""

import sqlite3
import time
import tkinter as tk
from tkinter import messagebox, ttk

import cv2
from PIL import Image, ImageTk

from config import (
    AUTO_CAPTURE_DELAY,
    CLASS_OPTIONS,
    DEFAULT_PHOTOS,
    MAX_PHOTOS,
    MIN_PHOTOS,
    normalise_roll_number,
)
from database import get_student_by_roll, init_db, save_registration
from face_capture import FaceCapture
from biometrics import encrypt_face_files


class RegistrationApp:
    def __init__(self, root: tk.Tk) -> None:
        self.root = root
        self.root.title("Student Registration - Classroom Face Attendance")
        self.root.geometry("940x660")
        self.root.minsize(860, 600)

        init_db()
        self.camera = FaceCapture()

        self.is_streaming = False
        self.after_id = None
        self.current_crop = None
        self.face_count = 0
        self.bbox = None
        self.captured_paths: list = []
        self.auto_var = tk.BooleanVar(value=False)
        self.next_auto_at = 0.0
        self.photo_ref = None  # keeps Tkinter's image object alive

        self.name_var = tk.StringVar()
        self.roll_var = tk.StringVar()
        self.student_code_var = tk.StringVar()
        self.class_var = tk.StringVar(value="CSE-A")  # change default if you like
        self.guardian_name_var = tk.StringVar()
        self.guardian_contact_var = tk.StringVar()
        self.student_contact_var = tk.StringVar()
        self.consent_var = tk.BooleanVar(value=False)
        self.photo_count_var = tk.StringVar(value=str(DEFAULT_PHOTOS))
        self.status_var = tk.StringVar(
            value="Ready. Fill the form, start the camera, then capture photos."
        )

        self._build_ui()
        self.root.protocol("WM_DELETE_WINDOW", self.on_close)
        self.root.bind("<space>", self.on_space)

    # -----------------------------------------------------------------------
    # UI
    # -----------------------------------------------------------------------
    def _build_ui(self) -> None:
        main = ttk.Frame(self.root, padding=14)
        main.pack(fill=tk.BOTH, expand=True)

        title = ttk.Label(
            main,
            text="Register Student",
            font=("Segoe UI", 18, "bold"),
        )
        title.grid(row=0, column=0, columnspan=2, sticky="w", pady=(0, 12))

        # ----- Left: form -----
        form = ttk.LabelFrame(main, text="Student details", padding=12)
        form.grid(row=1, column=0, sticky="nsew", padx=(0, 12))

        ttk.Label(form, text="Name *").grid(row=0, column=0, sticky="w", pady=6)
        ttk.Entry(form, textvariable=self.name_var, width=30).grid(
            row=0, column=1, sticky="ew", pady=6
        )

        ttk.Label(form, text="Roll number *").grid(row=1, column=0, sticky="w", pady=6)
        ttk.Entry(form, textvariable=self.roll_var, width=30).grid(
            row=1, column=1, sticky="ew", pady=6
        )

        ttk.Label(form, text="Student ID").grid(row=2, column=0, sticky="w", pady=6)
        ttk.Entry(form, textvariable=self.student_code_var, width=30).grid(
            row=2, column=1, sticky="ew", pady=6
        )

        ttk.Label(form, text="Class *").grid(row=3, column=0, sticky="w", pady=6)
        ttk.Combobox(
            form,
            textvariable=self.class_var,
            values=list(CLASS_OPTIONS),
            width=27,
        ).grid(row=3, column=1, sticky="ew", pady=6)

        ttk.Label(form, text="Guardian name").grid(row=4, column=0, sticky="w", pady=6)
        ttk.Entry(form, textvariable=self.guardian_name_var, width=30).grid(
            row=4, column=1, sticky="ew", pady=6
        )

        ttk.Label(form, text="Guardian email/phone").grid(
            row=5, column=0, sticky="w", pady=6
        )
        ttk.Entry(form, textvariable=self.guardian_contact_var, width=30).grid(
            row=5, column=1, sticky="ew", pady=6
        )

        ttk.Label(form, text="Student email/phone").grid(
            row=6, column=0, sticky="w", pady=6
        )
        ttk.Entry(form, textvariable=self.student_contact_var, width=30).grid(
            row=6, column=1, sticky="ew", pady=6
        )

        ttk.Label(form, text="Photos needed").grid(row=7, column=0, sticky="w", pady=6)
        ttk.Combobox(
            form,
            textvariable=self.photo_count_var,
            values=[str(i) for i in range(MIN_PHOTOS, MAX_PHOTOS + 1)],
            state="readonly",
            width=27,
        ).grid(row=7, column=1, sticky="ew", pady=6)

        hint = ttk.Label(
            form,
            text=(
                "Use letters/numbers/-/_ in the roll number.\n"
                "Good light + plain background = better photos."
            ),
            foreground="#555555",
            justify=tk.LEFT,
        )
        hint.grid(row=8, column=0, columnspan=2, sticky="w", pady=(10, 4))

        self.count_var = tk.StringVar(value=f"Captured: 0 / {DEFAULT_PHOTOS}")
        ttk.Label(form, textvariable=self.count_var, font=("Segoe UI", 10, "bold")).grid(
            row=9, column=0, columnspan=2, sticky="w", pady=(10, 2)
        )

        button_row = ttk.Frame(form)
        button_row.grid(row=10, column=0, columnspan=2, sticky="ew", pady=(8, 0))

        self.start_button = ttk.Button(
            button_row, text="Start camera", command=self.start_camera
        )
        self.start_button.pack(side=tk.LEFT, padx=(0, 6))

        self.stop_button = ttk.Button(
            button_row, text="Stop camera", command=self.stop_camera, state="disabled"
        )
        self.stop_button.pack(side=tk.LEFT, padx=(0, 6))

        self.auto_button = ttk.Button(
            button_row, text="Auto capture: OFF", command=self.toggle_auto
        )
        self.auto_button.pack(side=tk.LEFT)

        self.capture_button = ttk.Button(
            form,
            text="Capture photo  (Space)",
            command=lambda: self._capture_current(silent=False),
        )
        self.capture_button.grid(row=11, column=0, columnspan=2, sticky="ew", pady=(8, 4))

        ttk.Checkbutton(
            form,
            text="Guardian/student consents to face-data storage *",
            variable=self.consent_var,
        ).grid(row=12, column=0, columnspan=2, sticky="w", pady=(4, 2))

        self.save_button = ttk.Button(
            form,
            text="Save student",
            command=self.save_student,
            state="disabled",
        )
        self.save_button.grid(row=13, column=0, columnspan=2, sticky="ew", pady=4)

        ttk.Button(form, text="Clear form", command=self.reset_form).grid(
            row=14, column=0, columnspan=2, sticky="ew", pady=4
        )

        form.columnconfigure(1, weight=1)

        # ----- Right: camera preview -----
        preview = ttk.LabelFrame(main, text="Live webcam", padding=12)
        preview.grid(row=1, column=1, sticky="nsew")

        self.video_label = ttk.Label(
            preview,
            text="Camera is off.\nClick 'Start camera' to begin.",
            anchor=tk.CENTER,
            background="#202020",
            foreground="#dddddd",
        )
        self.video_label.pack(fill=tk.BOTH, expand=True)

        status_bar = ttk.Label(
            main,
            textvariable=self.status_var,
            relief=tk.SUNKEN,
            anchor=tk.W,
            padding=6,
        )
        status_bar.grid(row=2, column=0, columnspan=2, sticky="ew", pady=(12, 0))

        main.columnconfigure(0, weight=0, minsize=330)
        main.columnconfigure(1, weight=1)
        main.rowconfigure(1, weight=1)

    # -----------------------------------------------------------------------
    # Camera preview loop
    # -----------------------------------------------------------------------
    def start_camera(self) -> None:
        if self.is_streaming:
            return
        try:
            self.camera.start()
            self.is_streaming = True
            self.start_button.configure(state="disabled")
            self.stop_button.configure(state="normal")
            self._set_status("Camera on. Show one face and capture 5-10 photos.")
            self.update_frame()
        except Exception as exc:
            messagebox.showerror("Camera error", str(exc))

    def stop_camera(self) -> None:
        self.is_streaming = False
        if self.after_id is not None:
            self.root.after_cancel(self.after_id)
            self.after_id = None
        self.camera.stop()
        self.current_crop = None
        self.face_count = 0
        self.bbox = None
        self.auto_var.set(False)
        self.auto_button.configure(text="Auto capture: OFF")
        self.start_button.configure(state="normal")
        self.stop_button.configure(state="disabled")
        self.video_label.configure(
            image="",
            text="Camera is off.\nClick 'Start camera' to begin.",
        )
        self.photo_ref = None
        self._set_status("Camera stopped. Captured photos are kept.")

    def update_frame(self) -> None:
        if not self.is_streaming:
            return

        try:
            frame = self.camera.read_frame()
            crop, count, bbox = self.camera.detect_one_face(frame)
            self.current_crop = crop
            self.face_count = count
            self.bbox = bbox

            # Auto capture: only when exactly one face is visible.
            if (
                self.auto_var.get()
                and self.current_crop is not None
                and time.monotonic() >= self.next_auto_at
            ):
                if self._capture_current(silent=True):
                    self.next_auto_at = time.monotonic() + AUTO_CAPTURE_DELAY

            display = frame.copy()
            target = self._target_count()
            captured = len(self.captured_paths)

            if count == 1:
                x1, y1, x2, y2 = bbox
                cv2.rectangle(display, (x1, y1), (x2, y2), (0, 220, 0), 2)
                label = f"Face OK  ({captured}/{target})"
                colour = (0, 220, 0)
            elif count == 0:
                label = "No face detected - look at the camera"
                colour = (0, 165, 255)
            else:
                label = f"{count} faces detected - show only one student"
                colour = (0, 0, 255)

            cv2.putText(
                display,
                label,
                (12, 32),
                cv2.FONT_HERSHEY_SIMPLEX,
                0.7,
                colour,
                2,
                cv2.LINE_AA,
            )

            rgb = cv2.cvtColor(display, cv2.COLOR_BGR2RGB)
            image = Image.fromarray(rgb)
            image.thumbnail((640, 460))
            self.photo_ref = ImageTk.PhotoImage(image)
            self.video_label.configure(image=self.photo_ref, text="")

        except Exception as exc:
            self.stop_camera()
            messagebox.showerror("Camera error", str(exc))
            return

        self.after_id = self.root.after(30, self.update_frame)

    # -----------------------------------------------------------------------
    # Capturing and saving
    # -----------------------------------------------------------------------
    def _target_count(self) -> int:
        try:
            value = int(self.photo_count_var.get())
            return min(max(value, MIN_PHOTOS), MAX_PHOTOS)
        except (TypeError, ValueError):
            return DEFAULT_PHOTOS

    def _set_status(self, text: str) -> None:
        self.status_var.set(text)

    def _update_count_label(self) -> None:
        target = self._target_count()
        self.count_var.set(f"Captured: {len(self.captured_paths)} / {target}")
        self.save_button.configure(
            state="normal" if len(self.captured_paths) >= MIN_PHOTOS else "disabled"
        )

    def _capture_current(self, silent: bool = False) -> bool:
        """Capture the currently detected face crop. Returns True on success."""
        if not self.is_streaming or self.current_crop is None:
            if not silent:
                messagebox.showinfo(
                    "No face", "Start the camera and make sure exactly one face is visible."
                )
            return False

        if len(self.captured_paths) >= self._target_count():
            if not silent:
                messagebox.showinfo(
                    "Enough photos",
                    f"You already captured {self._target_count()} photos. "
                    "You can save the student now.",
                )
            return False

        try:
            roll = normalise_roll_number(self.roll_var.get())
        except ValueError as exc:
            self._set_status(str(exc))
            if not silent:
                messagebox.showwarning("Roll number", str(exc))
            return False

        if get_student_by_roll(roll) is not None:
            message = f"Roll number {roll} is already registered."
            self._set_status(message)
            if not silent:
                messagebox.showwarning("Duplicate roll number", message)
            return False

        try:
            path = self.camera.save_crop(self.current_crop, roll)
        except Exception as exc:
            messagebox.showerror("Save image error", str(exc))
            return False

        self.captured_paths.append(path)
        self._update_count_label()
        self._set_status(f"Saved photo {len(self.captured_paths)} for {roll}.")
        return True

    def toggle_auto(self) -> None:
        new_value = not self.auto_var.get()
        self.auto_var.set(new_value)
        self.next_auto_at = 0.0
        self.auto_button.configure(
            text=f"Auto capture: {'ON' if new_value else 'OFF'}"
        )
        self._set_status(
            "Auto capture ON. Move your head slightly between photos."
            if new_value
            else "Auto capture OFF."
        )

    def on_space(self, event=None) -> None:
        # Do not steal the spacebar while typing in a text box.
        if isinstance(self.root.focus_get(), (tk.Entry, ttk.Entry)):
            return
        self._capture_current(silent=False)

    def save_student(self) -> None:
        name = self.name_var.get().strip()
        class_name = self.class_var.get().strip()

        if not name or not class_name:
            messagebox.showwarning("Missing details", "Name and class are required.")
            return

        if not self.consent_var.get():
            messagebox.showwarning(
                "Consent required",
                "The guardian/student must consent to face-data storage before "
                "the photos can be saved.",
            )
            return

        try:
            roll = normalise_roll_number(self.roll_var.get())
        except ValueError as exc:
            messagebox.showwarning("Roll number", str(exc))
            return

        if len(self.captured_paths) < MIN_PHOTOS:
            messagebox.showwarning(
                "More photos needed",
                f"Please capture at least {MIN_PHOTOS} photos.",
            )
            return

        if get_student_by_roll(roll) is not None:
            messagebox.showwarning(
                "Duplicate roll number",
                f"Roll number {roll} is already registered.",
            )
            return

        try:
            student_id = save_registration(
                name,
                roll,
                class_name,
                self.captured_paths,
                student_code=self.student_code_var.get(),
                guardian_name=self.guardian_name_var.get(),
                guardian_contact=self.guardian_contact_var.get(),
                student_contact=self.student_contact_var.get(),
                consent_given=self.consent_var.get(),
                consent_note="Recorded during desktop registration",
            )
            encrypt_face_files(self.captured_paths)
        except sqlite3.IntegrityError:
            messagebox.showerror(
                "Not saved",
                "A student with this roll number already exists. No photos were kept.",
            )
            self.reset_form(delete_files=True)
            return
        except Exception as exc:
            messagebox.showerror("Not saved", f"Database error: {exc}")
            self.reset_form(delete_files=True)
            return

        count = len(self.captured_paths)
        messagebox.showinfo(
            "Student saved",
            f"{name} ({roll}) saved with {count} photos.\nDatabase ID: {student_id}",
        )
        self.reset_form()

    def _delete_captured_files(self) -> None:
        """Remove photos ONLY when the database save failed."""
        for path in self.captured_paths:
            try:
                path.unlink(missing_ok=True)
            except OSError:
                pass
        self.captured_paths.clear()

    def reset_form(self, delete_files: bool = False) -> None:
        """Clear the form. Keep saved photos unless delete_files=True."""
        if delete_files:
            self._delete_captured_files()
        else:
            # After a successful save the files are real student data.
            self.captured_paths.clear()

        self.name_var.set("")
        self.roll_var.set("")
        self.student_code_var.set("")
        self.class_var.set("CSE-A")
        self.guardian_name_var.set("")
        self.guardian_contact_var.set("")
        self.student_contact_var.set("")
        self.consent_var.set(False)
        self.photo_count_var.set(str(DEFAULT_PHOTOS))
        self.auto_var.set(False)
        self.auto_button.configure(text="Auto capture: OFF")
        self.current_crop = None
        self.face_count = 0
        self.bbox = None
        self.next_auto_at = 0.0
        self._update_count_label()
        self._set_status("Form cleared. Ready for the next student.")

    def on_close(self) -> None:
        self.is_streaming = False
        if self.after_id is not None:
            self.root.after_cancel(self.after_id)
        self.camera.stop()
        self.root.destroy()


def main() -> None:
    root = tk.Tk()
    RegistrationApp(root)
    root.mainloop()


if __name__ == "__main__":
    main()
