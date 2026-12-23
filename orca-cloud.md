# Orca Cloud Listing Metadata

- **Plugin Name:** Orca Flexi & Bobblehead Studio
- **Version:** `1.1.0`
- **Author:** Henrique Donin (`@sevenlabs3d`)
- **Plugin File:** `orca_flexi_bobblehead_studio_any.py`
- **Risk Level:** Low-Risk (100% offline, zero network/subprocess/eval/exec/bare `open`)
- **Dependencies (PEP 723):** `numpy`, `manifold3d`, `rectpack`
- **Tags:** `flexi`, `bobblehead`, `articulated`, `print-in-place`, `csg`, `manifold3d`, `3mf`, `stl`, `toys`, `sevenlabs3d`

## Short Description (284 / 350 chars)
```text
100% offline 3D CSG studio powered by manifold3d: turn any STL/3MF into 3-axis (X/Y/Vertical Z) articulated Print-in-Place Flexi toys with per-cut joint styles & floating-island alerts, or split figures into Bobbleheads with printable S-springs, helical coils, or metal spring mounts.
```

## GitHub OIDC Publishing Checklist
1. Create repository `hdonin/orca-flexi-bobblehead-studio` on GitHub and push all files from this ZIP.
2. Register the plugin on Orca Cloud and copy the OIDC Publish URL.
3. In GitHub **Settings -> Secrets and variables -> Actions -> Variables**, add repository variable `ORCA_CLOUD_PUBLISH_URL`.
4. Tag and push `v1.1.0`:
   ```bash
   git tag v1.1.0 && git push origin v1.1.0
   ```

---

Free & open-source (MIT) — if this plugin saved you time, you can support future updates on [Ko-fi](https://ko-fi.com/sevenlabs3d) ☕
