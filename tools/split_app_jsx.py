#!/usr/bin/env python3
"""One-shot splitter for src/App.jsx: extract page components into files.

Bodies move verbatim; the script scans each extracted range for used
identifiers and generates matching import headers. Run from the repo root.
"""
import re
from pathlib import Path

SRC = Path("src/App.jsx")
lines = SRC.read_text(encoding="utf-8").splitlines(keepends=True)


def rng(a: int, b: int) -> str:
    return "".join(lines[a - 1 : b])


LUCIDE_ICONS = [
    "AlertTriangle", "ArrowRight", "ArrowUp", "BadgeCheck", "BarChart3", "Bot",
    "CalendarClock", "Check", "ChevronDown", "ChevronRight", "Clapperboard",
    "CircleHelp", "Clock3", "Coins", "Copy", "CreditCard", "Download", "Film",
    "FileText", "GalleryVerticalEnd", "ImagePlus", "Loader2", "Lock", "LogIn",
    "LogOut", "Mail", "Megaphone", "Play", "PencilLine", "Plus", "RefreshCw",
    "Route", "Settings2", "Shield", "ShieldCheck", "Sparkles", "Trash2", "User",
    "UserPlus", "Users", "WandSparkles", "Workflow", "X", "Zap",
]

HOOKS = ["useEffect", "useId", "useMemo", "useRef", "useState"]

UTIL_GROUPS = {
    "./config/creation": [
        "calculateCreditCost", "getJimengModelOption", "jimengCliDocs",
        "jimengModelOptions", "ratioOptions",
    ],
    "./utils/formatters": ["formatNumber"],
    "./config/routes": [
        "ADMIN_ROUTE", "CREDITS_ROUTE", "CREATE_ROUTE", "HOME_ROUTE",
        "LOGIN_ROUTE", "REGISTER_ROUTE", "getPageFromHash", "goTo",
    ],
    "./utils/api": ["API_BASE_URL", "apiBlobRequest", "apiRequest", "apiRequestPolicies"],
    "./utils/session": ["clearStoredAuth", "readStoredAuth", "writeStoredAuth"],
    "./utils/appConstants": [
        "AGENT_POLL_INTERVAL", "RECHARGE_CLOSED_MESSAGE",
        "REGISTRATION_CLOSED_MESSAGE", "SUBMISSION_PAUSED_MESSAGE",
        "activeRunStatuses", "agentStageLabels", "runStatusLabels",
    ],
    "./utils/queueFormat": [
        "createSubmissionIdempotencyKey", "formatProjectDuration",
        "formatProjectTime", "formatQueueEta", "formatQueueNumber",
        "formatQueuePosition", "formatTaskSubmitTime", "isOfficialQueueInfo",
    ],
    "../utils/appConstants": [
        "AGENT_POLL_INTERVAL", "RECHARGE_CLOSED_MESSAGE",
        "REGISTRATION_CLOSED_MESSAGE", "SUBMISSION_PAUSED_MESSAGE",
        "activeRunStatuses", "agentStageLabels", "runStatusLabels",
    ],
    "../utils/queueFormat": [
        "createSubmissionIdempotencyKey", "formatProjectDuration",
        "formatProjectTime", "formatQueueEta", "formatQueueNumber",
        "formatQueuePosition", "formatTaskSubmitTime", "isOfficialQueueInfo",
    ],
}

COMPONENT_IMPORTS = {
    "AdminBillingPanel": "./components/AdminBillingPanel",
    "AdminNotificationsPanel": "./components/AdminNotificationsPanel",
    "AdminUsersPanel": "./components/AdminUsersPanel",
    "JimengAccountsPanel": "./components/JimengAccountsPanel",
    "CreditsPage": "./components/CreditsPage",
    "HomePage": "./components/HomePage",
    "NotificationCenter": "./components/NotificationCenter",
    "ReferenceMentionTextarea": "./components/ReferenceMentionTextarea",
    "BrandLogo": "./components/BrandLogo",
    "AdminTaskQueueSummary": None,  # co-located
    "LiveQueueStatus": None,
    "SingleDropdownVisual": None,
    "SingleDropdownControl": None,
    "SingleDurationSliderControl": None,
    "AuthPage": None,
    "AdminPage": None,
    "Workspace": None,
}


def used(body: str, name: str) -> bool:
    return re.search(rf"\b{re.escape(name)}\b", body) is not None


def build_header(body: str, *, rel_prefix: str, extra_local: list = None) -> str:
    """Generate import lines for everything the body references."""
    imports = []

    hooks = [h for h in HOOKS if used(body, h)]
    if hooks:
        imports.append(f"import {{ {', '.join(hooks)} }} from 'react';")

    icons = [i for i in LUCIDE_ICONS if used(body, i)]
    if icons:
        imports.append("import {\n" + "".join(f"  {i},\n" for i in icons) + "} from 'lucide-react';")

    def rebase(source: str) -> str:
        if rel_prefix == "./" or not source.startswith("./"):
            return source
        return rel_prefix + source[2:]

    seen_sources = set()
    for source, names in UTIL_GROUPS.items():
        target = rebase(source)
        if target in seen_sources:
            continue
        hits = [n for n in names if used(body, n)]
        if hits:
            seen_sources.add(target)
            imports.append(f"import {{ {', '.join(hits)} }} from '{target}';")

    for comp, source in COMPONENT_IMPORTS.items():
        if source and used(body, comp):
            imports.append(f"import {comp} from '{rebase(source)}';")

    return "\n".join(imports) + "\n\n" if imports else ""


def check_unknown(body: str, known_extra: list, label: str) -> None:
    """Sanity scan: list capitalized/unknown identifiers not covered."""
    known = set(LUCIDE_ICONS + HOOKS + list(COMPONENT_IMPORTS) + (known_extra or []))
    for names in UTIL_GROUPS.values():
        known.update(names)
    # report lowercase call targets that look like free functions
    calls = set(re.findall(r"\b([a-z][A-Za-z0-9_]*)\s*\(", body))
    builtin_ok = {
        "if", "for", "while", "switch", "catch", "return", "function", "const",
        "new", "typeof", "await", "async", "of", "in", "else", "case", "do",
        "setInterval", "setTimeout", "clearInterval", "clearTimeout", "fetch",
        "useEffect", "useId", "useMemo", "useRef", "useState",
    }
    suspicious = sorted(c for c in calls if c not in known and c not in builtin_ok and not c.startswith("set") and not c.startswith("handle"))
    print(f"[{label}] call targets to verify: {suspicious[:40]}")


def write(path: str, header: str, body: str) -> None:
    Path(path).write_text(header + body, encoding="utf-8")
    print(f"wrote {path} ({len(body.splitlines())} body lines)")


Path("src/pages").mkdir(exist_ok=True)

# ---------- BrandLogo ----------
write("src/components/BrandLogo.jsx", "", rng(88, 90) + "\nexport default BrandLogo;\n")

# ---------- appConstants ----------
constants_body = rng(92, 118)
constants_body += (
    "\nexport {\n"
    "  AGENT_POLL_INTERVAL,\n"
    "  RECHARGE_CLOSED_MESSAGE,\n"
    "  REGISTRATION_CLOSED_MESSAGE,\n"
    "  SUBMISSION_PAUSED_MESSAGE,\n"
    "  activeRunStatuses,\n"
    "  agentStageLabels,\n"
    "  runStatusLabels,\n"
    "};\n"
)
write("src/utils/appConstants.js", "", constants_body)

# ---------- queueFormat ----------
queue_body = rng(1826, 1891)
queue_body += (
    "\nexport {\n"
    "  createSubmissionIdempotencyKey,\n"
    "  formatProjectDuration,\n"
    "  formatProjectTime,\n"
    "  formatQueueEta,\n"
    "  formatQueueNumber,\n"
    "  formatQueuePosition,\n"
    "  formatTaskSubmitTime,\n"
    "  isOfficialQueueInfo,\n"
    "};\n"
)
write("src/utils/queueFormat.js", "", queue_body)

# ---------- AuthPage ----------
auth_body = "const AUTH_EMAIL_PATTERN = /^[^\\s@]+@[^\\s@]+\\.[^\\s@]+$/;\n\n" + rng(145, 514)
auth_body += "\nexport default AuthPage;\n"
header = build_header(auth_body, rel_prefix="../")
check_unknown(auth_body, ["AUTH_EMAIL_PATTERN"], "AuthPage")
write("src/pages/AuthPage.jsx", header, auth_body)

# ---------- AdminPage ----------
admin_body = rng(515, 1825) + "\n" + rng(1893, 1956)
admin_body += "\nexport default AdminPage;\n"
header = build_header(admin_body, rel_prefix="../")
check_unknown(admin_body, [], "AdminPage")
write("src/pages/AdminPage.jsx", header, admin_body)

# ---------- WorkspacePage ----------
ws_body = (
    rng(120, 143)          # REFERENCE_* constants + helpers + formatGenerationError
    + "\n"
    + rng(1957, 2320)      # LiveQueueStatus + dropdown controls + slider
    + "\n"
    + rng(2321, 3187)      # Workspace
)
ws_body += "\nexport default Workspace;\n"
header = build_header(ws_body, rel_prefix="../")
check_unknown(ws_body, [
    "REFERENCE_IMAGE_ACCEPT", "REFERENCE_IMAGE_MIME_TYPES",
    "REFERENCE_IMAGE_EXTENSION_PATTERN", "isSupportedReferenceImage",
    "formatGenerationError",
], "WorkspacePage")
write("src/pages/WorkspacePage.jsx", header, ws_body)

print("done")
