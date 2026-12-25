
from django.urls import path

from company_app.views.dashboard.dashboard_views import (
    CompanyDashboardAPIView,
)
from company_app.views.job.job_views import (
    JobCloseAPIView,
    JobCreateAPIView,
    JobPublishAPIView,
    JobUpdateAPIView,
    JobRepublishAPIView,
)
from company_app.views.job_application.company_job_application_views import (
    CompanyApplicationDetailAPIView,
    CompanyJobApplicationsAPIView,
    CompanyAIInterviewReportAPIView,
)
from company_app.views.profile.company_view import CompanyAPIView

from company_app.views.subscription.company_subscription_views import (
    CompanySubscriptionCancellationAPIView,
    CompanySubscriptionReactivationAPIView,
)
from company_app.views.subscription.company_subscription_downgrade_views import (
    CompanySubscriptionDowngradeAPIView,
    CompanySubscriptionDowngradeCancellationAPIView,
)

from company_app.views.payment.company_subscription_payment_views import (
    CompanyAICreditPackListAPIView,
    CompanyAICreditPackOrderAPIView,
    CompanySubscriptionOrderAPIView,
    CompanySubscriptionRenewalOrderAPIView,
    CompanySubscriptionUpgradeQuoteAPIView,
    CompanySubscriptionPaymentReconciliationAPIView,
    CompanySubscriptionPaymentVerificationAPIView,
    CompanySubscriptionRazorpayWebhookAPIView,
    CompanySubscriptionPaymentHistoryAPIView,
    CompanySubscriptionPaymentInvoiceAPIView,
)

from company_app.views.notification.notification_views import (
    CompanyNotificationListAPIView,
    CompanyNotificationReadAPIView,
    CompanyNotificationMarkAllReadAPIView,
    CompanyNotificationUnreadCountAPIView,
    CompanyNotificationClearAllAPIView,
    CompanyNotificationDeleteAPIView,
)

from company_app.views.hr_interview.hr_interview_views import (
    CompanyHRInterviewScheduleAPIView,
    CompanyHRInterviewCancelAPIView,
    CompanyHRInterviewReportAPIView,
    CompanyHRInterviewTokenAPIView,
)
from company_app.views.hr_interview.company_hr_interview_list_views import (
    CompanyHRInterviewListAPIView,
)

from company_app.views.offer_letter.offer_letter_views import (
    CompanyOfferCreateAPIView,
    CompanyOfferDetailAPIView,
    CompanyOfferListAPIView,
    CompanyOfferPDFAPIView,
    CompanyOfferPreviewAPIView,
    CompanyOfferRetrySendAPIView,
    CompanyOfferSendAPIView,
)


urlpatterns = [

    path(
        "ai-credit-packs/",
        CompanyAICreditPackListAPIView.as_view(),
        name="company-ai-credit-pack-list",
    ),
    path(
        "ai-credit-packs/<int:pack_id>/orders/",
        CompanyAICreditPackOrderAPIView.as_view(),
        name="company-ai-credit-pack-order-create",
    ),
    path(
        "subscriptions/payments/history/",
        CompanySubscriptionPaymentHistoryAPIView.as_view(),
        name="company-subscription-payment-history",
    ),
    path(
        "subscriptions/payments/<int:payment_id>/invoice/",
        CompanySubscriptionPaymentInvoiceAPIView.as_view(),
        name="company-subscription-payment-invoice",
    ),
    path(
        "subscriptions/renewals/orders/",
        CompanySubscriptionRenewalOrderAPIView.as_view(),
        name="company-subscription-renewal-order-create",
    ),

    path(
        "subscriptions/orders/",
        CompanySubscriptionOrderAPIView.as_view(),
        name="company-subscription-order-create",
    ),
    path(
        "subscriptions/upgrade-quotes/",
        CompanySubscriptionUpgradeQuoteAPIView.as_view(),
        name="company-subscription-upgrade-quote",
    ),

    path(
        "subscriptions/payments/reconcile/",
        CompanySubscriptionPaymentReconciliationAPIView.as_view(),
        name="company-subscription-payment-reconcile",
    ),

    path(
        "subscriptions/payments/verify/",
        CompanySubscriptionPaymentVerificationAPIView.as_view(),
        name="company-subscription-payment-verify",
    ),

    path(
        "subscriptions/payments/webhook/",
        CompanySubscriptionRazorpayWebhookAPIView.as_view(),
        name="company-subscription-payment-webhook",
    ),

    path(
        "subscriptions/<int:subscription_id>/cancellation/",
        CompanySubscriptionCancellationAPIView.as_view(),
        name="company-subscription-cancellation",
    ),
    path(
        "subscriptions/<int:subscription_id>/reactivation/",
        CompanySubscriptionReactivationAPIView.as_view(),
        name="company-subscription-reactivation",
    ),
    path(
        "subscriptions/<int:subscription_id>/downgrade/",
        CompanySubscriptionDowngradeAPIView.as_view(),
        name="company-subscription-downgrade",
    ),
    path(
        "subscriptions/<int:subscription_id>/downgrade/cancel/",
        CompanySubscriptionDowngradeCancellationAPIView.as_view(),
        name="company-subscription-downgrade-cancel",
    ),

    # COMPANY PROFILE
    path(
        "profile/",
        CompanyAPIView.as_view(),
        name="company-profile",
    ),

    # JOBS
    path(
        "jobs/",
        JobCreateAPIView.as_view(),
        name="job-create",
    ),

    path(
        "jobs/<int:job_id>/",
        JobUpdateAPIView.as_view(),
        name="job-update",
    ),

    path(
        "jobs/<int:job_id>/publish/",
        JobPublishAPIView.as_view(),
        name="job-publish",
    ),

    path(
        "jobs/<int:job_id>/republish/",
        JobRepublishAPIView.as_view(),
        name="job-republish",
    ),

    path(
        "jobs/<int:job_id>/close/",
        JobCloseAPIView.as_view(),
        name="job-close",
    ),

    # DASHBOARD
    path(
        "dashboard/",
        CompanyDashboardAPIView.as_view(),
        name="company-dashboard",
    ),

    # APPLICATIONS
    path(
        "jobs/<int:job_id>/applications/",
        CompanyJobApplicationsAPIView.as_view(),
        name="company-job-applications",
    ),

    path(
        "applications/<int:application_id>/",
        CompanyApplicationDetailAPIView.as_view(),
        name="company-application-detail",
    ),

    # NOTIFICATIONS
    path(
        "notifications/",
        CompanyNotificationListAPIView.as_view(),
        name="company-notifications",
    ),

    path(
        "notifications/unread-count/",
        CompanyNotificationUnreadCountAPIView.as_view(),
        name="company-notifications-unread-count",
    ),

    path(
        "notifications/read-all/",
        CompanyNotificationMarkAllReadAPIView.as_view(),
        name="company-notifications-read-all",
    ),

    path(
        "notifications/<int:notification_id>/read/",
        CompanyNotificationReadAPIView.as_view(),
        name="company-notification-read",
    ),

    path(
        "notifications/clear-all/",
        CompanyNotificationClearAllAPIView.as_view(),
        name="company-notifications-clear-all",
    ),

    path(
        "notifications/<int:notification_id>/delete/",
        CompanyNotificationDeleteAPIView.as_view(),
        name="company-notification-delete",
    ),

    # AI INTERVIEW REPORT
    path(
        "applications/<int:application_id>/ai-interview-report/",
        CompanyAIInterviewReportAPIView.as_view(),
        name="company-ai-interview-report",
    ),

    # HR INTERVIEWS
    path(
        "hr-interviews/",
        CompanyHRInterviewListAPIView.as_view(),
        name="company-hr-interview-list",
    ),

    path(
        "applications/<int:application_id>/hr-interview/",
        CompanyHRInterviewScheduleAPIView.as_view(),
        name="company-hr-interview-schedule",
    ),
    
    path(
        "applications/<int:application_id>/hr-interview/cancel/",
        CompanyHRInterviewCancelAPIView.as_view(),
        name="company-hr-interview-cancel",
    ),
    
    path(
        "applications/<int:application_id>/hr-interview/report/",
        CompanyHRInterviewReportAPIView.as_view(),
        name="company-hr-interview-report",
    ),
    
    path(
        "hr-interviews/<int:interview_id>/token/",
        CompanyHRInterviewTokenAPIView.as_view(),
        name="company-hr-interview-token",
    ),

    path(
        "applications/<int:application_id>/offers/",
        CompanyOfferCreateAPIView.as_view(),
        name="company-offer-create",
    ),
    path(
        "offers/",
        CompanyOfferListAPIView.as_view(),
        name="company-offer-list",
    ),
    path(
        "offers/<int:offer_id>/",
        CompanyOfferDetailAPIView.as_view(),
        name="company-offer-detail",
    ),
    path(
        "offers/<int:offer_id>/pdf/",
        CompanyOfferPDFAPIView.as_view(),
        name="company-offer-pdf",
    ),
    path(
        "offers/<int:offer_id>/preview/",
        CompanyOfferPreviewAPIView.as_view(),
        name="company-offer-preview",
    ),
    path(
        "offers/<int:offer_id>/send/",
        CompanyOfferSendAPIView.as_view(),
        name="company-offer-send",
    ),
    path(
        "offers/<int:offer_id>/retry-send/",
        CompanyOfferRetrySendAPIView.as_view(),
        name="company-offer-retry-send",
    ),
]
