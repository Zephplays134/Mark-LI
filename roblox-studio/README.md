# Mark-LI Roblox Studio Tools

This is an optional, standalone Roblox Studio plugin stored alongside the Mark-LI Python application. It does not import, edit, or change the Python application.

## Features

- Dockable **Mark-LI Studio Tools** panel.
- Create Models, Folders, and anchored Parts.
- Inspect selected objects and count parts, models, and scripts.
- Anchor selected parts and descendants.
- Insert starter scripts for a ProximityPrompt door and model part-count reporting.
- Adds Studio undo-history waypoints for changes made by the plugin.

## Install

1. Open Roblox Studio.
2. In Studio, open **Plugins** and choose **Plugins Folder** (or use the Studio plugin-management option available in your version).
3. Copy `MarkLIStudioPlugin.lua` into that folder.
4. Restart Studio if needed.
5. Click **Mark-LI** in the Plugins toolbar.

If Studio does not load a plain `.lua` file from the Plugins folder on your platform, create a new local plugin script through Studio's plugin tools and paste the contents of `MarkLIStudioPlugin.lua` into it.

## Use

- Select an object before creating a Model or Folder to parent the new item under it. With no single selection, the item is parented to Workspace.
- **Create Part** creates an anchored 4×1×4 Part near the origin.
- **Inspect Selection** reports root selection count and descendant counts.
- **Anchor Selected Parts** anchors selected BaseParts and their descendants.
- Script starters are inserted beneath the selected object, or Workspace when nothing (or multiple objects) is selected. Review the generated code before running or publishing your experience.

## Compatibility and limitations

- Designed for Roblox Studio's current Luau plugin APIs.
- Script source insertion requires Studio plugin permissions and may be unavailable in restricted contexts.
- This is a starter utility, not an official Roblox or Mark-LI product integration.
- Test changes in a separate place before using them in a published experience.

## Repository layout

The plugin lives in `roblox-studio/` so the existing Python app and its dependencies remain untouched.
