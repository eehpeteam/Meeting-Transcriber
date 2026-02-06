import spacy
from typing import List, Dict

# Load spaCy English model (make sure to run: python -m spacy download en_core_web_sm)
nlp = spacy.load('en_core_web_sm')

# Example mapping: name/nickname/role to email
ASSIGNEE_MAP = {
    'alice': 'alice@contoso.com',
    'bob': 'bob@contoso.com',
    'charlie': 'charlie@contoso.com',
    'project manager': 'bob@contoso.com',  # Example role mapping
}

def extract_action_items(transcript: str, participants: List[str], assignee_map: Dict[str, str] = ASSIGNEE_MAP) -> List[Dict]:
    import logging
    logger = logging.getLogger("teams_notes.action_item_extractor")
    """
    Extract action items from transcript and assign to participants using mapping.
    Returns a list of dicts: { 'item': str, 'assignee': str }
    """
    doc = nlp(transcript)
    action_items = []
    keywords = [
        'should', 'need to', 'must', 'please', 'action', 'will', 'assign', 'responsible', 'due', 'follow up', 'task', 'update', 'complete', 'to do', 'deadline', 'by', 'next', 'remind', 'prepare', 'send', 'review', 'finish', 'submit', 'schedule', 'plan', 'organize', 'report', 'fix', 'resolve', 'implement', 'test', 'deploy', 'release', 'track', 'discuss', 'email', 'call', 'meet', 'coordinate', 'document', 'write', 'create', 'finalize', 'approve', 'check', 'confirm', 'ensure', 'make sure', 'move', 'start', 'begin', 'end', 'close', 'open', 'lead', 'support', 'help', 'cover', 'take', 'handover', 'handoff', 'handover', 'handoff', 'remind', 'reminder', 'remind', 'reminder'
    ]
    for sent in doc.sents:
        sent_lower = sent.text.lower()
        # Keyword match
        keyword_match = any(kw in sent_lower for kw in keywords)
        # Assignment pattern: "X will ...", "X to ...", "X is responsible for ..."
        assignment_match = False
        for p in participants:
            name = p.split('@')[0].lower()
            if f"{name} will" in sent_lower or f"{name} to" in sent_lower or f"{name} is responsible" in sent_lower:
                assignment_match = True
                break
        for key in assignee_map.keys():
            if f"{key} will" in sent_lower or f"{key} to" in sent_lower or f"{key} is responsible" in sent_lower:
                assignment_match = True
                break
        if keyword_match or assignment_match:
            assignee = None
            # Try to match participant email
            for p in participants:
                if p.split('@')[0].lower() in sent_lower or p in sent_lower:
                    assignee = p
                    break
            # Try to match mapping (name, nickname, role)
            if not assignee:
                for key, email in assignee_map.items():
                    if key in sent_lower:
                        assignee = email
                        break
            DEFAULT_ASSIGNEE = "Sreehari Venugopalan"
            if not assignee:
                assignee = DEFAULT_ASSIGNEE
                logger.info(f"No assignee matched for action item: '{sent.text.strip()}'. Defaulting to: {assignee}")
            else:
                logger.info(f"Assignee for action item: '{sent.text.strip()}': {assignee}")
            action_items.append({'item': sent.text.strip(), 'assignee': assignee})
    return action_items
