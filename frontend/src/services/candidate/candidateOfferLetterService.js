import api from "../api";

const createRequestId = () =>
  globalThis.crypto?.randomUUID?.() ||
  `${Date.now().toString(36)}-${Math.random().toString(36).slice(2)}`;

export const getCandidateOffers = async (applicationId) => {
  const requestId = createRequestId();
  const startedAt =
    typeof performance === "undefined" ? null : performance.now();
  try {
    const response = await api.get("/candidate/offers/", {
      params: {
        application_id: applicationId,
        diagnostic_id: requestId,
      },
    });
    return response.data;
  } finally {
    if (startedAt !== null && typeof performance !== "undefined") {
      console.info("[offer-letter-timing]", {
        stage: "candidate_offer_status_api_response",
        application_id: applicationId,
        request_id: requestId,
        duration_ms: Number((performance.now() - startedAt).toFixed(2)),
      });
    }
  }
};

export const getCandidateOffer = async (offerId, applicationId) => {
  const response = await api.get(`/candidate/offers/${offerId}/`, {
    params: { application_id: applicationId },
  });
  return response.data;
};

export const getCandidateOfferPDF = async (
  offerId,
  download = false,
  applicationId,
) => {
  const response = await api.get(`/candidate/offers/${offerId}/pdf/`, {
    params: {
      application_id: applicationId,
      ...(download ? { download: "true" } : {}),
    },
    responseType: "blob",
  });
  return response.data;
};
