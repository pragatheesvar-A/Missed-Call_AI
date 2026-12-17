from app.schemas.common import OutModel
from app.schemas.leads import LeadOut


class DashboardSummary(OutModel):
    total_leads: int
    new_leads_7d: int
    qualified_leads: int
    unread_conversations: int
    leads_by_status: dict[str, int]
    leads_by_stage: dict[str, int]
    leads_by_priority: dict[str, int]  # open leads only: HOT / WARM / COLD
    recent_leads: list[LeadOut]
