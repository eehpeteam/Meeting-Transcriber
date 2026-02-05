"""Azure Batch Transcription helper.

This module provides a small helper class to upload audio to Azure Blob Storage
and submit a Batch Transcription job using the Speech-to-Text REST API.

Environment variables used:
- AZURE_SPEECH_KEY (from Config)
- AZURE_SPEECH_REGION (from Config)
- AZURE_STORAGE_CONNECTION_STRING OR (AZURE_STORAGE_ACCOUNT and AZURE_STORAGE_KEY)
- AZURE_BLOB_CONTAINER (name of container to upload audio files to)

Notes:
- This helper is a convenience for demos. For production use consider robust
  error handling, retries, and permission scoping (use SAS tokens or Managed Identity).
"""

import os
import time
import json
from datetime import datetime, timedelta
from pathlib import Path
from typing import Optional

import requests
from azure.storage.blob import BlobServiceClient, generate_blob_sas, BlobSasPermissions

from src.config import Config
from src.logger import setup_logger

logger = setup_logger('teams_notes.azure_batch')


class AzureBatchTranscriber:
    def __init__(self):
        self.speech_key = Config.AZURE_SPEECH_KEY
        self.region = Config.AZURE_SPEECH_REGION

        # Storage configuration
        self.container = os.getenv('AZURE_BLOB_CONTAINER')
        conn = os.getenv('AZURE_STORAGE_CONNECTION_STRING')
        account = os.getenv('AZURE_STORAGE_ACCOUNT')
        account_key = os.getenv('AZURE_STORAGE_KEY')

        if conn:
            self.blob_service = BlobServiceClient.from_connection_string(conn)
            # Try to extract account name/key from connection string if present
            # The generate_blob_sas call below requires the account key separately; prefer AZURE_STORAGE_KEY.
            if not account_key:
                # Attempt to parse connection string
                parts = dict(p.split('=', 1) for p in conn.split(';') if '=' in p)
                account = parts.get('AccountName')
                account_key = parts.get('AccountKey')
        else:
            if not (account and account_key):
                raise ValueError('Set AZURE_STORAGE_CONNECTION_STRING or AZURE_STORAGE_ACCOUNT and AZURE_STORAGE_KEY')
            self.blob_service = BlobServiceClient(account_url=f"https://{account}.blob.core.windows.net", credential=account_key)

        self.account_name = account
        self.account_key = account_key

        if not self.container:
            raise ValueError('AZURE_BLOB_CONTAINER environment variable must be set')

    def upload_file(self, local_path: str, blob_name: Optional[str] = None, expiry_hours: int = 24) -> str:
        """Upload local file to the configured container and return a read SAS URL.

        Returns:
            str: SAS URL pointing to the uploaded blob (valid for expiry_hours)
        """
        local_path = Path(local_path)
        if not local_path.exists():
            raise FileNotFoundError(local_path)

        blob_name = blob_name or local_path.name
        container_client = self.blob_service.get_container_client(self.container)
        logger.info('Uploading %s to container %s as %s', local_path, self.container, blob_name)
        with open(local_path, 'rb') as data:
            container_client.upload_blob(name=blob_name, data=data, overwrite=True)

        sas = generate_blob_sas(
            account_name=self.account_name,
            container_name=self.container,
            blob_name=blob_name,
            account_key=self.account_key,
            permission=BlobSasPermissions(read=True),
            expiry=datetime.utcnow() + timedelta(hours=expiry_hours),
        )

        url = f"https://{self.account_name}.blob.core.windows.net/{self.container}/{blob_name}?{sas}"
        logger.info('Uploaded and generated SAS URL')
        return url

    def submit_transcription(self, content_url: str, locale: str = 'en-US', display_name: Optional[str] = None) -> str:
        """Submit a transcription job. Returns the job URL to poll."""
        endpoint = f"https://{self.region}.api.cognitive.microsoft.com/speechtotext/v3.0/transcriptions"
        headers = {
            'Ocp-Apim-Subscription-Key': self.speech_key,
            'Content-Type': 'application/json'
        }

        body = {
            'displayName': display_name or f"Transcription_{datetime.utcnow().isoformat()}",
            'contentUrls': [content_url],
            'locale': locale,
            'properties': {
                'diarizationEnabled': False,
            }
        }

        logger.info('Submitting transcription job to Speech service')
        resp = requests.post(endpoint, headers=headers, json=body, timeout=30)
        if resp.status_code not in (200, 202):
            logger.error('Failed to submit transcription job: %s %s', resp.status_code, resp.text)
            raise RuntimeError(f'Failed to submit transcription job: {resp.status_code} {resp.text}')

        # The Location header contains the URL of the created transcription resource
        job_url = resp.headers.get('Location')
        if not job_url:
            raise RuntimeError('Transcription job created but no Location header returned')
        logger.info('Transcription job submitted: %s', job_url)
        return job_url

    def wait_for_completion(self, job_url: str, timeout: int = 3600, poll_interval: int = 15) -> dict:
        """Poll the transcription job until completion and return the final job JSON."""
        headers = {'Ocp-Apim-Subscription-Key': self.speech_key}
        deadline = time.time() + timeout
        while time.time() < deadline:
            resp = requests.get(job_url, headers=headers, timeout=30)
            if resp.status_code != 200:
                logger.error('Failed to poll job status: %s %s', resp.status_code, resp.text)
                raise RuntimeError(f'Failed to poll job status: {resp.status_code} {resp.text}')
            job = resp.json()
            status = job.get('status')
            logger.info('Transcription job status: %s', status)
            if status in ('Succeeded', 'Failed'):
                return job
            time.sleep(poll_interval)
        raise TimeoutError('Transcription job did not complete within timeout')

    def download_transcripts(self, job_json: dict, out_dir: str) -> list:
        """Download transcript files referenced by the job JSON into out_dir and return local paths."""
        links = job_json.get('links') or {}
        files_url = links.get('files')
        if not files_url:
            # Sometimes resultsUrls are present under properties
            props = job_json.get('properties') or {}
            files_url = props.get('outputContainerUrl')

        if not files_url:
            raise RuntimeError('No files link found in job JSON')

        logger.info('Fetching files list from %s', files_url)
        # files_url returns a JSON list of files when queried
        resp = requests.get(files_url)
        resp.raise_for_status()
        files = resp.json().get('values') if resp.headers.get('Content-Type','').startswith('application/json') else None
        local_paths = []
        if files:
            Path(out_dir).mkdir(parents=True, exist_ok=True)
            for f in files:
                name = f.get('name')
                url = f.get('links', {}).get('contentUrl') or f.get('contentUrl')
                if not url:
                    continue
                logger.info('Downloading %s', name)
                r = requests.get(url, stream=True)
                r.raise_for_status()
                local_path = Path(out_dir) / name
                with open(local_path, 'wb') as fh:
                    for chunk in r.iter_content(chunk_size=8192):
                        if chunk:
                            fh.write(chunk)
                local_paths.append(str(local_path))
        else:
            raise RuntimeError('Unable to list transcription files from files URL')

        return local_paths
