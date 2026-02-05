

import argparse
import os
import sys
from pathlib import Path

# Ensure project root is on sys.path so `from src.config import Config` works
project_root = Path(__file__).resolve().parent.parent
if str(project_root) not in sys.path:
    sys.path.insert(0, str(project_root))

try:
    from src.config import Config
except Exception:
    # If import fails, attempt to load a .env in the project root (helpful when running
    # this script directly). This keeps behaviour consistent with the main app.
    try:
        from dotenv import load_dotenv
        load_dotenv(dotenv_path=str(project_root.joinpath('.env')))
    except Exception:
        pass
    try:
        from src.config import Config
    except Exception:
        Config = None


def get_env(name, default=None):
    # Prefer Config if available, otherwise environment
    if Config and hasattr(Config, name):
        val = getattr(Config, name)
        if val:
            return val
    return os.getenv(name, default)


def main():
    parser = argparse.ArgumentParser(description="Test Azure Speech transcription on a local WAV file")
    parser.add_argument("--file", "-f", required=True, help="Path to WAV file to transcribe")
    args = parser.parse_args()

    key = get_env('AZURE_SPEECH_KEY')
    region = get_env('AZURE_SPEECH_REGION')

    if not key or not region:
        print("AZURE_SPEECH_KEY and AZURE_SPEECH_REGION must be set in the environment or .env file.")
        sys.exit(2)

    try:
        import azure.cognitiveservices.speech as speechsdk
    except Exception as e:
        print("Azure Speech SDK not available. Install with: python -m pip install azure-cognitiveservices-speech")
        print("Error:", e)
        sys.exit(1)

    speech_config = speechsdk.SpeechConfig(subscription=key, region=region)
    speech_config.speech_recognition_language = "en-US"

    audio_path = args.file
    if not os.path.exists(audio_path):
        print(f"Audio file not found: {audio_path}")
        sys.exit(2)

    audio_config = speechsdk.audio.AudioConfig(filename=audio_path)
    recognizer = speechsdk.SpeechRecognizer(speech_config=speech_config, audio_config=audio_config)

    print(f"Transcribing {audio_path} using Azure Speech (region={region})...")
    result = recognizer.recognize_once()

    if result is None:
        print("No result returned from recognizer")
        sys.exit(1)

    reason = result.reason
    print("Result Reason:", reason)

    if reason == speechsdk.ResultReason.RecognizedSpeech:
        print("Recognized text:\n", result.text)
        sys.exit(0)
    elif reason == speechsdk.ResultReason.NoMatch:
        print("No speech could be recognized.")
        sys.exit(3)
    elif reason == speechsdk.ResultReason.Canceled:
        cancellation = result.cancellation_details
        print("Transcription canceled:", cancellation.reason)
        print("Error details:", cancellation.error_details)
        sys.exit(4)
    else:
        print("Unhandled result reason:", reason)
        sys.exit(5)


if __name__ == '__main__':
    main()
