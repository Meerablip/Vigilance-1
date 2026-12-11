"""The eight officer roles and who may decide what. Enforced by app.api.deps."""
ROLES = (
    "administrator", "commander", "supervisor", "operator",
    "analyst", "auditor", "field_responder", "ml_engineer",
)

# A required_role on an authorization is satisfied by these roles.
SATISFIES = {
    "supervisor": {"supervisor", "commander", "administrator"},
    "commander": {"commander", "administrator"},
    "administrator": {"administrator"},
}
# Roles allowed to act as the second officer on an L5 approval.
SECOND_OFFICER = {"commander", "administrator"}
DISPATCHERS = {"supervisor", "commander", "administrator", "field_responder"}
SENSOR_EDITORS = {"administrator", "ml_engineer", "supervisor"}
INVITERS = {"administrator"}


def can_satisfy(user_role: str, required_role: str) -> bool:
    return user_role in SATISFIES.get(required_role, {required_role})
