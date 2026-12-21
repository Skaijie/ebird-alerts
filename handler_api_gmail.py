from datetime import date as dt
from species import Species, speciesStore
from location import Region, Hotspot, gen_location, region_list
import requests
import re
from base64 import urlsafe_b64decode
from initialisations import *
from pathlib import Path
from typing import Tuple, Optional
from tqdm import tqdm
from json_handler import load_pkl, save_pkl
from google.auth.transport.requests import Request
from google.auth.exceptions import RefreshError
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow
from googleapiclient.discovery import build, Resource
from sighting import gen_sighting, sightingStore, Sighting
from datetime import timedelta

logger = logging.getLogger(__name__)
'''
Each species looks something like this:

Crimson Finch (Neochmia phaeton) (1)
- Reported Jan 1, 2026 10:10 by John Doe
- Place Name, Country
- Map: http://maps.google.com/?ie=UTF8&t=p&z=13&q=latAndLong
- Checklist: https://ebird.org/checklist/S123456789
- Comments: "If no comment, then is not considered rare by eBird, however the reverse is not always true"
'''

# Timestamp get and set
def get_last_update_timestamp() -> float:
    '''
    Returns the unix timestamp of the previously processed email.
    '''
    try:
        return int(Path(LAST_PROCESSED_FILE).read_text().strip())
    except Exception:
        logger.warning("Could not parse a timestamp, using current time", exc_info=True)
        return dt2.now().timestamp()
def set_unix_timestamp(timestamp: float):
    stamp = str(timestamp)
    Path(LAST_PROCESSED_FILE).write_text(stamp)
    logger.debug("Wrote timestamp " + stamp + " to file")

# Service parameters
SCOPES = ["https://www.googleapis.com/auth/gmail.modify"]
LAST_PROCESSED_FILE = "last_processed_email.txt"
TOKEN_FILE = "secrets/token.json"
CRED_FILE = "secrets/credentials.json"
def get_gmail_service() -> Resource:
    '''Authenticates and returns the Gmail service.'''
    logger.info("Calling Gmail API")
    creds = None
    try:
        creds = Credentials.from_authorized_user_file(TOKEN_FILE, SCOPES)
        if not creds or not creds.valid:
            if creds and creds.expired and creds.refresh_token:
                logger.info("Refreshing credential token. A prompt may appear to login")
                creds.refresh(Request())
            else:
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
def fetch_needs_emails(service, cutoff: int, max_results: int=500) -> tuple[list, float]:
    """
    Fetches bodies of all 'photography' emails newer than the local record.
    Returns a list of strings (email bodies).
    """
    cutoff += 1     # Shift the cutoff date by 1, as the gmail request is sent as "after:date"
    EMAIL_FILE = "email_bodies.pkl"
    last_update_timestamp = get_last_update_timestamp()
    newest_timestamp = last_update_timestamp
    email_bodies = []
    page_token = None
    regions_local = "Singapore"
    cutoff_dt_gmail = (dt2.now() - timedelta(days=cutoff)).strftime("%Y/%m/%d")
    
    logger.info(f"Getting all mails sent after {cutoff_dt_gmail} (YYYY/MM/DD)")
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
            
            if current_mail_timestamp <= last_update_timestamp: # Email 
                iter_mails.close()
                logger.info("Reached previously parsed email. Timestamp: " + str(current_mail_timestamp))
                break
            elif current_mail_timestamp > newest_timestamp:
                unix_timestamp_latest = current_mail_timestamp
            
            body_text = get_mail_body(full_msg.get("payload", {}))
            if body_text:
                email_bodies.append(body_text)
        
        page_token = list_resp.get("nextPageToken")
        if not page_token:
            break
    
    if email_bodies:
        save_pkl(EMAIL_FILE, email_bodies)
    return email_bodies, newest_timestamp

# Mail and text parsers
SPECIES_RE = re.compile(r"\(([^)]+)\)") # bracketed scientific name
DATE_RE = re.compile(r"Reported (.+?) by") # date with format mmm D, yyyy
COORDS_RE = re.compile(r"(-?\d+[\.,]\d+)[ ,]+(-?\d+[\.,]\d+)") # coords with format (lat, long)
def _parse_species_header(line: str, sci_lookup: speciesStore) -> Optional[Species]:
    line = line.lower()
    metadata = SPECIES_RE.findall(line)
    for segment in metadata:
        clean_seg = segment.strip()
        if clean_seg in sci_lookup:
            return sci_lookup[clean_seg]
    
    logger.error(f"Could not find species in line: {line}")
def _parse_date(line: str) -> Optional['dt']:
    if not (obs_date := DATE_RE.search(line)):
        logger.warning(f"Could not find date: {line}")
        return
    try:
        date_str = obs_date.group(1)[:12]
        return dt2.strptime(date_str, "%b %d, %Y").date()
    except ValueError:
        logger.info(f"Date parse failed for string: {line}")
def _parse_region(line: str, valid_regions: dict[str, Region]) -> Optional[str]:
    for region_code, region in valid_regions.items():
        if region.name in line:
            return region_code
    logger.info(f"Region not found: {line}")
def _parse_coords(line: str) -> Optional[Tuple[float, float]]:
    match = COORDS_RE.search(line)
    if match:
        return (float(match.group(1).strip()), float(match.group(2).strip()))
    
    logger.info(f"Could not find coords: {line}")
def _parse_checklist(line: str) -> Optional[str]:
    if ((index := line.rfind("S")) != -1):
        return line[index:]
    
    logger.info(f"Could not find checklist: {line}")

def gmail_parse_body_as_sections(body: str) -> Optional[list[list[str]]]:
    HEAD = "eBird encourages safe"
    TAIL = "***********"

    head_idx = body.find(HEAD) # Find the line before the species details
    if head_idx == -1:
        logging.warning("No header text found. Skipping email")
        return
        
    tail_idx = body.find(TAIL, head_idx + 1) # Find the end line (asterisks)
    if tail_idx == -1:
        logging.warning("No footer text found. Skipping email")
        return
        
    raw_sightings: list[list[str]] = list(
        map( 
            lambda snip: [line.strip() for line in snip.splitlines() if (line.strip())], # Get non-empty lines
            re.split(r"\n\s*\n(?=(?:.*?\(.*?\) \(.*?\))|\*)", # Use regex to determine species snips
            body[head_idx:tail_idx])[1:] # Cull non-relevant parts of body
        )
    )
    
    return raw_sightings
def gmail_parse_raw_sighting(
        raw_sighting: list[str], predefined_hotspots: list[dict], hotspots: list[Hotspot], existing_sightings: sightingStore, new_sightings: dict[dt, dict], sci_lookup: speciesStore) -> Optional[Sighting]:
    '''
    Takes in a set of snippets, each referring to a single sighting.

    :param all_sightings: The list of recent sightings to input.
    :type all_sightings: list
    :param targets: Where all species are stored.
    :type targets: speciesStore
    :param assume_rare: Whether to assume the species is rare (for rare alert).
    :type assume_rare: bool
    :param chk_dupe: Whether to assume that the species is a duplicate of an existing one in the list (for recent sightings).
    :type chk_dupe: bool
    '''
    parsed_sighting = [raw_sighting[0]]
    for line in raw_sighting[1:]:
        if line.startswith("-"): # Next information line
            parsed_sighting.append(line)
        else: # Add overflow info to previous line
            parsed_sighting[-1] += f" {line}"
    
    sighting_singleline = "\n".join(parsed_sighting)
    try:
        name_line, date_line, loc_line, coords_line, checklist_line = parsed_sighting[:5]
    except ValueError:
        logger.warning(f"Snippet does not have enough lines: {sighting_singleline}")
        return
    
    if (not (
        (species       := _parse_species_header(name_line, sci_lookup))
        and (date      := _parse_date(date_line))
        and (region    := _parse_region(loc_line, region_list))
        and (coords    := _parse_coords(coords_line))
        and (checklist := _parse_checklist(checklist_line)))
    ):
        logger.warning("Could not parse for the following snippet:\n" + sighting_singleline)
        return

    if date < (dt2.today().date() - timedelta(days=7)):
        logger.debug("Skipped a sighting older than the cutoff date:\n" + sighting_singleline)
        return
    
    species.need.add(region)
    confirmed = ("CONFIRMED" in name_line)
    loc = gen_location(loc_line, coords, region, predefined_hotspots, hotspots)

    gen_sighting(species, date, loc, confirmed, checklist, existing_sightings, new_sightings)

# Main flow
def gmail_api_flow(predefined_hotspots: list[dict], hotspots: list[Hotspot], sightings: sightingStore, new_sightings: dict[dt, dict], sciname_map: speciesStore, offline: bool):
    '''
    Gets raw gmail data, processes it, and attempts to parse a new Sighting object.
    '''
    OFF_EMAIL_FILE = "email_bodies.pkl"
    
    if offline:
        try:
            emails = load_pkl(OFF_EMAIL_FILE)
            timestamp = get_last_update_timestamp()
        except Exception:
            logging.exception("Something went wrong:", exc_info=True)
            return
    else:
        try:
            svc = get_gmail_service()
            emails, timestamp = fetch_needs_emails(svc, cutoff=7)
        except Exception:
            logging.exception("Something went wrong:", exc_info=True)
            return
    
    if emails:
        for email in emails:
            raw_sightings = gmail_parse_body_as_sections(email)
            if raw_sightings:
                for raw_sighting in raw_sightings:
                    gmail_parse_raw_sighting(raw_sighting, predefined_hotspots, hotspots, sightings, new_sightings, sciname_map)
                        
        set_unix_timestamp(timestamp)