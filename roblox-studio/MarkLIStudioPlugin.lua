-- Mark-LI Studio Tools
-- Standalone Roblox Studio plugin. This file does not modify the Mark-LI Python app.
-- Install: save this file as a .lua plugin in Roblox Studio's Plugins folder.

local ChangeHistoryService = game:GetService("ChangeHistoryService")
local Selection = game:GetService("Selection")
local StudioService = game:GetService("StudioService")

local TOOLBAR = plugin:CreateToolbar("Mark-LI")
local OPEN_BUTTON = TOOLBAR:CreateButton(
    "MarkLI_Open",
    "Open Mark-LI Studio Tools",
    "rbxassetid://4458901886",
    "Mark-LI"
)
OPEN_BUTTON.ClickableWhenViewportHidden = true

local widgetInfo = DockWidgetPluginGuiInfo.new(
    Enum.InitialDockState.Right,
    false,
    false,
    360,
    480,
    300,
    360
)

local widget = plugin:CreateDockWidgetPluginGui("MarkLI_StudioTools_v1", widgetInfo)
widget.Title = "Mark-LI Studio Tools"
widget.Name = "MarkLIStudioTools"

local COLORS = {
    background = Color3.fromRGB(22, 25, 33),
    panel = Color3.fromRGB(31, 36, 47),
    button = Color3.fromRGB(48, 58, 76),
    accent = Color3.fromRGB(65, 145, 255),
    text = Color3.fromRGB(240, 243, 250),
    muted = Color3.fromRGB(164, 174, 192),
    success = Color3.fromRGB(105, 205, 145),
}

local function make(className, props, parent)
    local instance = Instance.new(className)
    for key, value in pairs(props) do
        instance[key] = value
    end
    instance.Parent = parent
    return instance
end

local root = make("Frame", {
    Name = "Root",
    BackgroundColor3 = COLORS.background,
    BorderSizePixel = 0,
    Size = UDim2.fromScale(1, 1),
}, widget)

local padding = make("UIPadding", {
    PaddingTop = UDim.new(0, 14),
    PaddingBottom = UDim.new(0, 14),
    PaddingLeft = UDim.new(0, 14),
    PaddingRight = UDim.new(0, 14),
}, root)

local layout = make("UIListLayout", {
    Padding = UDim.new(0, 9),
    SortOrder = Enum.SortOrder.LayoutOrder,
}, root)

local heading = make("TextLabel", {
    Name = "Heading",
    BackgroundTransparency = 1,
    Size = UDim2.new(1, 0, 0, 30),
    Font = Enum.Font.GothamBold,
    Text = "MARK-LI  /  STUDIO TOOLS",
    TextColor3 = COLORS.text,
    TextSize = 17,
    TextXAlignment = Enum.TextXAlignment.Left,
    LayoutOrder = 1,
}, root)

local subtitle = make("TextLabel", {
    BackgroundTransparency = 1,
    Size = UDim2.new(1, 0, 0, 34),
    Font = Enum.Font.Gotham,
    Text = "Build helpers, model checks, and starter scripts.",
    TextColor3 = COLORS.muted,
    TextSize = 12,
    TextWrapped = true,
    TextXAlignment = Enum.TextXAlignment.Left,
    LayoutOrder = 2,
}, root)

local status = make("TextLabel", {
    Name = "Status",
    BackgroundColor3 = COLORS.panel,
    BorderSizePixel = 0,
    Size = UDim2.new(1, 0, 0, 34),
    Font = Enum.Font.Gotham,
    Text = "Ready. Select an object or choose a tool.",
    TextColor3 = COLORS.success,
    TextSize = 12,
    TextWrapped = true,
    LayoutOrder = 99,
}, root)

local function setStatus(message, isError)
    status.Text = message
    status.TextColor3 = isError and Color3.fromRGB(255, 135, 135) or COLORS.success
end

local function section(text, order)
    return make("TextLabel", {
        BackgroundTransparency = 1,
        Size = UDim2.new(1, 0, 0, 22),
        Font = Enum.Font.GothamBold,
        Text = text,
        TextColor3 = COLORS.accent,
        TextSize = 12,
        TextXAlignment = Enum.TextXAlignment.Left,
        LayoutOrder = order,
    }, root)
end

local function actionButton(text, order, callback)
    local button = make("TextButton", {
        BackgroundColor3 = COLORS.button,
        BorderSizePixel = 0,
        Size = UDim2.new(1, 0, 0, 36),
        Font = Enum.Font.GothamMedium,
        Text = text,
        TextColor3 = COLORS.text,
        TextSize = 13,
        AutoButtonColor = true,
        LayoutOrder = order,
    }, root)
    make("UICorner", { CornerRadius = UDim.new(0, 7) }, button)
    button.Activated:Connect(callback)
    return button
end

local function record(label)
    ChangeHistoryService:SetWaypoint("Mark-LI: " .. label)
end

local function getParentForCreation()
    local selected = Selection:Get()
    if #selected == 1 and selected[1]:IsA("Instance") then
        return selected[1]
    end
    return workspace
end

section("QUICK BUILD", 3)

actionButton("Create Model", 4, function()
    local model = Instance.new("Model")
    model.Name = "NewModel"
    model.Parent = getParentForCreation()
    Selection:Set({ model })
    record("Create Model")
    setStatus("Created NewModel.")
end)

actionButton("Create Folder", 5, function()
    local folder = Instance.new("Folder")
    folder.Name = "NewFolder"
    folder.Parent = getParentForCreation()
    Selection:Set({ folder })
    record("Create Folder")
    setStatus("Created NewFolder.")
end)

actionButton("Create Part", 6, function()
    local part = Instance.new("Part")
    part.Name = "NewPart"
    part.Size = Vector3.new(4, 1, 4)
    part.Anchored = true
    part.Position = Vector3.new(0, 5, 0)
    part.Parent = getParentForCreation()
    Selection:Set({ part })
    record("Create Part")
    setStatus("Created an anchored Part at the origin area.")
end)

section("MODEL INSPECTION", 7)

actionButton("Inspect Selection", 8, function()
    local selected = Selection:Get()
    if #selected == 0 then
        setStatus("Select one or more objects first.", true)
        return
    end

    local partCount = 0
    local scriptCount = 0
    local modelCount = 0
    for _, item in ipairs(selected) do
        if item:IsA("BasePart") then
            partCount += 1
        end
        if item:IsA("Model") then
            modelCount += 1
        end
        for _, descendant in ipairs(item:GetDescendants()) do
            if descendant:IsA("BasePart") then
                partCount += 1
            elseif descendant:IsA("Script") or descendant:IsA("LocalScript") or descendant:IsA("ModuleScript") then
                scriptCount += 1
            elseif descendant:IsA("Model") then
                modelCount += 1
            end
        end
    end

    setStatus(string.format(
        "Selection: %d root object(s), %d part(s), %d model(s), %d script(s).",
        #selected, partCount, modelCount, scriptCount
    ))
end)

actionButton("Anchor Selected Parts", 9, function()
    local changed = 0
    for _, item in ipairs(Selection:Get()) do
        if item:IsA("BasePart") then
            item.Anchored = true
            changed += 1
        end
        for _, descendant in ipairs(item:GetDescendants()) do
            if descendant:IsA("BasePart") then
                descendant.Anchored = true
                changed += 1
            end
        end
    end
    if changed == 0 then
        setStatus("No parts found in the current selection.", true)
        return
    end
    record("Anchor Selected Parts")
    setStatus("Anchored " .. changed .. " part(s).")
end)

section("SCRIPT STARTERS", 10)

local function addScript(name, source)
    local parent = getParentForCreation()
    local scriptObject = Instance.new("Script")
    scriptObject.Name = name
    scriptObject.Source = source
    scriptObject.Parent = parent
    Selection:Set({ scriptObject })
    record("Add " .. name)
    setStatus("Added " .. name .. " under " .. parent:GetFullName() .. ".")
end

actionButton("Add Safe Door Prompt Script", 11, function()
    local source = [=[-- Mark-LI starter: ProximityPrompt door
-- Put this Script under a Part that contains a ProximityPrompt.
local door = script.Parent
local prompt = door:FindFirstChildOfClass("ProximityPrompt")

if not prompt then
    warn("Add a ProximityPrompt to " .. door:GetFullName())
    return
end

local isOpen = false
local closedCFrame = door.CFrame
local openCFrame = closedCFrame * CFrame.new(0, 0, -4)

prompt.ActionText = "Open"
prompt.ObjectText = "Door"

prompt.Triggered:Connect(function()
    isOpen = not isOpen
    door.CFrame = isOpen and openCFrame or closedCFrame
    prompt.ActionText = isOpen and "Close" or "Open"
end)
]=]
    addScript("DoorPrompt.server.lua", source)
end)

actionButton("Add Model Info Script", 12, function()
    local source = [=[-- Mark-LI starter: reports the model's part count.
local model = script.Parent
local count = 0

for _, descendant in ipairs(model:GetDescendants()) do
    if descendant:IsA("BasePart") then
        count += 1
    end
end

print(string.format("%s contains %d parts.", model:GetFullName(), count))
]=]
    addScript("ModelInfo.server.lua", source)
end)

section("NOTES", 13)
local notes = make("TextLabel", {
    BackgroundColor3 = COLORS.panel,
    BorderSizePixel = 0,
    Size = UDim2.new(1, 0, 0, 58),
    Font = Enum.Font.Gotham,
    Text = "Scripts are inserted into the selected object (or Workspace). Review and test generated scripts in a separate place before publishing.",
    TextColor3 = COLORS.muted,
    TextSize = 11,
    TextWrapped = true,
    TextXAlignment = Enum.TextXAlignment.Left,
    TextYAlignment = Enum.TextYAlignment.Center,
    LayoutOrder = 14,
}, root)
make("UIPadding", {
    PaddingLeft = UDim.new(0, 9),
    PaddingRight = UDim.new(0, 9),
    PaddingTop = UDim.new(0, 5),
    PaddingBottom = UDim.new(0, 5),
}, notes)

widget:GetPropertyChangedSignal("Enabled"):Connect(function()
    OPEN_BUTTON:SetActive(widget.Enabled)
end)

OPEN_BUTTON.Click:Connect(function()
    widget.Enabled = not widget.Enabled
end)

plugin.Unloading:Connect(function()
    widget.Enabled = false
end)
