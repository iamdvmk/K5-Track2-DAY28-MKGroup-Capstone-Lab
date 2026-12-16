"""Ma trận quyền công cụ — nguồn sự thật duy nhất (khớp docs/API-SPEC.md)."""
from .auth import Forbidden

ALL = {"viewer", "analyst", "admin", "research"}
HUMAN = {"viewer", "analyst", "admin"}
WRITERS = {"analyst", "admin"}

TOOL_ROLES: dict[str, set[str]] = {
    "describe_dataset": ALL,
    "read_crm": HUMAN,
    "read_erp": WRITERS,
    "query_gold": HUMAN,
    "get_lineage": HUMAN,
    "search_documents": ALL,
    "get_document": ALL,
    "create_credit_request": WRITERS,
    "run_python": HUMAN,
    "ask_research_agent": WRITERS,
}

# Thứ bậc cho lọc tài liệu theo min_role (research đọc như viewer)
ROLE_RANK = {"viewer": 0, "research": 0, "analyst": 1, "admin": 2}
MIN_ROLES = ["viewer", "analyst", "admin"]


def can_use(role: str, tool: str) -> bool:
    return role in TOOL_ROLES.get(tool, set())


def require_tool(claims: dict, tool: str) -> None:
    if tool not in TOOL_ROLES:
        raise KeyError(tool)                 # agent-api /tools/call -> 404
    if not can_use(claims["role"], tool):
        raise Forbidden(f"vai trò {claims['role']} không được dùng {tool}")


def allowed_min_roles(role: str) -> list[str]:
    """Dùng trong filter Qdrant: min_role ∈ allowed_min_roles(role)."""
    rank = ROLE_RANK[role]
    return [r for r in MIN_ROLES if ROLE_RANK[r] <= rank]
