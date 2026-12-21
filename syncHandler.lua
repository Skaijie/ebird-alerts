function Initialize()
    Json = dofile(SKIN:ReplaceVariables("#@#dkjson.lua"))
    dofile(SKIN:ReplaceVariables("#@#rm_bangs.lua"))
    Vars = {
        CurrentGUI = "alert",
        CurrentPath = GetVar("CURRENTPATH"),
        LinesPerPage = 24,
        WidgetHeight = 0.5*tonumber(SKIN:GetVariable("SCREENAREAHEIGHT")),
        LastRefresh = GetVar("LastRefresh"),
        HoldState = 0
    }
    Paths = {
        Config = Vars.CurrentPath .. "widget_settings.json",
        APIStatus = Vars.CurrentPath .. "api_status.txt",
        Settings = Vars.CurrentPath .. "@Resources\\Settings.inc",
        LifeList = Vars.CurrentPath .. "species_excluded.txt",
        ColourTheme = Vars.CurrentPath .. "@Resources\\themes.json",
        Python = Vars.CurrentPath .. "secrets\\python_path.txt"
    }
    
    Config = ReadJson(Paths.Config)
    ColourTheme = ReadJson(Paths.ColourTheme)
    Regions = Config.Regions
    LifeList = ReadFile(Paths.LifeList) or {}
    PythonPath = ReadFile(Paths.Python)
    CurrentText = nil
    SetVar("HoldState", 0)
    SetVar("ScrollStep", 20)
    SetVar("PythonPath", PythonPath)
    SetOption("SyncTimeText", "Text", ParseUnixTime(Vars.LastRefresh))
    UpdateAllConfig()
    local theme
    if Config["DarkMode"] == true then
        theme = ColourTheme.DARK_COLOURS
    else
        theme = ColourTheme.LIGHT_COLOURS
    end
    for colorName, color in pairs(theme) do
        SetVar(colorName, color)
    end
    GetMainText()
    SetOption("SettingsSpeciesHeader", "Y", "([SettingRegion" .. #Regions ..":YH])")
    ToAlertsGUI()
    RegionsUpdate()
    UpdateMeter("*")
    Redraw()
end

-- Generic functions

function ShowButtonShape(section) -- Only one hover shape is actually used for all the buttons
    local buttonShape = "ButtonShape"
    SetOption(buttonShape, "Shape", "Rectangle -1,-1,(["..section..":W]+2),(["..section..":H]+2),5 | FillColor 1,1,1,32 | StrokeWidth 0")
    SetOption(buttonShape, "X", "["..section..":X]")
    SetOption(buttonShape, "Y", "["..section..":Y]")
    UpdateMeter(buttonShape)
    ShowMeter(buttonShape)
    Redraw()
end

-- Alerts GUI

function SwitchRegion(tabNum, region)
    for i = 1, 5 do
        SetOption("Tab"..i, "MeterStyle", "styleTabBase | styleTabInactive")
    end
    SetOption(tabNum, "MeterStyle", "styleTabBase | styleTabActive")
    Config.SelectedRegion = region
end

function UpdateSyncStatus(awaitSync)
    local status
    if (awaitSync == true) then
        status = "Syncing..."
    else
        status = GetVar("LastRefreshStatus")
    end
    SetOption("SyncStatusText", "Text", status)
end

function GetMainText(text_type) -- Gets the appropriate text based on the region selected
    if text_type == "exclusions" then
        CurrentText = LifeList
    else -- Gets alert text for current region
        CurrentText = ReadFile(Vars.CurrentPath .. "bird_alert_" .. Config.SelectedRegion .. ".txt", true)
    end
    -- Reset scroll
    TotalLines = #CurrentText
    LinesShownFrac = Vars.LinesPerPage / TotalLines
    SetVar("maxScrollIndex", TotalLines - Vars.LinesPerPage)
    SetVar("ScrollIndex", 1) -- Reset to top
    MainTextParseScroll()
end

function MainTextParseScroll() -- Sets the appropriate text to render in the widget
    local currentTextIndex = tonumber(GetVar("ScrollIndex")) or 1
    -- scroll clamps
    local maxLineIndex = TotalLines - Vars.LinesPerPage
    if currentTextIndex < 1 then currentTextIndex = 1 end
    if currentTextIndex > maxLineIndex then currentTextIndex = maxLineIndex end
    
    local output = ""
    for i = currentTextIndex, (currentTextIndex + Vars.LinesPerPage) do
        if CurrentText[i] then
            output = output .. CurrentText[i] .. "\n"
        end
    end

    if TotalLines <= Vars.LinesPerPage then
        HideMeterGroup("ScrollBarGroup")
    else
        ShowMeterGroup("ScrollBarGroup")
        local trackHeight = Vars.WidgetHeight*0.775
        local thumbHeight = math.max(trackHeight * LinesShownFrac, 20)
        local thumbMaxY = trackHeight - thumbHeight
        local scrollPct = (currentTextIndex - 1) / (maxLineIndex - 1)
        local thumbOffset = math.ceil(thumbMaxY * scrollPct)
        SetVar("ThumbHeight", thumbHeight)
        SetOption("MeterScrollThumb", "Y", thumbOffset .. "r")
        UpdateMeterGroup("ScrollBarGroup")
    end

    SetOption("MainText", "Text", output)
    UpdateMeter("MainText")
end

function OnBackButtonClick() -- this returns to the alert ui regardless of current ui shown
    HideMeterGroup("SettingsGUI")
    HideMeterGroup("LifeListGUI")
    ToAlertsGUI()
    Redraw()
end

function ParseUnixTime(time)
    if type(time) == "number" then
        local parsedTime = os.date("%d %b %Y, %H:%M", time)
        return parsedTime
    end
end

function UpdateSyncTime()
    local now = os.time()
    local utc_date = os.date("!*t", now)

    if type(utc_date) == "table" then
        local local_offset = os.difftime(now, os.time(utc_date))
        local local_unix_time = now + math.floor(local_offset)
        Vars.LastRefresh = local_unix_time
    end
    SetVar("LastRefresh", Vars.LastRefresh)

    local parsedTime = ParseUnixTime(now)
    SetVar("LastRefreshString", parsedTime)
    Write("Variables", "LastRefreshString", parsedTime, Paths.Settings)
    SetOption("SyncTimeText", "Text", parsedTime)
    UpdateMeter("SyncTimeText")
end

-- Switch GUIs
function ToLifeListGUI()
    SetOption("Subheader", "Text", "Excluded species")
    GetMainText("exclusions")
    SetOption("StatusText", "Text", "A bird alert widget based on eBird")
    SetOption("ExcludedButton", "Text", "Back")
    UpdateMeterGroup("MainGUIFixed")
    ShowMeterGroup("ExcludedGUI")
    Vars.CurrentGUI = "exclusions"
end

function FromSettingsGUI()
    HideMeterGroup("SettingsGUI")
    ShowMeter("MainText")
    ShowMeterGroup("ScrollBarGroup")
end

function ToSettingsGUI()
    HideMeterGroup("MainGUIFixed")
    SetOption("Subheader", "Text", "Settings")
    ShowMeterGroup("SettingsGUIFixed")
    SettingsShowRegions()
    UpdateMeterGroup("SettingsGUIFixed")
    SettingsGUIShowTicks()
    Vars.CurrentGUI = "settings"
end

function ToAlertsGUI()
    GetMainText()
    if (#Regions > 1) then
        for i = 1, #Regions do ShowMeter("Tab"..i) end
    else
        SetOption("Subheader", "Text", "Alerts for " .. Config.SelectedRegion)
    end
    ShowMeter("Subheader")
    Vars.CurrentGUI = "alert"
end

function ToggleGUI(to) -- Changes settings GUI, alerts GUI and exclusions GUI
    if Vars.CurrentGUI == "settings" then FromSettingsGUI()
    elseif Vars.CurrentGUI == "exclusions" then
        SetOption("ExcludedButton", "Text", "Excluded species")
        HideMeterGroup("ExcludedGUI")
    end
    if Vars.CurrentGUI == to then ToAlertsGUI()
    elseif to == "settings" then ToSettingsGUI()
    elseif to == "exclusions" then ToLifeListGUI()
    end
    Redraw()
end

-- Settings GUI
function SettingsShowRegions() -- Shows the region part (text and del button) of settings
    for i = 1, #Regions do
        ShowMeter("SettingRegion"..i)
        if #Regions == 1 then return end
        
        ShowMeter("RegionDel"..i)
    end
end

function ToggleBoolConfig(varName)
    if type(Config[varName]) ~= "boolean" then return end
    local newVal = not Config[varName]
    UpdateConfig(varName, newVal)
    local checkName = varName .. "Chk"
    if newVal == true then ShowMeter(checkName) else HideMeter(checkName) end
    UpdateMeter(varName)
    Redraw()
end

function ToggleDarkMode()
    ToggleBoolConfig("DarkMode")
    local theme
    if Config["DarkMode"] == true then
        theme = ColourTheme.DARK_COLOURS
    else
        theme = ColourTheme.LIGHT_COLOURS
    end
    for colorName, color in pairs(theme) do
        SetVar(colorName, color)
    end

    UpdateMeter("*")
    Redraw()
end

function SettingsGUIShowTicks()
    for key, value in pairs(Config) do
        if type(value) == "boolean" then
            local settingName = key .. "Chk"
            SetOption(settingName, "Y", "([".. key ..":Y]-[TextHeight:H]*0.25)")
            
            if value == true then
                UpdateMeter(settingName)
                ShowMeter(settingName)
            end
        end
    end
end

-- Set configs
function DeleteSpeciesData()
    -- does not include non-species configurations
    for _, region in ipairs(Regions) do
        os.remove(Vars.CurrentPath .. "eBird Data\\rare_obs_" .. region .. ".json")
        os.remove(Vars.CurrentPath .. "bird_alert_" .. region .. ".txt")
    end
    os.remove(Vars.CurrentPath .. "datasets\\generated_hotspots.pkl")
    os.remove(Vars.CurrentPath .. "datasets\\ebird_taxonomy.pkl")
    os.remove(Vars.CurrentPath .. "datasets\\sightings_list.pkl")
    WriteFile(Vars.CurrentPath .. "last_processed_email.txt", "0")
end

function ModifyLifeListSpecies(species)
    local result = BinaryInsert(LifeList, species)
    if result > 0 then
        table.remove(LifeList, result)
        print("Removed " .. species .. " from lifelist")
    else
        print("Added " .. species .. " to lifelist")
    end

    WriteJson(LifeList)
    GetMainText("exclusions")
    UpdateMeterGroup("MainGUIFixed")
end

function UpdateAllConfig()
    for key, value in pairs(Config) do
        SetVar(key, value)
    end
end

function UpdateConfig(key, value)
    if Config[key] == nil then
        print("ERROR: Could not find setting with name " .. key)
    elseif type(value) == type(Config[key]) then
        Config[key] = value
    else
        print("ERROR: type mismatch")
    end
    WriteJson(Paths.Config, Config)
end

---- Regions
function RegionsUpdate()
    for i = 1, #Regions do
        -- Subheader tabs
        SetOption("Tab"..i, "Text", Regions[i])
        -- Settings GUI
        SetOption("SettingRegion"..i, "Text", i .. ". " .. Regions[i])
        UpdateMeter("SettingRegion"..i)
        UpdateMeter("RegionDel"..i)
        UpdateMeterGroup("RegionTabs")
    end
    SetOption("SettingsRegionCount", "Text", "Alert regions: " .. #Regions)
    SetOption("SettingsSpeciesHeader", "Y", "([SettingRegion" .. #Regions .. ":YH])")
end

function RegionToggleInput() -- toggles the user's ability to add new regions
    if #Regions >= 5 then
        DisableMeasure("AddRegion")
        SetOption("AddRegionShape", "Text", "Max regions reached")
    else
        EnableMeasure("AddRegion")
        SetOption("AddRegionShape", "Text", "Enter a region")
    end
    UpdateMeterGroup("SettingsGUI")
end

function RegionAdd(region)
    for i = 1, #Regions do
        if Regions[i] == region then
            print("Region already added")
        return end
    end
    table.insert(Regions, region)
    table.sort(Regions)
    RegionsUpdate()

    ShowMeter("SettingRegion"..#Regions)
    ShowMeter("RegionDel1")
    ShowMeter("RegionDel"..#Regions)
    Redraw()
end

function RegionDel(regionNum)
    if Config.SelectedRegion == Regions[#Regions] then
        UpdateConfig("SelectedRegion", Regions[#Regions - 1])
    end

    HideMeter("SettingRegion" .. #Regions)
    HideMeter("RegionDel"..#Regions)
    if #Regions == 1 then
        HideMeter("RegionDel1")
        SetOption("Subheader", "Text", "Alerts for " .. Regions[1])
    end
    
    table.remove(Regions, regionNum)
    RegionsUpdate()
    Redraw()
end

-- Helper functions
function ReadFile(path, toTable)
    toTable = toTable or false
    local f = io.open(path, "r")
    if not f then print("ERROR: Could not find file") return end

    local content
    if toTable == false then
        content = f:read("*a")
    else
        content = {}
        for line in f:lines() do table.insert(content, line) end
    end
    f:close()
    
    return content
end

function ReadJson(path)
    local content = ReadFile(path)
    if type(content) == "string" then
        return Json.decode(content)
    end
end

function WriteFile(path, content)
    local file = io.open(path, "w")
    if not file then error("Could not open file at " .. path) return end
    if type(content) == "table" then
        file:write(table.concat(content, "\n"))
    else
        file:write(content)
    end
    file:close()
end

function WriteJson(path, content)
    local encodedContent = Json.encode(content, {indent = true})
    WriteFile(path, encodedContent)
end

function BinaryRemove(sortedTable, value)
    local low = 1
    local high = #sortedTable
    local mid

    while low <= high do
        mid = (high + low) / 2
        if sortedTable[mid] == value then
            break
        elseif sortedTable[mid] < value then
            low = mid + 1
        else
            high = mid - 1
        end
    end

    if low > high then
        print("Value not found")
    else
        table.remove(sortedTable, mid)
    end
end

function BinaryInsert(sortedTable, value)
    local low = 1
    local high = #sortedTable
    local mid

    while low <= high do
        mid = (high + low) / 2
        if sortedTable[mid] == value then
            print("Value is already in table")
            return mid
        elseif sortedTable[mid] < value then
            low = mid + 1
        else
            high = mid - 1
        end
    end

    table.insert(sortedTable, value)
    return 0
end