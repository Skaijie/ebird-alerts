from base64 import urlsafe_b64decode
import authentication
import logging
import re
from initialisations import *
from json_handler import *
from tqdm import tqdm
from pathlib import Path
from google.auth.transport.requests import Request
from google.auth.exceptions import RefreshError
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow
from googleapiclient.discovery import build, Resource
from typing import Optional

logger = logging.getLogger(__name__)

'''
Gmail API handlers
'''
SCOPES = ["https://www.googleapis.com/auth/gmail.modify"]
LAST_PROCESSED_FILE = "last_processed_email.txt"
TOKEN_FILE = "secrets/token.json"
CRED_FILE = "secrets/credentials.json"

# Text parsers

def get_last_recent_timestamp() -> int:
    '''
    Returns the unix timestamp of the previously processed email.
    '''
    try:
        return int(Path(LAST_PROCESSED_FILE).read_text().strip())
    except Exception:
        logger.warning("Could not find parse a timestamp, using current time", exc_info=True)
        return int(dt2.now().timestamp())

def set_unix_timestamp(timestamp: str):
    Path(LAST_PROCESSED_FILE).write_text(timestamp)
    logger.debug("Wrote timestamp " + timestamp + " to file")

def get_gmail_service() -> Resource:
    '''Authenticates and returns the Gmail service.'''
    logger.info("Calling Gmail API")
    creds = None
    try:
        creds = Credentials.from_authorized_user_file(TOKEN_FILE, SCOPES)
        if creds and creds.token_state == creds.token_state.INVALID and creds.refresh_token:
            logger.info("Refreshing credential token. A prompt may appear to login")
            creds.refresh(Request())
        flow = InstalledAppFlow.from_client_secrets_file(CRED_FILE, SCOPES)
        creds = flow.run_local_server(port=0)
        Path(TOKEN_FILE).write_text(creds.to_json())
        logger.info("Refreshed token successfully")
        logger.info("Obtained Gmail credentials")
        return build("gmail", "v1", credentials=creds, cache_discovery=False)
    except FileNotFoundError:
        logger.exception("Could not find token file")
        raise
    except (requests.ConnectionError, RefreshError):
        logger.exception("A connection error occurred")
        raise
    
def decode_part(body_data) -> str:
    data = body_data.get("data", "")
    if not data:
        raise ValueError("Body is empty")
    # Fix padding and decode
    return urlsafe_b64decode(data + "===").decode(errors="ignore")
def get_mail_body(payload) -> Optional[str]:
    """Decodes the email body from the payload dictionary."""
    mime_type = payload.get("mimeType", "")

    # 1. Simple text/plain
    if mime_type == "text/plain" or not mime_type.startswith("multipart/"):
        return decode_part(payload.get("body", {}))

    # 2. Multipart: Walk parts to find text/plain
    if mime_type.startswith("multipart/"):
        parts = payload.get("parts", [])
        stack = parts[:]
        while stack:
            part = stack.pop()
            part_mime = part.get("mimeType", "")
            if part_mime == "text/plain":
                return decode_part(part.get("body", {}))
            if part_mime.startswith("multipart/") and "parts" in part:
                stack.extend(part["parts"])

def get_gmail_bodies(service, max_results: int=500, cutoff: int = 7) -> tuple[list, int]:
    """
    Fetches bodies of all 'photography' emails newer than the local record.
    Returns a list of strings (email bodies).
    """
    cutoff += 1     # Shift the cutoff date by 1, as the gmail request is sent as "after:date"
    EMAIL_FILE = "email_bodies.pkl"
    last_recent_timestamp = get_last_recent_timestamp()
    unix_timestamp_latest = last_recent_timestamp
    email_bodies = []
    page_token = None
    regions_local = "Singapore"
    cutoff_dt_gmail = (dt2.now() - timedelta(days=cutoff)).strftime("%Y/%m/%d")
    
    logger.info(f"Getting all mails sent after {cutoff_dt_gmail}")
    while True:
        # List IDs of messages with the label
        list_resp = service.users().messages().list(
            userId="me",
            q=f"{regions_local} label:photography after:{cutoff_dt_gmail}",
            maxResults=max_results,
            pageToken=page_token,
            ).execute()
        messages_meta = list_resp.get("messages", [])
        
        if not messages_meta: 
            logger.info("No messages found.")
            break
        
        logger.info(f"Found {len(messages_meta)} messages, processing...\n")
        iter_mails = tqdm(messages_meta, unit=" mails", colour="green")
        
        for mail_meta in iter_mails:
            full_msg = (service.users().messages()
                            .get(userId="me", id=mail_meta['id'], format='full')
                            .execute())
            
            current_mail_timestamp = int(full_msg['internalDate'])
            
            if current_mail_timestamp <= last_recent_timestamp: # Email 
                iter_mails.close()
                logger.info("Reached previously parsed email. Timestamp: " + str(current_mail_timestamp))
                break
            elif current_mail_timestamp > unix_timestamp_latest:
                unix_timestamp_latest = current_mail_timestamp
            
            body_text = get_mail_body(full_msg.get("payload", {}))
            if body_text:
                email_bodies.append(body_text)
        
        page_token = list_resp.get("nextPageToken")
        if not page_token:
            break
    
    if email_bodies:
        save_pkl(EMAIL_FILE, email_bodies)
    return email_bodies, int(unix_timestamp_latest)

def parse_species_snippets(bodies: list[str]) -> list[list[str]]:
    logger.info("Parsing gmail bodies...")
    head = "eBird encourages safe"
    tail = "***********"

    snippets = []
    for body in bodies:
        head_idx = body.find(head) # Find the line before the species details
        if head_idx == -1:
            logging.warning("No header text found. Skipping email")
            continue
        
        tail_idx = body.find(tail, head_idx + 1) # Find the end line (*********)
        if tail_idx == -1:
            logging.warning("No footer text found. Skipping email")
            continue
        
        observation_list: list[list[str]] = list(
            map( 
                lambda snip: [line.strip() for line in snip.splitlines() if (line.strip())], # Get non-empty lines
                re.split(r"\n\s*\n(?=(?:.*?\(.*?\) \(.*?\))|\*)", # Use regex to determine species snips
                body[head_idx:tail_idx])[1:] # Search in culled part of body
            )
        )
        for snip in observation_list:
            new_snip = [snip[0]]
            for line in snip[1:]:
                if line.startswith("-"): # Next information line
                    new_snip.append(line)
                else:              # Overflow of info to next line
                    new_snip[-1] += f" {line}"
            snippets.append(new_snip) # Add formatted snip to data
    return snippets

def call_api_gmail() -> Optional[tuple[list, int]]:
    try:
        gmail_svc = get_gmail_service()
        bodies, timestamp = get_gmail_bodies(gmail_svc)
        return bodies, timestamp
    except Exception:
        logger.error("Error while retrieving data from Gmail API:", exc_info=True)

'''
eBird API handlers
'''
def call_api_ebird(url: str) -> Optional[list[dict] | dict]:
    '''
    Calls the eBird API to retrieve bird sighting data.
    
    :param url: The URL of the API to call.
    :type url: str
    '''
    logger.info(f'Calling eBird API: {url}')
    payload = {}
    headers = {'X-eBirdApiToken': authentication.ebird_auth}
    result: requests.Response = requests.get(url, headers=headers, data=payload)
    if (result.status_code != 200):
        raise requests.ConnectionError(f"eBird API error {result.status_code}")
    data: list[dict] | dict = result.json()
    return data