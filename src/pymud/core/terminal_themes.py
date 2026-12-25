"""终端 ANSI 16 色预设目录。

色值来源（许可见各项注释；实施时按上游核对）：
- default: xterm 内置 Tango（xterm ThemeService 默认值）
- solarized-dark/light: Ethan Schoonover Solarized (MIT)
- dracula: Dracula theme (MIT)
- tomorrow-night: Chris Kempson Tomorrow (MIT)
- cobalt2: Wes Bos Cobalt2 (MIT)
- nord: Arctic Ice Studio Nord (MIT, free commercial)
- gruvbox-dark: morhetz gruvbox (MIT)
- one-dark: Atom One Dark (MIT)
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Dict

from pymud.models.settings import DEFAULT_TERMINAL_COLORS


@dataclass(frozen=True)
class ThemePreset:
    label: str
    background: str
    foreground: str
    selection_background: str
    palette: Dict[str, str]


DEFAULT_THEME_NAME = "default"

THEME_PRESETS: Dict[str, ThemePreset] = {
    "default": ThemePreset(
        label="默认（当前配色）",
        background="#1e1e1e",
        foreground="#d4d4d4",
        selection_background="#264f78",
        palette=dict(DEFAULT_TERMINAL_COLORS),
    ),
    "solarized-dark": ThemePreset(
        label="Solarized Dark",
        background="#002b36",
        foreground="#839496",
        selection_background="#073642",
        palette={
            "black": "#073642", "red": "#dc322f", "green": "#859900", "yellow": "#b58900",
            "blue": "#268bd2", "magenta": "#d33682", "cyan": "#2aa198", "white": "#eee8d5",
            "brightBlack": "#002b36", "brightRed": "#cb4b16", "brightGreen": "#586e75",
            "brightYellow": "#657b83", "brightBlue": "#839496", "brightMagenta": "#6c71c4",
            "brightCyan": "#93a1a1", "brightWhite": "#fdf6e3",
        },
    ),
    "solarized-light": ThemePreset(
        label="Solarized Light",
        background="#fdf6e3",
        foreground="#657b83",
        selection_background="#eee8d5",
        palette={
            # 浅底主题的白色槽位必须换成可读的深色：原 #eee8d5 / #fdf6e3 与背景
            # 几乎同色（对比度 1.14 / 1.00），亮白色（白色粗体）会完全看不见。
            # 取 Solarized base01 (#586e75) / base02 (#073642)：
            # 对 #fdf6e3 的对比度分别约 4.99 / 12.05（≥ WCAG AA 4.5）。
            "black": "#073642", "red": "#dc322f", "green": "#859900", "yellow": "#b58900",
            "blue": "#268bd2", "magenta": "#d33682", "cyan": "#2aa198", "white": "#586e75",
            "brightBlack": "#002b36", "brightRed": "#cb4b16", "brightGreen": "#586e75",
            "brightYellow": "#657b83", "brightBlue": "#839496", "brightMagenta": "#6c71c4",
            "brightCyan": "#93a1a1", "brightWhite": "#073642",
        },
    ),
    "dracula": ThemePreset(
        label="Dracula",
        background="#282a36",
        foreground="#f8f8f2",
        selection_background="#44475a",
        palette={
            "black": "#21222c", "red": "#ff5555", "green": "#50fa7b", "yellow": "#f1fa8c",
            "blue": "#bd93f9", "magenta": "#ff79c6", "cyan": "#8be9fd", "white": "#f8f8f2",
            "brightBlack": "#6272a4", "brightRed": "#ff6e6e", "brightGreen": "#69ff94",
            "brightYellow": "#ffffa5", "brightBlue": "#d6acff", "brightMagenta": "#ff92df",
            "brightCyan": "#a4ffff", "brightWhite": "#ffffff",
        },
    ),
    "tomorrow-night": ThemePreset(
        label="Tomorrow Night",
        background="#1d1f21",
        foreground="#c5c8c6",
        selection_background="#373b41",
        palette={
            "black": "#1d1f21", "red": "#cc6666", "green": "#b5bd68", "yellow": "#f0c674",
            "blue": "#81a2be", "magenta": "#b294bb", "cyan": "#8abeb7", "white": "#c5c8c6",
            "brightBlack": "#666666", "brightRed": "#d54e53", "brightGreen": "#b9ca4a",
            "brightYellow": "#e7c547", "brightBlue": "#7aa6da", "brightMagenta": "#c397d8",
            "brightCyan": "#70c0b1", "brightWhite": "#eaeaea",
        },
    ),
    "cobalt2": ThemePreset(
        label="Cobalt2",
        background="#193549",
        foreground="#ffffff",
        selection_background="#1f4662",
        palette={
            "black": "#000000", "red": "#ff0000", "green": "#38de21", "yellow": "#ffe50a",
            "blue": "#1460d2", "magenta": "#ff005d", "cyan": "#00bbbb", "white": "#bbbbbb",
            "brightBlack": "#555555", "brightRed": "#f40e17", "brightGreen": "#3bd01d",
            "brightYellow": "#edc809", "brightBlue": "#5555ff", "brightMagenta": "#ff55ff",
            "brightCyan": "#6ae3fa", "brightWhite": "#ffffff",
        },
    ),
    "nord": ThemePreset(
        label="Nord",
        background="#2e3440",
        foreground="#d8dee9",
        selection_background="#434c5e",
        palette={
            "black": "#3b4252", "red": "#bf616a", "green": "#a3be8c", "yellow": "#ebcb8b",
            "blue": "#81a1c1", "magenta": "#b48ead", "cyan": "#88c0d0", "white": "#e5e9f0",
            "brightBlack": "#4c566a", "brightRed": "#bf616a", "brightGreen": "#a3be8c",
            "brightYellow": "#ebcb8b", "brightBlue": "#81a1c1", "brightMagenta": "#b48ead",
            "brightCyan": "#8fbcbb", "brightWhite": "#eceff4",
        },
    ),
    "gruvbox-dark": ThemePreset(
        label="Gruvbox Dark",
        background="#282828",
        foreground="#ebdbb2",
        selection_background="#504945",
        palette={
            "black": "#282828", "red": "#cc241d", "green": "#98971a", "yellow": "#d79921",
            "blue": "#458588", "magenta": "#b16286", "cyan": "#689d6a", "white": "#a89984",
            "brightBlack": "#928374", "brightRed": "#fb4934", "brightGreen": "#b8bb26",
            "brightYellow": "#fabd2f", "brightBlue": "#83a598", "brightMagenta": "#d3869b",
            "brightCyan": "#8ec07c", "brightWhite": "#ebdbb2",
        },
    ),
    "one-dark": ThemePreset(
        label="One Dark",
        background="#282c34",
        foreground="#abb2bf",
        selection_background="#3e4451",
        palette={
            "black": "#282c34", "red": "#e06c75", "green": "#98c379", "yellow": "#e5c07b",
            "blue": "#61afef", "magenta": "#c678dd", "cyan": "#56b6c2", "white": "#abb2bf",
            "brightBlack": "#5c6370", "brightRed": "#e06c75", "brightGreen": "#98c379",
            "brightYellow": "#e5c07b", "brightBlue": "#61afef", "brightMagenta": "#c678dd",
            "brightCyan": "#56b6c2", "brightWhite": "#ffffff",
        },
    ),
    # custom 是伪预设：色板/前景/背景来自 settings.terminal.theme_custom。
    "custom": ThemePreset(
        label="自定义",
        background="#1e1e1e",
        foreground="#d4d4d4",
        selection_background="#264f78",
        palette=dict(DEFAULT_TERMINAL_COLORS),
    ),
}

TERMINAL_COLOR_KEYS = tuple(DEFAULT_TERMINAL_COLORS.keys())
