import collections
import logging
import re
import requests
from initialisations import get_config, log_init, configStore
from handler_api_ebird import speciesStore
from species import Species as speciesStore, map_names
from handler_api_gmail import gmail_api_flow
from handler_api_ebird import ebird_api_flow
from sighting import sightingStore, alerts_add_sighting, alerts_format_string
from sighting_handler import sightings_purge_old
from datetime import date as dt, datetime as dt2
from json_handler import *
from pathlib import Path
from google.auth.exceptions import RefreshError
from parse_taxonomy_file import taxonomy_to_obj

CONFIG_FILE = "widget_settings.json"
config, regions = get_config(CONFIG_FILE)
log_init(config)

logger = logging.getLogger(__name__)

Time = collections.namedtuple("time_data", ("init_time", "init_date_str",
"alert_cutoff_time", "alert_cutoff_time_epoch",
"alert_cutoff_date", "alert_cutoff_date_str"))

# Output and text parse
def build_status_message(config: configStore, is_night: int, error_flags: set|None=None):
    text_status = f"Synced {dt2.strftime(dt2.now(), '%d %b %Y %H:%M')}\n"
    if error_flags: text_status += "API error: " + ", ".join(error_flags) + "\n"
    
    if config["Debug"] == 1: text_status += "Debug mode on\n"
    elif config["Debug"] == 2: text_status += "Refreshed via VSCode\n"

    if is_night: text_status += f"Refresh rate: {config['NightRefreshRate']} mins"
    else: text_status += f"Refresh rate: {config['RefreshRate']} mins"
    Path("api_status.txt").write_text(text_status, encoding="utf-8")

def status_message():
    pass

PATTERN_WRAPPER = re.compile(r"(\[[CU]\])|([\u4e00-\u9fff])|(\s)|(-)")
def wrap_text_with_correction(text: str, max_disp_chars: int) -> str:
    """
    Splits text into lines based on display width corrections.
    Returns a list of strings.
    """
    newline_startidx = []
    
    for match in PATTERN_WRAPPER.finditer(text):
        if match.group(1): # Confirmation status found, use index of next char, correct width by length of match
            newline_startidx.append((match.end(), match.start() - match.end()))
        elif match.group(2): # CJK found, correct width by 1
            newline_startidx.append((match.start(), 1))
        elif match.group(3): # Space found, use its index
            newline_startidx.append((match.start(), 0))
        else: # Hyphen found, use index of next char
            newline_startidx.append((match.end(), 0))

    # Wrapping logic
    new_string = ""
    line_start = 0
    line_end = 0
    char_length_correction = 0
    prev_correction = 0

    for match_end_idx, correction in newline_startidx:
        current_segment_len = match_end_idx - line_start
        if current_segment_len + char_length_correction > max_disp_chars:
            new_string += (text[line_start:line_end]) + "\n"
            line_start = line_end + (not bool(prev_correction))
        else:
            line_end = match_end_idx
            char_length_correction += correction
        prev_correction = correction

    # Append remaining text
    if line_start < len(text):
        new_string += (text[line_start:])

    return new_string
def write_alerts_and_notifs(sightings: sightingStore, new_sightings: dict[dt, dict]):
    sightings_by_region: dict[str, dict[dt, dict]] = {}
    for sighting in sightings.values():
        region = sighting.location.region
        sightings_by_region.setdefault(region, {})
        alerts_add_sighting(sighting, sightings_by_region[region])
    
    for region, region_data in sightings_by_region.items():
        file_path = f"bird_alert_{region}.txt"
        write_alert(region_data, file_path)
    
    NOTIF_FILE = "Notify\\notif.txt"
    write_alert(new_sightings, NOTIF_FILE)

def write_alert(sightings: dict[dt, dict], path: str, notify: bool=False):    
    region_alert_str = alerts_format_string(sightings, notify)
    region_alert_str = "\n".join(map(wrap_text_with_correction,
        region_alert_str.split("\n"),
        [58] * len(region_alert_str)))
    Path(path).write_text(region_alert_str, encoding="utf-8")

def setup_taxonomy(taxo_file, species_file) -> speciesStore:
    if not isinstance(species_dict := load_pkl(species_file), dict):
        species_dict = taxonomy_to_obj(taxo_file, species_file)
    return species_dict

def setup_sightings(sightings_file) -> sightingStore:
    if not isinstance(sightings_dict := load_pkl(sightings_file), dict):
        sightings_dict = sightingStore()
    return sightings_dict

def setup_hotspots(hotspots_file: str, hotspots_predef_file: str):
    predefined_hotspots = load_json(hotspots_predef_file)
    try:
        hotspot_list = load_pkl(hotspots_file)
        if not hotspot_list:
            hotspot_list = []
    except Exception:
        logging.exception(f"Hotspots file not found: {hotspots_file}")
        hotspot_list = []
    return predefined_hotspots, hotspot_list

def update_settings_inc(key: str, value: str):
    PATH_DIR = "@Resources\\Settings.inc"
    try:
        lines = Path(PATH_DIR).read_text().splitlines()
        for i in range(len(lines)):
            if lines[i].find(key) > -1:
                lines[i] = key + "=" + value
                break
        Path(PATH_DIR).write_text("\n".join(lines))
        return True
    except FileNotFoundError:
        logging.exception(f"Could not find file at {PATH_DIR}")
        return False

def main():
    try:
        start_time = dt2.now()
        
        HOTSPOTS_FILE = "datasets\\generated_hotspots.pkl"
        HOTSPOTS_PREDEF_FILE = "datasets\\predefined_hotspots.json"
        SIGHTINGS_FILE = "datasets\\sightings_list.pkl"
        TAXO_FILE = "datasets\\eBird_taxonomy_v2025.csv"
        SPECIES_FILE = "datasets\\ebird_taxonomy.pkl"
        
        logger.info("Initialising updater")
        predefined_hotspots_list, hotspot_list = setup_hotspots(HOTSPOTS_FILE, HOTSPOTS_PREDEF_FILE)
        
        try:
            species_dict = setup_taxonomy(TAXO_FILE, SPECIES_FILE)
            sightings_dict = setup_sightings(SIGHTINGS_FILE)
            sci_name_map, com_name_map = map_names(species_dict)
            new_sightings = {}
            logger.info("Starting API calls...")
            sightings_purge_old(sightings_dict, config)
            ebird_api_flow(regions, config, False, species_dict, predefined_hotspots_list, hotspot_list, sightings_dict, new_sightings)
            gmail_api_flow(predefined_hotspots_list, hotspot_list, sightings_dict, new_sightings, sci_name_map, False)
            save_pkl(HOTSPOTS_FILE, hotspot_list)
            save_pkl(SIGHTINGS_FILE, sightings_dict)
            write_alerts_and_notifs(sightings_dict, new_sightings)
        except (requests.ConnectionError, RefreshError):
            status = "No internet - sync failed"
            logger.exception(status, exc_info=True)
        
        #debug_species(species_store)
        end_time = dt2.now()
        done = f'Done! Took {end_time - start_time}'
        logger.info(done)
        #show_loc_plot(get_gdf_generic(get_stn_df()), get_gdf_generic(get_hotspot_df(hotspot_list)))
        status = "Sync success"
    except Exception:
        status = "Sync failed"
        logger.exception(status, exc_info=True)
    
    update_settings_inc("LastRefreshStatus", status)

if __name__ == "__main__":
    main()
