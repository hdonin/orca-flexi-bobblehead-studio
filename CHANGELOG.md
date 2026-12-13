# Changelog

## [1.0.0] - 2026-12-13
### Added
- **Unified 3D CSG Engine (`manifold3d` + `numpy` + `rectpack`)**: Single-file 100% offline Low-Risk plugin supporting Binary/ASCII `.STL` and `.3MF` upload with high-poly (`> 250k` tris) and open-edge guardrails.
- **Real 3D Shaded Interactive Viewport**: Native Canvas 3D orbit/orthographic camera (`3D Orbit`, `Front X-Z`, `Side Y-Z`, `Top X-Y`) with adaptive solid voxel decimation for high-poly sculpts.
- **Auto-Flexi Slicer (3-Axis X / Y / Vertical Z)**: Per-cut draggable cut planes with 4 mixable joint styles (`Pin-in-Slot`, `Chain-Link`, `Ball-in-Socket`, `Split Only`), adaptive per-cut hinge sizing for tapered geometry, and popup-free 3MF `<components>` assembly export.
- **Real-Time Floating-Island & Gap Detector**: Exact triangle-plane intersection + 2D flood-fill alerts before export when a cut crosses disconnected regions (hanging arms, ears, separated legs) or uses `Split Only` vertically, plus post-CSG `count_shells()` audit.
- **STL to Bobblehead Maker**: Draggable 3D tilted neck cut plane, independent head scaling (`1.00x`–`1.50x`), automatic narrow-neck cavity clamping, and 3 spring mechanisms (Compliant S-Spring, Helical Coil Spring, Metal Spring Mounts) auto-nested via `rectpack`.
- **5 One-Click Starters, 7 Languages & Local Presets**: `Flexi Slug`, `Flexi Dino (Mixed)`, `Standing Flexi (Vertical Z)`, `Chibi Bobblehead`, and `Bust Bobblehead`, plus `localStorage` Save/Load and Ultrawide/HiDPI dark-mode UI.
