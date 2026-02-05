"""Simple GUI for Teams Meeting Audio to Notes

Provides Start/Stop controls to capture audio while a Microsoft Teams
meeting is in progress, then transcribes, formats notes, and emails them
to participants.
"""

import threading
import time
import os
import subprocess
import shutil
import tempfile
from pathlib import Path
import tkinter as tk
from tkinter import ttk, messagebox, filedialog

from src.config import Config
from src.logger import setup_logger
from src.audio_capture import AudioCapture
from src.transcription import get_transcriber
from src.note_formatter import MeetingNoteFormatter
from src.email_sender import EmailSender


logger = setup_logger('teams_notes.gui')


class TeamsNotesGUI:
    def __init__(self, root: tk.Tk):
        self.root = root
        self.root.title("Teams Meeting Notes")
        self.root.geometry("640x480")

        # State
        self.stop_event = threading.Event()
        self.worker_thread = None

        # Form variables
        self.var_title = tk.StringVar(value="Team Meeting")
        self.var_participants = tk.StringVar(value="")
        self.var_message = tk.StringVar(value="")
        self.var_status = tk.StringVar(value="Idle")

        # Layout
        self._build_ui()
        # Processing flag to prevent concurrent operations
        self.is_processing = False

    def _build_ui(self):
        frm = ttk.Frame(self.root, padding=12)
        frm.pack(fill=tk.BOTH, expand=True)

        # Meeting title
        ttk.Label(frm, text="Meeting Title").grid(row=0, column=0, sticky=tk.W)
        ttk.Entry(frm, textvariable=self.var_title, width=40).grid(row=0, column=1, sticky=tk.EW)

        # Participants
        ttk.Label(frm, text="Participants (comma-separated)").grid(row=1, column=0, sticky=tk.W)
        ttk.Entry(frm, textvariable=self.var_participants, width=40).grid(row=1, column=1, sticky=tk.EW)

        # Custom message
        ttk.Label(frm, text="Email Message (optional)").grid(row=2, column=0, sticky=tk.W)
        ttk.Entry(frm, textvariable=self.var_message, width=40).grid(row=2, column=1, sticky=tk.EW)

        # Action items
        ttk.Label(frm, text="Action Items (one per line, optional)").grid(row=3, column=0, sticky=tk.W)
        self.txt_actions = tk.Text(frm, height=5, width=40)
        self.txt_actions.grid(row=3, column=1, sticky=tk.EW)

        # Buttons
        btns = ttk.Frame(frm)
        btns.grid(row=4, column=0, columnspan=2, pady=12)
        self.btn_start = ttk.Button(btns, text="Start", command=self.on_start)
        self.btn_stop = ttk.Button(btns, text="Stop", command=self.on_stop, state=tk.DISABLED)
        self.btn_start.grid(row=0, column=0, padx=6)
        self.btn_stop.grid(row=0, column=1, padx=6)
        # Load file button for MP4/WAV processing
        self.btn_load = ttk.Button(btns, text="Open File", command=self.on_open_file)
        self.btn_load.grid(row=0, column=2, padx=6)

        # Status
        ttk.Label(frm, text="Status").grid(row=5, column=0, sticky=tk.W)
        ttk.Label(frm, textvariable=self.var_status).grid(row=5, column=1, sticky=tk.W)

        # Log/Progress area
        ttk.Label(frm, text="Progress Log").grid(row=6, column=0, sticky=tk.W)
        self.txt_log = tk.Text(frm, height=10)
        self.txt_log.grid(row=6, column=1, sticky=tk.NSEW)

        # Configure grid weights
        frm.columnconfigure(1, weight=1)
        frm.rowconfigure(6, weight=1)

    def log(self, msg: str):
        logger.info(msg)
        self.var_status.set(msg)
        self.txt_log.insert(tk.END, msg + "\n")
        self.txt_log.see(tk.END)

    def on_start(self):
        # Validate configuration
        try:
            Config.validate()
        except ValueError as e:
            messagebox.showerror("Configuration Error", f"{e}\nPlease update your .env file.")
            return

        participants = [p.strip() for p in self.var_participants.get().split(',') if p.strip()]
        if not participants:
            if not messagebox.askyesno("No Participants", "No participants specified. Continue without emailing notes?"):
                return

        self.stop_event.clear()
        self.btn_start.config(state=tk.DISABLED)
        self.btn_stop.config(state=tk.NORMAL)
        self.log("Starting audio capture…")

        # Launch worker thread
        self.worker_thread = threading.Thread(target=self._run_workflow, args=(participants,), daemon=True)
        self.worker_thread.start()

    def on_open_file(self):
        """Open an MP4 or WAV file and process it through the same pipeline.

        This runs the conversion (if needed) and transcription in a background thread
        so the UI remains responsive.
        """
        file_path = filedialog.askopenfilename(
            title="Select audio or video file",
            filetypes=[("Audio/Video", "*.wav *.mp4"), ("MP4 files", "*.mp4"), ("WAV files", "*.wav")]
        )
        if not file_path:
            return

        # Collect participants similar to on_start
        participants = [p.strip() for p in self.var_participants.get().split(',') if p.strip()]
        if not participants:
            if not messagebox.askyesno("No Participants", "No participants specified. Continue without emailing notes?"):
                return

        # Prevent concurrent runs
        if self.is_processing:
            messagebox.showinfo("Busy", "Processing already in progress. Please wait until it finishes.")
            return

        # Mark busy and process in background
        self._set_busy(True, capturing=False)
        t = threading.Thread(target=self._process_audio_file, args=(file_path, participants), daemon=True)
        t.start()

    def _process_audio_file(self, input_path: str, participants):
        """Process a single input file (MP4 or WAV): convert if needed, transcribe, format, and optionally email."""
        cleanup_wav = False
        wav_path = None
        try:
            self.log(f"Processing file: {input_path}")

            p = Path(input_path)
            # Convert mp4 to wav if needed
            if p.suffix.lower() == '.mp4':
                self.log("MP4 detected — converting to WAV (ffmpeg)…")
                wav_path = self._convert_to_wav(input_path)
                if not wav_path:
                    self.log("Conversion failed — aborting.")
                    return
                # Ensure temporary WAV cleaned up later
                cleanup_wav = True
            else:
                wav_path = input_path
                cleanup_wav = False

            # Transcribe
            self.log("Transcribing audio…")
            transcriber = get_transcriber()
            transcription = transcriber.transcribe_file(wav_path)
            if not transcription:
                self.log("Transcription failed or empty.")
                return
            self.log("Transcription completed.")

            # Format notes
            formatter = MeetingNoteFormatter(meeting_title=self.var_title.get(), participants=participants)
            formatter.add_key_points_from_transcription(transcription)
            action_items = [line.strip() for line in self.txt_actions.get("1.0", tk.END).splitlines() if line.strip()]
            if action_items:
                formatter.add_action_items(action_items)
            formatter.add_full_transcription(transcription)
            notes_file = formatter.save()
            if not notes_file:
                self.log("Failed to save notes document.")
                return
            self.log(f"Notes saved: {notes_file}")

            # Email
            if participants:
                self.log("Sending notes via email…")
                sender = EmailSender()
                ok = sender.send_meeting_notes(
                    recipient_emails=participants,
                    meeting_title=self.var_title.get(),
                    notes_file_path=notes_file,
                    message_body=self.var_message.get() or None,
                )
                if ok:
                    self.log("Email sent successfully.")
                else:
                    self.log("Failed to send email.")

            self.log("File processing completed.")
        except Exception as e:
            self.log(f"Error processing file: {e}")
        finally:
            if cleanup_wav and wav_path:
                try:
                    os.remove(wav_path)
                except Exception:
                    pass
            # Clear busy state
            try:
                self._set_busy(False)
            except Exception:
                pass

    def _convert_to_wav(self, input_path: str) -> str:
        """Convert input file (mp4 or other) to 16kHz mono WAV using ffmpeg.

        Returns path to the converted WAV file, or empty string on failure.
        """
        ffmpeg_path = os.getenv('FFMPEG_PATH') or shutil.which('ffmpeg')
        if not ffmpeg_path:
            try:
                messagebox.showerror("FFmpeg not found", "FFmpeg was not found. Install ffmpeg or set FFMPEG_PATH environment variable.")
            except Exception:
                pass
            return ""

        try:
            tmpf = tempfile.NamedTemporaryFile(suffix='.wav', delete=False)
            tmpf.close()
            out_path = tmpf.name

            cmd = [ffmpeg_path, '-y', '-i', str(input_path), '-ac', '1', '-ar', '16000', str(out_path)]
            proc = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=False)
            if proc.returncode != 0:
                self.log(f"ffmpeg failed: {proc.stderr.decode('utf-8', errors='ignore')}")
                try:
                    os.remove(out_path)
                except Exception:
                    pass
                return ""
            return out_path
        except Exception as e:
            self.log(f"Conversion error: {e}")
            return ""

    def on_stop(self):
        self.log("Stopping… finishing capture and processing")
        self.stop_event.set()
        self.btn_stop.config(state=tk.DISABLED)

    def _set_busy(self, busy: bool, capturing: bool = False):
        """Update UI controls to reflect a busy state.

        - busy=True, capturing=True: a live capture is running (Start disabled, Stop enabled, Open disabled)
        - busy=True, capturing=False: file processing is running (Start disabled, Stop disabled, Open disabled)
        - busy=False: return to idle (Start enabled, Stop disabled, Open enabled)
        """
        self.is_processing = busy

        def _update():
            if busy:
                # disable start and open
                try:
                    self.btn_start.config(state=tk.DISABLED)
                    self.btn_load.config(state=tk.DISABLED)
                except Exception:
                    pass
                # capturing state keeps Stop enabled so user can stop capture
                if capturing:
                    try:
                        self.btn_stop.config(state=tk.NORMAL)
                    except Exception:
                        pass
                else:
                    try:
                        self.btn_stop.config(state=tk.DISABLED)
                    except Exception:
                        pass
            else:
                try:
                    self.btn_start.config(state=tk.NORMAL)
                    self.btn_load.config(state=tk.NORMAL)
                    self.btn_stop.config(state=tk.DISABLED)
                except Exception:
                    pass

        # Ensure UI updates run on main thread
        try:
            self.root.after(0, _update)
        except Exception:
            _update()

    def _run_workflow(self, participants):
        # Step 1: Capture audio until stop
        audio_capture = AudioCapture()
        if not audio_capture.start_capture():
            self.log("Failed to start audio capture")
            self._reset_buttons()
            return

        # Capture loop
        while not self.stop_event.is_set():
            audio_capture.capture_chunk()
            time.sleep(0.1)

        # Stop and save
        audio_capture.stop_capture()
        audio_file = audio_capture.save_audio()
        audio_capture.cleanup()
        if not audio_file:
            self.log("No audio captured; aborting.")
            self._reset_buttons()
            return
        self.log(f"Audio saved: {audio_file}")

        # Step 2: Transcribe
        try:
            self.log("Transcribing audio…")
            transcriber = get_transcriber()
            transcription = transcriber.transcribe_file(audio_file)
        except Exception as e:
            self.log(f"Transcription error: {e}")
            self._reset_buttons()
            return

        if not transcription:
            self.log("Transcription failed or empty.")
            self._reset_buttons()
            return
        self.log("Transcription completed.")

        # Step 3: Format notes
        formatter = MeetingNoteFormatter(meeting_title=self.var_title.get(), participants=participants)
        formatter.add_key_points_from_transcription(transcription)
        # Optional action items
        action_items = [line.strip() for line in self.txt_actions.get("1.0", tk.END).splitlines() if line.strip()]
        if action_items:
            formatter.add_action_items(action_items)
        formatter.add_full_transcription(transcription)
        notes_file = formatter.save()
        if not notes_file:
            self.log("Failed to save notes document.")
            self._reset_buttons()
            return
        self.log(f"Notes saved: {notes_file}")

        # Step 4: Email notes (if participants provided)
        if participants:
            self.log("Sending notes via email…")
            sender = EmailSender()
            ok = sender.send_meeting_notes(
                recipient_emails=participants,
                meeting_title=self.var_title.get(),
                notes_file_path=notes_file,
                message_body=self.var_message.get() or None,
            )
            if ok:
                self.log("Email sent successfully.")
            else:
                self.log("Failed to send email.")

        self.log("Workflow completed.")
        # Clear busy state if we were capturing
        self._set_busy(False)
        self._reset_buttons()

    def _reset_buttons(self):
        # Return controls to initial state
        def _reset():
            self.btn_start.config(state=tk.NORMAL)
            self.btn_stop.config(state=tk.DISABLED)
        self.root.after(0, _reset)


def main():
    root = tk.Tk()
    app = TeamsNotesGUI(root)
    root.mainloop()


if __name__ == "__main__":
    main()
