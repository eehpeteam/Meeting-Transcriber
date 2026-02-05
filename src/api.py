"""Simple HTTP API wrapper around the meeting pipeline for local demos.

Endpoints:
- POST /processRecording : Accepts a JSON body with recordingUrl or a file upload, meetingTitle, participants, notify.
- GET  /status/{job_id}  : (placeholder) returns simple status info.

Also serves generated notes from Config.OUTPUT_DIRECTORY under /notes/ for easy demo access.
"""

import os
import tempfile
from typing import List, Optional

import logging
import requests
import subprocess
import shutil
from pathlib import Path
from fastapi import FastAPI, File, UploadFile, HTTPException, Request
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles

from src.config import Config
from src.transcription import get_transcriber
from src.note_formatter import MeetingNoteFormatter
from src.email_sender import EmailSender


app = FastAPI(title="Teams Meeting Notes - Local Demo API")
logging.basicConfig(level=logging.INFO)

# Ensure the notes output directory exists and mount it for direct access
os.makedirs(Config.OUTPUT_DIRECTORY, exist_ok=True)
app.mount("/notes", StaticFiles(directory=Config.OUTPUT_DIRECTORY), name="notes")


class ProcessRequest(dict):
    pass


@app.post("/processRecording")
async def process_recording(request: Request, recording_url: Optional[str] = None, meeting_title: Optional[str] = "Team Meeting", participants: Optional[str] = None, notify: Optional[bool] = True, file: UploadFile = File(None)):
    """Process a recording by URL or uploaded file.

    Parameters:
    - recording_url: public URL to download the recording (SAS/Share link or direct URL)
    - file: optional multipart file upload
    - meeting_title: title for the notes
    - participants: comma-separated emails
    - notify: whether to email participants
    """
    # Normalize participants list
    participants_list: List[str] = []
    if participants:
        participants_list = [p.strip() for p in participants.split(',') if p.strip()]

    # Determine source: uploaded file or remote URL
    if not recording_url and not file:
        raise HTTPException(status_code=400, detail="Either recording_url or file upload must be provided")

    # Save incoming audio to a temporary file
    try:
        tmp_fd, tmp_path = tempfile.mkstemp(suffix=".audio")
        os.close(tmp_fd)

        if file:
            with open(tmp_path, "wb") as f:
                content = await file.read()
                f.write(content)
        else:
            # Download from recording_url
            resp = requests.get(recording_url, stream=True, timeout=60)
            resp.raise_for_status()
            with open(tmp_path, "wb") as f:
                for chunk in resp.iter_content(chunk_size=8192):
                    if chunk:
                        f.write(chunk)
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to obtain recording: {e}")
    # Convert to a WAV suitable for transcription (ensure 16kHz mono PCM)
    wav_path = None
    try:
        wav_fd, wav_path = tempfile.mkstemp(suffix='.wav')
        os.close(wav_fd)
        # Allow explicit FFMPEG_PATH env var if PATH isn't updated in the running process
        ffmpeg_exe = os.getenv('FFMPEG_PATH') or shutil.which('ffmpeg')
        if ffmpeg_exe and not Path(ffmpeg_exe).exists():
            # If FFMPEG_PATH provided but file doesn't exist, treat as not found
            ffmpeg_exe = None

        if not ffmpeg_exe:
            # Make error explicit for API callers
            try:
                os.remove(wav_path)
            except Exception:
                pass
            wav_path = tmp_path
            raise HTTPException(status_code=500, detail='ffmpeg not found; install ffmpeg or set FFMPEG_PATH to the ffmpeg executable')

        cmd = [ffmpeg_exe, '-y', '-i', str(tmp_path), '-ar', '16000', '-ac', '1', '-c:a', 'pcm_s16le', str(wav_path)]
        try:
            subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except Exception as e:
            # If ffmpeg fails, fall back to using the original file
            try:
                os.remove(wav_path)
            except Exception:
                pass
            wav_path = tmp_path

    except Exception:
        # If tempfile creation failed, fall back to original file
        wav_path = tmp_path

    # Transcribe
    try:
        transcriber = get_transcriber()
        transcription = transcriber.transcribe_file(wav_path)
    except Exception as e:
        # Cleanup
        try:
            os.remove(tmp_path)
        except Exception:
            pass
        raise HTTPException(status_code=500, detail=f"Transcription failed: {e}")

    if not transcription:
        raise HTTPException(status_code=500, detail="Transcription returned empty result")

    # Format notes
    try:
        formatter = MeetingNoteFormatter(meeting_title=meeting_title or "Team Meeting", participants=participants_list)
        formatter.add_key_points_from_transcription(transcription)
        formatter.add_full_transcription(transcription)
        notes_file = formatter.save()
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to format notes: {e}")

    # Optionally email notes
    emailed = False
    if notify and participants_list:
        try:
            sender = EmailSender()
            emailed = sender.send_meeting_notes(
                recipient_emails=participants_list,
                meeting_title=meeting_title or "Team Meeting",
                notes_file_path=notes_file,
                message_body=None,
            )
        except Exception as e:
            # Non-fatal for demo: include info in response
            emailed = False

    # Build notes URL for direct download via this API
    notes_filename = os.path.basename(notes_file) if notes_file else None
    notes_url = None
    if notes_filename:
        base = str(request.base_url).rstrip('/')
        notes_url = f"{base}/notes/{notes_filename}"

    # Cleanup downloaded temp file
    try:
        try:
            os.remove(tmp_path)
        except Exception:
            pass
        # Remove converted wav if it was created and is different from the original
        try:
            if wav_path and wav_path != tmp_path:
                os.remove(wav_path)
        except Exception:
            pass
    except Exception:
        pass

    resp = {
        "status": "completed",
        "notes_file": notes_file,
        "notes_url": notes_url,
        "emailed": bool(emailed),
    }
    # Optional debug preview: include transcription snippet when DEBUG_API=1
    if os.getenv('DEBUG_API') == '1' and transcription:
        resp['transcription_preview'] = transcription[:4000]
    return JSONResponse(resp)


@app.get("/status/{job_id}")
def status(job_id: str):
    # Placeholder for async job support; always return completed for demo
    return {"jobId": job_id, "status": "completed"}
