# Changelog

## [1.1.1] - 2026-12-26

### Fixed & Improved
- **Complete 7-Language UI Localization:** Translated every starter preset, camera button, viewport legend, axis/joint/spring dropdown, per-cut row, placement advisor banner, 3D canvas HUD overlay, and status message across English, Portuguese, Spanish, German, French, Chinese, and Japanese.
- **Windows 11 / OrcaSlicer 2.5.4 Activation Reliability:** Replaced the legacy `rectpack` sdist-only dependency with a built-in pure-Python **MaxRects-BSSF** 2D plate nesting engine (zero sdist compilation step during `uv` activation).
- **Forward-Compatible Dependencies:** Pinned `manifold3d<4` for consistent wheel-only installation across Windows, macOS, and Linux.

## [1.1.0] - 2026-12-23
### Fixed & Improved
- **Matching Square Anti-Rotation Bobblehead Sockets for Compliant S-Springs:** Updated Bobblehead mode so Compliant S-Springs now generate matching square neck sockets (keeping the head facing forward with exact slip-fit clearance), while Helical Coil and Metal Spring modes keep round cylindrical sockets.
- **Solid Unbroken Pin-in-Slot & Chain-Link Hinges:** Fixed a geometry bug where the pin hole could slice through thin hinge arms and leave a disconnected floating bar inside the neighboring segment. Every articulated loop now maintains solid walls all the way around the pin with consistent print-in-place clearance on X, Y, and Vertical Z cuts.
- **Automatic Light & Dark Theme with Manual Toggle:** The interface now automatically matches OrcaSlicer's Light or Dark theme, with a quick `☀️/🌙` button in the top bar while keeping the 3D preview high-contrast.
- **Automatic OrcaSlicer Language Detection:** Automatically opens in your OrcaSlicer language (English, Portuguese, Spanish, German, French, Chinese, or Japanese) on first launch.
- **Automatic Build-Plate Centering & Clean Part Names:** Exported `.3MF` files now automatically center on your active printer's build plate and label each Flexi segment or Bobblehead part clearly in OrcaSlicer's Objects list while keeping your active printer, filament, and print settings untouched.
- **Smoother Popup-Free `.3MF` Export:** Eliminated unexpected permission prompts when exporting `.3MF` files inside OrcaSlicer.

## [1.0.0] - 2026-12-13
### Added
- **Unified 3D CSG Engine (`manifold3d` + `numpy` + `rectpack`)**: Single-file 100% offline Low-Risk plugin supporting Binary/ASCII `.STL` and `.3MF` upload with high-poly (`> 250k` tris) and open-edge guardrails.
- **Real 3D Shaded Interactive Viewport**: Native Canvas 3D orbit/orthographic camera (`3D Orbit`, `Front X-Z`, `Side Y-Z`, `Top X-Y`) with adaptive solid voxel decimation for high-poly sculpts.
- **Auto-Flexi Slicer (3-Axis X / Y / Vertical Z)**: Per-cut draggable cut planes with 4 mixable joint styles (`Pin-in-Slot`, `Chain-Link`, `Ball-in-Socket`, `Split Only`), adaptive per-cut hinge sizing for tapered geometry, and popup-free 3MF `<components>` assembly export.
- **Real-Time Floating-Island & Gap Detector**: Exact triangle-plane intersection + 2D flood-fill alerts before export when a cut crosses disconnected regions (hanging arms, ears, separated legs) or uses `Split Only` vertically, plus post-CSG `count_shells()` audit.
- **STL to Bobblehead Maker**: Draggable 3D tilted neck cut plane, independent head scaling (`1.00x`–`1.50x`), automatic narrow-neck cavity clamping, and 3 spring mechanisms (Compliant S-Spring, Helical Coil Spring, Metal Spring Mounts) auto-nested via `rectpack`.
- **5 One-Click Starters, 7 Languages & Local Presets**: `Flexi Slug`, `Flexi Dino (Mixed)`, `Standing Flexi (Vertical Z)`, `Chibi Bobblehead`, and `Bust Bobblehead`, plus `localStorage` Save/Load and Ultrawide/HiDPI dark-mode UI.
