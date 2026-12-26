# Orca Flexi & Bobblehead Studio v1.1.1

**100% offline, strictly Low-Risk 3D CSG studio for OrcaSlicer 2.5+** — built by [SevenLabs 3D](https://github.com/hdonin) (`@sevenlabs3d`).

Powered by `manifold3d`, `numpy`, and `built-in MaxRects-BSSF`, this unified single-file plugin turns any `.STL` or `.3MF` (or 4 built-in watertight starters) into **Print-in-Place Articulated Flexi toys** or **ready-to-print Bobbleheads** with zero open edges.

## Key Features

### 1. Interactive Real-3D Viewport & Live Placement Advisor
- **Real 3D Shaded Mesh Preview**: Orbit freely (`3D Orbit`, `Front X-Z`, `Side Y-Z`, `Top X-Y`) with adaptive solid voxel decimation even for 900k+ triangle sculpts.
- **Per-Cut Joint Control**: Drag individual cut planes directly in 3D, add/remove cuts (`+ Add Cut`), and mix joint styles on the same model.
- **Real-Time Floating-Island & Gap Detector**: Exact triangle-plane intersection + 2D flood-fill warns immediately (Red/Amber) if a cut crosses multiple disconnected islands (hanging arms, ears, or separated legs), creates an air-gap hinge, or uses `Split Only` on Vertical Z.

### 2. Module 1 — Auto-Flexi Slicer (3-Axis X / Y / Vertical Z)
- Slice along **X (Horizontal)**, **Y (Depth)**, or **Z (Vertical Standing Flexi)**.
- **4 Per-Cut Joint Styles**: `Pin-in-Slot`, `Chain-Link`, `Ball-in-Socket` (multi-axis 3D sphere), and `Split Only`.
- **Adaptive Per-Cut Hinge Sizing**: Measures the narrower cross-section at every cut plane so hinges stay embedded inside tapered tails and snouts.
- **Popup-Free 3MF Assembly Export**: Wraps Print-in-Place segments into a single 3MF `<components>` assembly so stacked vertical cuts load cleanly in OrcaSlicer.

### 3. Module 2 — STL to Bobblehead Maker
- Draggable 3D neck cut plane with configurable tilt angle (`-20°` to `+20°`) and independent head scaling (`1.00x`–`1.50x`).
- Automatic neck-width cavity clamping to protect narrow necks from wall blowout.
- **3 Spring Options**: Flat-printed **Compliant S-Spring** (PLA/PETG max durability), **3D-Printable Helical Coil Spring**, or **Commercial Metal Spring Mounts (8–12 mm)** — auto-nested on the build plate with `built-in MaxRects-BSSF`.

## Technical & Security Guarantee
- **100% Offline & Low-Risk**: Zero network calls, zero subprocesses, zero shell/eval/exec, zero bare `open()` calls.
- **Watertight Geometry**: Validated with `0 open edges` across 12 automated self-tests (`py_compile`, `node --check`, and round-trip `.3MF` verification).
- **7 Built-in Languages**: EN, PT, ES, DE, FR, ZH, JA + `localStorage` Save/Load presets.
- **SHA-256 (`orca_flexi_bobblehead_studio_any.py`)**: `5844b3943d3daf1556385d2a3d260a8ac9169740c856173fe63deee6438a9597`

## Installation
Install directly from **Orca Cloud** inside OrcaSlicer 2.5+, or place `orca_flexi_bobblehead_studio_any.py` in your OrcaSlicer plugins directory.

---

Free & open-source (MIT) — if this plugin saved you time, you can support future updates on [Ko-fi](https://ko-fi.com/sevenlabs3d) ☕
