from species import Species, speciesStore
from location import Region, Hotspot, gen_location, region_list
from api_handlers import *
from initialisations import *
from typing import Tuple, Optional
from datetime import date as dt
from json_handler import load_pkl
from sighting import gen_sighting, sightingStore

logger = logging.getLogger(__name__)
DATE_RE = re.compile(r"Reported (.+?) by")
COORDS_RE = re.compile(r"(-?\d+[\.,]\d+)[ ,]+(-?\d+[\.,]\d+)")
SPECIES_RE = re.compile(r"\(([^)]+)\)")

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
        logger.info(f"Could not find date: {line}")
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
     
def load_offline_gmail(predefined_hotspots: list[dict], hotspots: list[Hotspot], sightings: sightingStore, sci_lookup: speciesStore):
    EMAIL_FILE = "email_bodies.pkl"
    try:
        raw_mail_data = load_pkl(EMAIL_FILE)
        snippets_data = parse_species_snippets(raw_mail_data)
        parse_species_gmail(snippets_data, predefined_hotspots, hotspots, sightings, sci_lookup)
    except FileNotFoundError:
        logger.error("Could not find " + EMAIL_FILE, exc_info=True)
    except Exception:
        logger.error("Something went wrong", exc_info=True)

def process_gmail_data(predefined_hotspots: list[dict], hotspots: list[Hotspot], sightings: sightingStore, errors: dict, sciname_map: speciesStore) -> set:
    if (gmail_sightings := call_api_gmail()):
        snippets = parse_species_snippets(gmail_sightings[0])
        notify_sightings = parse_species_gmail(snippets, predefined_hotspots, hotspots, sightings, sciname_map)
        set_unix_timestamp(str(gmail_sightings[1]))
    else:
        errors["Gmail"] = True
        notify_sightings = set()
    return notify_sightings

def parse_species_gmail(
        snippets: list[list[str]], predefined_hotspots: list[dict], hotspots: list[Hotspot], sightings: sightingStore, sci_lookup: speciesStore) -> set:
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
    notify_sightings = set()

    for snip in snippets:
        snip_str = "\n".join(snip)
        try:
            name_line, date_line, loc_line, coords_line, checklist_line = snip[:5]
            is_rare = bool(len(snip) > 5)
        except ValueError:
            logger.error(f"Snippet does not have enough lines: {snip_str}")
            continue

        if (not (
            (species   := _parse_species_header(name_line, sci_lookup)) and
            (date      := _parse_date(date_line)) and
            (region    := _parse_region(loc_line, region_list)) and
            (coords    := _parse_coords(coords_line)) and
            (checklist := _parse_checklist(checklist_line)))
        ):
            logger.warning("Could not parse for the following snippet:\n" + snip_str)
            continue

        if date < (dt2.today().date() - timedelta(days=7)):
            logger.info("Skipped a sighting older than the cutoff date:\n" + snip_str)
            continue

        species.need.add(region)
        confirmed = ("CONFIRMED" in name_line)
        is_rare = (bool(len(snip) > 5) or confirmed)
        loc = gen_location(loc_line, coords, region, predefined_hotspots, hotspots)

        if (sighting := gen_sighting(species, date, loc, confirmed, checklist, is_rare, sightings)):
            notify_sightings.add(sighting)
            logger.debug(f"New sighting for notification: {str(sighting)}")

    return notify_sightings
    
def parse_species_ebird(raw_sightings: dict[str, list[dict]], all_species: speciesStore, predefined_hotspots: list[dict], hotspots: list[Hotspot], sightings: sightingStore) -> set:
    '''
    Calls the API to retrieve bird sightings.
    Used for rares alert and recent observations.

    :param all_sightings: The list of recent sightings to input.
    :type all_sightings: list
    :param targets: Where all species are stored.
    :type targets: speciesStore
    :param assume_rare: Whether to assume the species is rare (for rare alert).
    :type assume_rare: bool
    :param chk_dupe: Whether to assume that the species is a duplicate of an existing one in the list (for recent sightings).
    :type chk_dupe: bool
    '''
    logger.info("Parsing data...")

    new_sightings = set()
    for region, regional_sightings in raw_sightings.items():
        for obs in regional_sightings:
            species = all_species[obs['speciesCode']]
            
            if species.ignore_need:
                continue

            location = gen_location(obs['locName'],
                                    (obs['lat'], obs['lng']),
                                    region,
                                    predefined_hotspots,
                                    hotspots)

            if (sighting := gen_sighting(species,
                                         dt.fromisoformat(obs['obsDt'][:10]),
                                         location,
                                         obs['obsReviewed'],
                                         obs['subId'],
                                         True,
                                         sightings)):
                new_sightings.add(sighting)
        
        logger.info(f"eBird parsing finished for {region}")
        
    logger.info("eBird parsing finished")
    return new_sightings

def get_ebird_offline(region: str) -> list[dict]:
    '''
    Called when configs["offline_mode"] == 1
    '''
    target_file = f"Raw eBird Data\\rare_obs_{region}.json"
    try:
        logger.info(f'Calling data for {region} from file: {target_file}')
        sightings_ebird: list = load_json(target_file)
        return sightings_ebird
    except FileNotFoundError:
        logger.exception("Could not find the file " + target_file)
        return []
    
def get_ebird_data(regions: list, errors: dict, config: configStore) -> dict[str, list[dict]]:
    '''
    Calls the API to retrieve bird sightings.
    Used for rares alert and recent observations.
    
    :param url: The URL of the API to call.
    :type url: str
    :param region: The region of which to get eBird data for.
    :type region: str
    :param target_file: The file of which sighting details will be written to.
    :type target_file: str
    '''
    all_ebird_sightings = {}

    for region in regions:
        rare_url = f"https://api.ebird.org/v2/data/obs/{region}/recent/notable?back={config['AlertHistoryDays']}&sppLocale=en_UK&includeProvisional=true"
        
        logger.info(f'Calling API for rare alerts in region [{region}]')
        regional_sightings = call_api_ebird(rare_url)
        if regional_sightings is None:
            errors.setdefault("eBird", set()).add(region)
            logger.error(f"Could not load eBird regional data for {region}. Attempting to load from file")
            regional_sightings = get_ebird_offline(region)

        all_ebird_sightings[region] = regional_sightings
        logger.info(f"Loaded eBird regional data for {region}")
    
    save_ebird_data(all_ebird_sightings)
    return all_ebird_sightings

def save_ebird_data(api_sightings: dict[str, list[dict]]):
    for region, regional_sightings in api_sightings.items():
        target_file = f"Raw eBird Data\\rare_obs_{region}.json"
        save_json(target_file, regional_sightings)
