import requests

# Disable SSL verification globally for testing
from requests.packages.urllib3.exceptions import InsecureRequestWarning
requests.packages.urllib3.disable_warnings(InsecureRequestWarning)
original_request = requests.Session.request
def unsafe_request(self, method, url, **kwargs):
    kwargs['verify'] = False
    return original_request(self, method, url, **kwargs)
requests.Session.request = unsafe_request
from redminelib import Redmine
import logging

logger = logging.getLogger("teams_notes.redmine_integration")
from typing import List, Dict

# Example Redmine configuration
REDMINE_URL = 'https://redmine.benefitalign.com/redmine'
REDMINE_API_KEY = '0632140a4194be8681f7344c9d6bdae1ddae31fc'
PROJECT_IDENTIFIER = '4'

redmine = Redmine(REDMINE_URL, key=REDMINE_API_KEY, verify=False)

def create_redmine_issues(action_items: List[Dict]):
    """
    Create Redmine issues for each action item.
    """
    for item in action_items:
        try:
            issue = redmine.issue.create(
                project_id=PROJECT_IDENTIFIER,
                subject=item['item'],
                assigned_to_id='sreehari.venugopalan@benefitalign.com',  # Optionally map assignee email to Redmine user ID
                description=f"Assigned to: {item['assignee']}",
                custom_fields=[
                    {'id': 24, 'value': 'FBMC'},  # Replace 10 with actual custom field ID for EE Tenant
                    {'id': 106, 'value': 'Planned'}  # Replace 12 with actual custom field ID for Task Type
                ],
                priority_id=1  # Low priority (Redmine default: 1=Low, 2=Normal, 3=High, 4=Urgent, 5=Immediate)
            )
            issue_url = f"{REDMINE_URL}/issues/{issue.id}"
            logger.info(f"Created issue: {issue.id} | URL: {issue_url} | Action item: {item['item']}")
        except Exception as e:
            logger.error(f"Failed to create Redmine issue for item '{item['item']}': {e}")
