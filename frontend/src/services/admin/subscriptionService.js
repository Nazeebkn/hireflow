import api from "../api";
import { requestCompanySubscriptionInvoice } from "../company/subscriptionInvoiceDownload";

export const getSubscriptionPlans = async () => {
  const response = await api.get("/subscription/admin/plans/");
  return response.data;
};

export const createSubscriptionPlan = async (planData) => {
  const response = await api.post(
    "/subscription/admin/plans/",
    planData
  );
  return response.data;
};

export const updateSubscriptionPlan = async (planId, planData) => {
  const response = await api.put(
    `/subscription/admin/plans/${planId}/`,
    planData
  );
  return response.data;
};

export const updateSubscriptionPlanStatus = async (planId, isActive) => {
  const response = await api.patch(
    `/subscription/admin/plans/${planId}/`,
    { is_active: isActive }
  );
  return response.data;
};

export const getAdminAICreditPacks = async () => {
  const response = await api.get("/subscription/admin/ai-credit-packs/");
  return response.data;
};

export const createAdminAICreditPack = async (packData) => {
  const response = await api.post(
    "/subscription/admin/ai-credit-packs/",
    packData,
  );
  return response.data;
};

export const updateAdminAICreditPack = async (packId, packData) => {
  const response = await api.put(
    `/subscription/admin/ai-credit-packs/${packId}/`,
    packData,
  );
  return response.data;
};

export const updateAdminAICreditPackStatus = async (packId, isActive) => {
  const response = await api.patch(
    `/subscription/admin/ai-credit-packs/${packId}/`,
    { is_active: isActive },
  );
  return response.data;
};

export const deleteAdminAICreditPack = async (packId) => {
  await api.delete(`/subscription/admin/ai-credit-packs/${packId}/`);
};

export const getAdminPaymentHistory = async ({
  page = 1,
  pageSize = 20,
  search = "",
  status = "",
  transactionType = "",
  startDate = "",
  endDate = "",
  paymentType = "",
  signal,
} = {}) => {
  const response = await api.get("/admin/payments/history/", {
    params: {
      page,
      page_size: pageSize,
      ...(search ? { search } : {}),
      ...(status ? { status } : {}),
      ...(transactionType ? { transaction_type: transactionType } : {}),
      ...(startDate ? { start_date: startDate } : {}),
      ...(endDate ? { end_date: endDate } : {}),
      ...(paymentType ? { payment_type: paymentType } : {}),
    },
    signal,
  });
  return response.data;
};

export const downloadAdminSubscriptionInvoice = async (paymentId) =>
  requestCompanySubscriptionInvoice(
    api,
    paymentId,
    `/admin/payments/${paymentId}/invoice/`
  );

export const getAllCompanySubscriptions = async ({
  page = 1,
  pageSize = 20,
  signal,
} = {}) => {
  const response = await api.get("/admin/subscriptions/all-company/", {
    params: {
      page,
      page_size: pageSize,
    },
    signal,
  });
  return response.data;
};

export const scheduleAdminSubscriptionCancellation = async (
  subscriptionId,
) => {
  const response = await api.patch(
    `/admin/subscriptions/${subscriptionId}/status/`,
    { action: "SCHEDULE_CANCELLATION" },
  );
  return response.data;
};

export const getAdminSubscriptionAnalytics = async ({
  filters,
  signal,
} = {}) => {
  const response = await api.get("/admin/subscriptions/analytics/", {
    params: filters,
    signal,
  });
  return response.data;
};
