# Security Policy

## Low-Risk Offline Architecture
`Orca Flexi & Bobblehead Studio` is designed as a 100% offline, strictly Low-Risk OrcaSlicer 2.5+ plugin:
- **Zero Network Access**: No `urllib`, `requests`, `http.client`, or `socket` imports or calls.
- **Zero Shell / Code Execution**: No `subprocess`, `os.system`, `eval`, `exec`, or `ctypes`.
- **Zero Arbitrary Filesystem Access**: No bare `open()`, `shutil`, or `pathlib` writes; all mesh I/O runs strictly in memory via OrcaSlicer's WebView bridge.

## Reporting a Vulnerability
Please open a private security advisory on GitHub (`hdonin/orca-flexi-bobblehead-studio`).
