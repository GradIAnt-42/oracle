"""Python orchestration tooling for the Oracle proving system.

Python never touches Lean directly (it shells out to `lake env lean`), and
Claude Code is the only reasoning engine: this package merely orchestrates,
journals and visualizes (§1.2).
"""
