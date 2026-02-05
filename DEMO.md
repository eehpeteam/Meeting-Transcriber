# Demo Quickstart

This file contains the exact commands to run a local demo including installing ffmpeg, starting the API, and uploading a recording from PowerShell.

Prerequisites
- Python v3.8+
- A virtual environment with project dependencies installed (see `requirements.txt`)
- `ffmpeg` installed and on PATH, or set `FFMPEG_PATH` to the ffmpeg executable

1) Install dependencies
```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
```

2) Install ffmpeg (Windows, using winget)
```powershell
winget install --id=Gyan.FFmpeg -e --source winget
# Restart PowerShell or refresh PATH in current session:
$env:Path = [System.Environment]::GetEnvironmentVariable('Path','Machine') + ';' + [System.Environment]::GetEnvironmentVariable('Path','User')
ffmpeg -version
```

If you don't want to update PATH, set `FFMPEG_PATH` to the executable path (example):
```powershell
$env:FFMPEG_PATH = 'C:\tools\ffmpeg\bin\ffmpeg.exe'
```

3) Start the local API (optional: enable debug preview)
```powershell
$env:DEBUG_API = '1'
uvicorn src.api:app --reload --host 127.0.0.1 --port 8000
```

4) Upload a recording (PowerShell)
- using system curl.exe:
```powershell
& curl.exe -X POST "http://127.0.0.1:8000/processRecording" `
  -F "file=@C:\Users\sreehari.v\Downloads\Meeting_test.wav" `
  -F "meeting_title=Demo Meeting" `
  -F "participants=alice@contoso.com,bob@contoso.com" `
  -F "notify=false"
```

- or using PowerShell's Invoke-RestMethod multipart form support:
```powershell
$form = @{
  file = Get-Item 'C:\Users\sreehari.v\Downloads\Meeting_test.wav'
  meeting_title = 'Demo Meeting'
  participants = 'alice@contoso.com,bob@contoso.com'
  notify = 'false'
}
Invoke-RestMethod -Uri 'http://127.0.0.1:8000/processRecording' -Method Post -Form $form
```

5) Expected output
- The API returns JSON with `notes_url` pointing to the generated .docx file.
- If you started with `DEBUG_API=1`, you'll also see `transcription_preview` in the response (first ~4k chars).
- Server console logs will show chunking messages:
  - "Long audio detected (...s). Running chunked transcription..."
  - "Chunking produced X/Y non-empty segments"
  - "Chunked transcription completed (N non-empty segments)"

6) Troubleshooting
- If the API returns an error about `ffmpeg not found`, ensure ffmpeg is installed and PATH is refreshed, or set `FFMPEG_PATH`.
- If transcription is empty, check server logs for ffmpeg errors and chunk counts. Consider using the test script `tools/run_debug_transcribe.py` to run transcribe locally.

7) Clean up
- The demo server writes notes to the `meeting_notes/` folder. Remove generated files as needed.
