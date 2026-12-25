
from django.urls import path
# ADMIN
from subscription_app.views.admin.plan_views import (
    PlanListCreateView,
    PlanDetailView,
)
from subscription_app.views.admin.ai_credit_pack_views import (
    AICreditPackListCreateView,
    AICreditPackDetailView,
)

# COMPANY
from subscription_app.views.company.plan_views import (
    CompanyPlanListView,
    CompanyPlanDetailView,
)

from subscription_app.views.company.subscription_views import (
    CompanySubscriptionListCreateView,
    CompanySubscriptionDetailView,
    CompanyActiveSubscriptionView,
)




urlpatterns = [
    # Admin Plan APIs
    path(
        "admin/plans/",
        PlanListCreateView.as_view(),
        name="admin-plan-list-create",
    ),
    path(
        "admin/plans/<int:plan_id>/",
        PlanDetailView.as_view(),
        name="admin-plan-detail",
    ),
    path(
        "admin/ai-credit-packs/",
        AICreditPackListCreateView.as_view(),
        name="admin-ai-credit-pack-list-create",
    ),
    path(
        "admin/ai-credit-packs/<int:pack_id>/",
        AICreditPackDetailView.as_view(),
        name="admin-ai-credit-pack-detail",
    ),



    # Company Plan APIs
    path(
        "company/plans/",
        CompanyPlanListView.as_view(),
        name="company-plan-list",
    ),
    path(
        "company/plans/<int:plan_id>/",
        CompanyPlanDetailView.as_view(),
        name="company-plan-detail",
    ),
    # Company Subscription APIs
    path(
        "company/subscriptions/",
        CompanySubscriptionListCreateView.as_view(),
        name="company-subscription-list-create",
    ),
    path(
        "company/subscriptions/active/",
        CompanyActiveSubscriptionView.as_view(),
        name="company-active-subscription",
    ),
    path(
        "company/subscriptions/<int:subscription_id>/",
        CompanySubscriptionDetailView.as_view(),
        name="company-subscription-detail",
    ),

]
