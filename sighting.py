from species import Species as Sp
from datetime import date as dt
from location import Location as Loc
from typing import Optional, TypeAlias
import logging

logger = logging.getLogger(__name__)

class Sighting:
    def __init__(self, species: Sp, sci_name: str, date: dt, location: Loc, confirmed: int, checklist: str, rare_sighting: Optional[bool] = None) -> None:
        """_Represents sightings on eBird, with some special cases._

        Args:
            species (Sp): _The species code (based on eBird)_
            sci_name (str): _The species's scientific name (based on eBird)_
            date (dt): _The date the sighting was recorded. If two sightings share the same species, location, and date, they will be merged together._
            location (Loc): _Where the sighting was recorded._
            confirmed (int): _Whether the sighting was confirmed, with the following ruleset:_
        
                -1: The sighting was not found in eBird, and is pending removal from the local database. This should never exist if the widget is not refreshing.

                0: The sighting is not confirmed.

                1: The sighting is confirmed.

                2: The sighting does not have a confirmation status; it is not a rare sighting.
            
            checklist (str): _The checklist ID (based on eBird)_
            rare_sighting (Optional[bool], optional): _Whether this is a rare sighting. Defaults to None (i.e. false)._
        """
        self.species: Sp = species
        self.species_name: str = sci_name
        self.date: dt = date
        self.location: Loc = location
        self.confirmed = confirmed
        self.checklist: str = checklist
        self.rare_sighting: Optional[bool] = rare_sighting
        self.chash = self.species_name.rstrip(" ") + self.location.name + self.date.isoformat()
    
    def str_confirmed(self, alert: bool=False) -> str:
        if not self.confirmed: return ""
        if alert: return "[C]"
        return "confirmed"
    def str_rare(self, alert: bool=False) -> str:
        if not self.rare_sighting: return ""
        if alert: return "[R]"
        return "rare"
    def str_sighting_stats(self) -> str:
        if (stats := f"({'/'.join((self.str_confirmed(), self.str_rare()))}) "):
            return stats
        return ""
    
    def __eq__(self, other):
        return (self.species_name == other.species_name and self.date == other.date and self.location == other.location)
    def __hash__(self):
        species_name = getattr(self, 'species_name', None)
        date = getattr(self, 'date', None)
        location = getattr(self, 'location', None)
        return hash((species_name, date, location))
    def __str__(self):
        return f"{self.str_sighting_stats()}{self.species.common_name} reported at {str(self.location)} on {self.date.strftime('%Y-%m-%d')}"
    
notifStore: TypeAlias = set[Sighting]
sightingStore: TypeAlias = dict[str, Sighting]

def sighting_format_loc_string(sighting: Sighting, notify: bool) -> str:
    string = sighting.location.name
    if notify:
        string += f", {sighting.location.region}"
    if sighting.rare_sighting:
        string += " [R]"
        if sighting.confirmed:
            string += "[C]"
    
    return string
def alerts_add_sighting(sighting: Sighting, sightings: dict[dt, dict[str, dict]]):
    date = sighting.date
    name = sighting.species.common_name
    (sightings
        .setdefault(date, {})
        .setdefault(name, {})
        .setdefault("sightings", set()))
    sp = sightings[date][name]
    sp.setdefault("need", False)
    sp["need"] = sp["need"] or (len(sighting.species.need) > 0)
    sp["sightings"].add(sighting)
def alerts_format_string(sightings: dict[dt, dict[str, dict]], notify: bool):
    '''
    Takes in a alert sighting dictionary and returns the respective region sighting string.
    '''
    alert_output = ""
    for date, sp in sorted(sightings.items(), reverse=True):
        alert_output += date.isoformat() + "\n"
        for name, data in sorted(sp.items(), key=lambda s: s[0]):
            if data["need"] is True:
                alert_output += "[N] "
            list_region = len(data["sightings"]) * [notify]
            alert_output += (name
                + ": "
                + ", ".join(map(
                    sighting_format_loc_string,
                    sorted(data["sightings"], key=lambda sighting: sighting.location.name),
                    list_region))
                + "\n")
        alert_output += "\n"
    
    return alert_output.strip()

def gen_sighting(species: Sp, date: dt, location: Loc, confirmed: int, checklist: str, sighting_list: sightingStore, new_sightings: dict[dt, dict], is_rare: bool=False) -> bool:
    """Generates a Sighting object.

    Args:
        species (Sp): The species for which to add a sighting for.
        date (dt): The sighting date.
        location (Loc): Where the sighting occurred.
        confirmed (int): Whether the sighting was reviewed by eBird and confirmed.
        checklist (str): The eBird checklist ID.
        is_rare (bool): Whether the sighting is considered rare.
        sighting_list (list[Sighting]): The list of sightings (for all species) to add this sighting to.

    Returns:
        Optional[Sighting]: The sighting itself if one was generated.
    """
    species_chash = species.sci_name.rstrip(" ") + location.name + date.isoformat()
    if species_chash in sighting_list:
        existing_sighting = sighting_list[species_chash]
        logging.info(f"Found an identical sighting at {str(existing_sighting.location)}")
        if confirmed:
            sighting_list[species_chash].confirmed = confirmed # Update existing sighting to true if any sighting confirmed for that date
        return False
    
    sighting = Sighting(species, species.sci_name, date, location, confirmed, checklist, is_rare)
    sighting_list[species_chash] = sighting
    species.sightings[species_chash] = sighting
    alerts_add_sighting(sighting, new_sightings)
    return True

def del_condemned_sightings(condemned_sightings: set[Sighting], sightings_store: sightingStore):
    for sighting in condemned_sightings:
        sighting.species.sightings.pop(sighting.chash, None)
        sightings_store.pop(sighting.chash, None)
def del_sightings(sightings_store: sightingStore, species: Optional[Sp], date: Optional[dt], location: Optional[Loc]):
    if not (species or date or location):
        logging.error("At least one parameter must be specified")
        return
    
    if (date and location) and not species:
        logging.error("Date and location cannot be specified together without species")
        return
    
    search = species.sightings.values() if species else sightings_store.values()

    condemned_sightings: set[Sighting] = set()

    for sighting in search:
        if (date and sighting.date != date) or (location and sighting.location != location):
            continue
        condemned_sightings.add(sighting)
        if species and date and sighting:
            break
    else: # iterated through all sightings without finding a target
        logging.warning("No sighting with the given parameters found.")

    del_condemned_sightings(condemned_sightings, sightings_store)