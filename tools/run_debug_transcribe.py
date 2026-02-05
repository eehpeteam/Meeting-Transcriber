import logging
import sys
from pathlib import Path

# Ensure project root on path
proj = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(proj))

from src.transcription import get_transcriber

logging.basicConfig(level=logging.INFO, format='%(asctime)s %(levelname)s %(name)s %(message)s')
logger = logging.getLogger('debug_transcribe')

if len(sys.argv) < 2:
    print('Usage: python tools/run_debug_transcribe.py <path-to-wav>')
    sys.exit(2)

wav = sys.argv[1]
if not Path(wav).exists():
    print('File not found:', wav)
    sys.exit(2)

logger.info('Instantiating transcriber...')
transcriber = get_transcriber()
logger.info('Transcribing file: %s', wav)
text = transcriber.transcribe_file(wav)
if text is None:
    logger.info('Transcription returned None')
    sys.exit(1)

logger.info('Transcription length: %d characters', len(text))
print('\n--- TRANSCRIPTION START ---\n')
print(text[:2000])
print('\n--- TRANSCRIPTION END ---\n')
