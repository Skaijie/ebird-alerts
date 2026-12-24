from creds import authentication
import logging
import requests
from datetime import date as dt
from initialisations import configStore
from json_handler import load_json, save_json
from location import Hotspot, gen_location
from sighting import sightingStore, gen_sighting
from species import speciesStore
from typing import Optional

logger = logging.getLogger(__name__)

'''
eBird API handlers
'''
def fetch_ebird_api_data(url: str) -> Optional[list[dict] | dict]:
    '''
    Calls the eBird API and retrieves bird sighting data.
    
    :param url: The URL of the API to call.
    :type url: str
    '''
    logger.info(f'Calling eBird API: {url}')
    payload = {}
    headers = {'X-eBirdApiToken': authentication.ebird_auth}
    result: requests.Response = requests.get(url, headers=headers, data=payload)
    if (result.status_code != 200):
        print(result.status_code)
        raise requests.ConnectionError(f"eBird API error {result.status_code}")
    data: list[dict] | dict = result.json()
    return data

def parse_species_ebird(obs: dict, region: str, all_species: speciesStore, predefined_hotspots: list[dict], hotspots: list[Hotspot], sightings: sightingStore, new_sightings: dict[dt, dict]):
    '''
    Takes an eBird sighting (dict) and processes it into a Sighting object.

    :param obs: The raw sighting data from eBird.
    :type obs: dict
    '''
    species = all_species[obs['speciesCode']]
    if species.ignore_need:
        return
    loc = gen_location(obs['locName'], (obs['lat'], obs['lng']), region, predefined_hotspots, hotspots)
    gen_sighting(species,
                dt.fromisoformat(obs['obsDt'][:10]),
                loc,
                obs['obsReviewed'], # Reviewed observation that is still on the rare list is confirmed
                obs['subId'],
                sightings,
                new_sightings,
                True)
    
def get_ebird_region_sightings(region: str, config: configStore, offline: bool) -> list[dict]:
    '''
    Calls the API to retrieve bird sightings.
    Used for rares alert and recent observations.
    
    :param region: The region of which to get eBird data for.
    :type region: configStore
    :param config: The configuration file.
    :type config: configStore
    :param offline: Whether to get offline data.
    :type offline: bool
    '''
    target_file = f"Raw eBird Data\\rare_obs_{region}.json"
    if offline:
        try:
            logger.info(f'Calling data for {region} from file: {target_file}')
            region_sightings = load_json(target_file)
        except FileNotFoundError:
            logger.exception("Could not find the file " + target_file)
            return []
    else:
        logger.info(f'Calling API for rare alerts in region [{region}]')
        rare_url = f"https://api.ebird.org/v2/data/obs/{region}/recent/notable?back={config['AlertHistoryDays']}&sppLocale=en_UK&includeProvisional=true"
        region_sightings = fetch_ebird_api_data(rare_url)
        save_json(target_file, region_sightings)
    if type(region_sightings) is list:
        logger.info(f"Loaded eBird regional data for {region}")
        return region_sightings
    
    raise Exception(f"Could not load data for {region}")

def ebird_api_flow(regions: list[str], config: configStore, offline: bool, all_species: speciesStore, predefined_hotspots: list[dict], hotspots: list[Hotspot], sightings: sightingStore, new_sightings: dict[dt, dict]):
    for region in regions:
        logging.debug(f"Obtaining region data: {region}")
        region_sightings = get_ebird_region_sightings(region, config, offline)
        logging.debug(f"Processing sightings for {region}")
        for sighting in region_sightings:
            parse_species_ebird(sighting, region, all_species, predefined_hotspots, hotspots, sightings, new_sightings)