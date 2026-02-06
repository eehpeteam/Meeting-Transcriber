"""Transcription module with provider adapters (Azure, local Whisper, mock)"""

import logging
from pathlib import Path
from src.config import Config

logger = logging.getLogger(__name__)


class BaseTranscriber:
    """Interface for transcribers"""

    def transcribe_file(self, audio_file_path):
        raise NotImplementedError()


class AzureTranscriber(BaseTranscriber):
    """Azure Cognitive Services transcriber"""

    def __init__(self):
        try:
            import azure.cognitiveservices.speech as speechsdk
        except Exception as e:
            logger.error("Azure Speech SDK is not installed: %s", e)
            raise

        self.speechsdk = speechsdk
        self.speech_config = speechsdk.SpeechConfig(
            subscription=Config.AZURE_SPEECH_KEY,
            region=Config.AZURE_SPEECH_REGION
        )
        self.speech_config.speech_recognition_language = "en-US"

    def transcribe_file(self, audio_file_path):
        """
        Transcribe a WAV file using Azure Speech SDK, chunking if needed.
        Splits long files into 30s chunks and concatenates results.
        """
        import wave
        import tempfile
        import subprocess
        import os
        import shutil
        from pathlib import Path

        if not Path(audio_file_path).exists():
            logger.error("Audio file not found: %s", audio_file_path)
            return None

        # Helper to get ffmpeg path
        def get_ffmpeg():
            return os.getenv('FFMPEG_PATH') or shutil.which('ffmpeg')

        # Helper to get duration of wav file
        def get_wav_duration(wav_path):
            with wave.open(str(wav_path), 'rb') as wf:
                frames = wf.getnframes()
                rate = wf.getframerate()
                return frames / float(rate)

        # Chunk size in seconds
        chunk_size = 30
        overlap = 2  # seconds

        duration = get_wav_duration(audio_file_path)
        logger.info(f"WAV duration: {duration:.2f}s")

        if duration <= chunk_size + 1:
            # Short file, transcribe directly
            try:
                audio_config = self.speechsdk.audio.AudioConfig(filename=audio_file_path)
                recognizer = self.speechsdk.SpeechRecognizer(
                    speech_config=self.speech_config,
                    audio_config=audio_config
                )
                logger.info("Transcribing short audio file with Azure: %s", audio_file_path)
                result = recognizer.recognize_once()
                if result.reason == self.speechsdk.ResultReason.RecognizedSpeech:
                    logger.info("Transcription completed successfully")
                    return result.text
                elif result.reason == self.speechsdk.ResultReason.NoMatch:
                    logger.warning("No speech could be recognized from the audio")
                    return ""
                elif result.reason == self.speechsdk.ResultReason.Canceled:
                    cancellation = result.cancellation_details
                    logger.error("Transcription canceled: %s", cancellation.reason)
                    logger.error("Error details: %s", cancellation.error_details)
                    return None
            except Exception as e:
                logger.error("Transcription error: %s", e)
                return None

        # For long files, chunk and transcribe each segment
        logger.info("Resolving ffmpeg path...")
        ffmpeg = get_ffmpeg()
        logger.info(f"Resolved ffmpeg path: {ffmpeg}")
        if not ffmpeg:
            logger.error("ffmpeg not found. Set FFMPEG_PATH or add to PATH.")
            return None

        logger.info("Calculating chunk segments...")
        segments = []
        start = 0.0
        max_iters = int(duration * 2)  # safety: never more than 2x duration iterations
        iters = 0
        while start < duration and iters < max_iters:
            end = min(start + chunk_size, duration)
            segments.append((start, end))
            new_start = end - overlap  # overlap for context
            if new_start <= start:
                logger.warning(f"Chunking loop detected non-increasing start (start={start}, new_start={new_start}). Breaking loop.")
                break
            start = new_start
            iters += 1
        if iters >= max_iters:
            logger.error(f"Chunking loop exceeded max iterations ({max_iters}). Breaking loop.")
        logger.info(f"Calculated {len(segments)} segments.")
        if len(segments) > 0:
            logger.info(f"First segment: {segments[0]}")
            logger.info(f"Last segment: {segments[-1]}")
        logger.info(f"Chunking into {len(segments)} segments of {chunk_size}s with {overlap}s overlap")
        logger.info("Entering chunking loop...")
        texts = []
        nonempty = 0
        for idx, (seg_start, seg_end) in enumerate(segments):
            logger.info(f"[Chunk {idx+1}/{len(segments)}] Extracting segment: {seg_start:.2f}s to {seg_end:.2f}s")
            with tempfile.NamedTemporaryFile(suffix='.wav', delete=False) as tmpwav:
                tmpwav_path = tmpwav.name
            # Use ffmpeg to extract segment
            cmd = [ffmpeg, '-y', '-i', str(audio_file_path), '-ss', str(seg_start), '-to', str(seg_end), '-acodec', 'copy', tmpwav_path]
            logger.info(f"[Chunk {idx+1}] Running ffmpeg: {' '.join(str(c) for c in cmd)}")
            try:
                proc = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=30)
            except subprocess.TimeoutExpired:
                logger.error(f"ffmpeg timed out for segment {idx} ({seg_start}-{seg_end}s)")
                os.remove(tmpwav_path)
                continue
            logger.info(f"[Chunk {idx+1}] ffmpeg exited with code {proc.returncode}")
            if proc.returncode != 0:
                logger.error(f"ffmpeg failed for segment {idx}: {proc.stderr.decode('utf-8', errors='ignore')}")
                os.remove(tmpwav_path)
                continue
            # Transcribe segment
            try:
                logger.info(f"[Chunk {idx+1}] Starting Azure transcription for segment file: {tmpwav_path}")
                audio_config = self.speechsdk.audio.AudioConfig(filename=tmpwav_path)
                recognizer = self.speechsdk.SpeechRecognizer(
                    speech_config=self.speech_config,
                    audio_config=audio_config
                )
                result = recognizer.recognize_once()
                logger.info(f"[Chunk {idx+1}] Azure transcription result: {result.reason}")
                if result.reason == self.speechsdk.ResultReason.RecognizedSpeech:
                    text = result.text.strip()
                    logger.info(f"[Chunk {idx+1}] Transcribed text: '{text}'")
                    if text:
                        nonempty += 1
                    texts.append(text)
                elif result.reason == self.speechsdk.ResultReason.NoMatch:
                    texts.append("")
                elif result.reason == self.speechsdk.ResultReason.Canceled:
                    cancellation = result.cancellation_details
                    logger.error(f"Transcription canceled for segment {idx}: {cancellation.reason}")
                    logger.error(f"Error details: {cancellation.error_details}")
                    texts.append("")
            except Exception as e:
                logger.error(f"Transcription error for segment {idx}: {e}")
                texts.append("")
            finally:
                try:
                    os.remove(tmpwav_path)
                except Exception:
                    pass
        logger.info(f"Chunked transcription completed ({nonempty}/{len(segments)} non-empty segments)")
        return ' '.join([t for t in texts if t])


class WhisperLocalTranscriber(BaseTranscriber):
    """Local Whisper-based transcriber (optional dependency)"""

    def __init__(self):
        try:
            import whisper
        except Exception as e:
            logger.error("Whisper package not available: %s", e)
            raise

        self.whisper = whisper
        # Load default model; for production consider model selection
        self.model = whisper.load_model("small")

    def transcribe_file(self, audio_file_path):
        if not Path(audio_file_path).exists():
            logger.error("Audio file not found: %s", audio_file_path)
            return None

        try:
            logger.info("Transcribing audio file with local Whisper: %s", audio_file_path)
            result = self.model.transcribe(str(audio_file_path))
            return result.get('text', '')
        except Exception as e:
            logger.error("Whisper transcription error: %s", e)
            return None


class MockTranscriber(BaseTranscriber):
    """Simple mock transcriber for testing without API keys"""

    def transcribe_file(self, audio_file_path):
        logger.info("Mock transcriber used. Returning placeholder transcription.")
        return "[Mock transcription] This is placeholder text for testing."


def get_transcriber():
    provider = (Config.TRANSCRIBER_PROVIDER or 'azure').lower()
    logger.info("Selecting transcriber provider: %s", provider)

    if provider == 'azure':
        return AzureTranscriber()
    elif provider in ('whisper_local', 'whisper'):
        return WhisperLocalTranscriber()
    elif provider in ('openai',):
        # Placeholder for OpenAI or other cloud providers implementation
        # For now attempt to use whisper_local if OPENAI_API_KEY is not implemented
        logger.warning("OpenAI provider selected but not implemented; falling back to mock transcriber")
        return MockTranscriber()
    elif provider == 'mock':
        return MockTranscriber()
    else:
        logger.warning("Unknown TRANSCRIBER_PROVIDER '%s', using mock transcriber", provider)
        return MockTranscriber()
