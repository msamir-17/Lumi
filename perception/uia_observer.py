import time
from typing import Any, Optional

try:
    import uiautomation as auto  # type: ignore
except ImportError:
    auto = None


class UIAObserver:
    """
    Strictly read-only Windows UI Automation (UIA) inspector.
    - Never invokes controls or action patterns.
    - Skips password controls (IsPassword).
    - Enforces bounded traversal depth, node count, and timeout.
    - Fails safely without crashing LUMI if UIA is unavailable or times out.
    """

    def __init__(
        self,
        max_depth: int = 4,
        max_nodes: int = 80,
        timeout_s: float = 0.25,
        chrome_max_depth: int = 10,
        chrome_max_nodes: int = 200,
        chrome_timeout_s: float = 0.60,
    ):
        self.max_depth = max_depth
        self.max_nodes = max_nodes
        self.timeout_s = timeout_s
        self.chrome_max_depth = chrome_max_depth
        self.chrome_max_nodes = chrome_max_nodes
        self.chrome_timeout_s = chrome_timeout_s

    @staticmethod
    def _is_password_control(ctrl: Any) -> bool:
        try:
            return bool(getattr(ctrl, "IsPassword", False))
        except Exception:
            return True  # Fail closed if control state cannot be read

    @staticmethod
    def _safe_value(ctrl: Any) -> Optional[str]:
        try:
            pattern = ctrl.GetValuePattern()
            if pattern is not None:
                val = getattr(pattern, "Value", None)
                return str(val).strip() if val else None
        except Exception:
            return None
        return None

    def inspect_window(self, hwnd: int, app_name: str = "unknown") -> dict[str, Any]:
        """
        Inspects the given top-level window handle via UIA within bounded
        depth/node/time limits. Returns an empty dict on failure or unavailability.
        """
        if auto is None or not hwnd:
            return {}

        depth_limit = self.chrome_max_depth if app_name == "chrome" else self.max_depth
        node_limit = self.chrome_max_nodes if app_name == "chrome" else self.max_nodes
        timeout_limit = self.chrome_timeout_s if app_name == "chrome" else self.timeout_s
        deadline = time.monotonic() + timeout_limit
        result: dict[str, Any] = {
            "focused_control": None,
            "active_dialog": None,
            "active_url": None,
            "selected_items": [],
            "visible_controls": [],
        }

        try:
            root = auto.ControlFromHandle(hwnd)
            if root is None:
                return {}

            # Best-effort focused control check (skipping passwords)
            try:
                focused = auto.GetFocusedControl()
                if focused is not None and not self._is_password_control(focused):
                    f_name = (getattr(focused, "Name", "") or "").strip()
                    f_type = (getattr(focused, "ControlTypeName", "") or "").strip()
                    if f_name:
                        result["focused_control"] = f"{f_type}: {f_name}" if f_type else f_name
            except Exception:
                pass

            visited = 0
            stack: list[tuple[Any, int]] = [(root, 0)]

            while stack and visited < node_limit and time.monotonic() < deadline:
                ctrl, depth = stack.pop(0)
                if self._is_password_control(ctrl):
                    continue

                visited += 1
                ctrl_type = (getattr(ctrl, "ControlTypeName", "") or "").strip()
                name = (getattr(ctrl, "Name", "") or "").strip()
                lower_name = name.lower()

                # Dialog detection (Word Open/Save, Explorer/VS Code modals)
                if ctrl_type in ("WindowControl", "DialogControl") and depth > 0 and name:
                    if not result["active_dialog"] and any(
                        k in lower_name for k in ("open", "save", "confirm", "replace", "dialog")
                    ):
                        result["active_dialog"] = name

                # Chrome address / search bar value (read-only ValuePattern)
                if app_name == "chrome" and ctrl_type == "EditControl":
                    if "address" in lower_name or "search" in lower_name:
                        val = self._safe_value(ctrl)
                        if val and not result["active_url"]:
                            result["active_url"] = val

                # File Explorer current folder / address & visible items
                if app_name == "explorer":
                    if ctrl_type in ("EditControl", "ToolBarControl") and "address" in lower_name:
                        val = self._safe_value(ctrl)
                        if val and not result["active_url"]:
                            result["active_url"] = val
                        elif name and not result["active_url"]:
                            result["active_url"] = name
                    if ctrl_type == "ListItemControl" and name:
                        result["selected_items"].append(name)

                # Microsoft Word visible document list items
                if app_name == "word" and ctrl_type in ("ListItemControl", "DocumentControl") and name:
                    result["selected_items"].append(name)

                # Collect relevant visible interactive controls (buttons, tabs, menu items)
                if app_name == "chrome" and ctrl_type == "TabItemControl" and name:
                    result["visible_controls"].append(f"Tab: {name}")
                elif ctrl_type in ("ButtonControl", "TabItemControl", "MenuItemControl") and name:
                    result["visible_controls"].append(name)

                if depth < depth_limit:
                    try:
                        children = ctrl.GetChildren() or []
                        for child in children:
                            stack.append((child, depth + 1))
                    except Exception:
                        continue

            return result
        except Exception:
            return {}
