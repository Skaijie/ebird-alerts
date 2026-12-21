from sighting import Sighting, sightingStore, del_condemned_sightings
from datetime import datetime as dt2, timedelta
from initialisations import configStore
from handler_api_ebird import fetch_ebird_api_data
import logging

logger = logging.getLogger(__name__)

def validate_sighting(sighting: Sighting, config: configStore) -> bool:
    """
    Checks whether a sighting still exists in eBird.
    This is useful for checking if a sighting was removed and the same should be done in the widget database.

    Args:
        sighting (Sighting): The sighting to validate.
        config (configStore): Config library.

    Returns:
        bool: Returns True if the sighting was found in eBird, otherwise returns False.
    """
    recent_obs_url = f"https://api.ebird.org/v2/data/obs/{sighting.location.region}/recent/{sighting.species.species_code}?back={config['AlertHistoryDays']}" # url for recent observations of a species (if any) within alert history length
    print(recent_obs_url)
    reference_sightings = fetch_ebird_api_data(recent_obs_url)
    
    if reference_sightings:
        for existing_sighting in reference_sightings:
            if existing_sighting["subId"] == sighting.checklist and existing_sighting["speciesCode"] == sighting.species.species_code:
                return True
    
    return False # not found in eBird

def sightings_purge_old(sightings_store: sightingStore, config: configStore):
    condemned_sightings: set[Sighting] = set()
    for sighting in sightings_store.values():
        if (
            sighting.date < (dt2.now() - timedelta(days=7)).date()
            or (
                sighting.rare_sighting
                and not sighting.confirmed
                and not validate_sighting(sighting, config)
                )
            ):
            condemned_sightings.add(sighting)
    
    del_condemned_sightings(condemned_sightings, sightings_store)