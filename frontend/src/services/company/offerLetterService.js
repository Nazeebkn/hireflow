import api from "../api";

let performanceSequence = 0;
const previewRequests = new Map();
const previewCache = new Map();
const MAX_CACHED_PREVIEWS = 3;

export const createOfferDiagnosticRequestId = () => {
  if (globalThis.crypto?.randomUUID) {
    return globalThis.crypto.randomUUID();
  }

  const bytes = new Uint8Array(16);
  if (globalThis.crypto?.getRandomValues) {
    globalThis.crypto.getRandomValues(bytes);
  } else {
    bytes.forEach((_, index) => {
      bytes[index] = Math.floor(Math.random() * 256);
    });
  }
  bytes[6] = (bytes[6] & 0x0f) | 0x40;
  bytes[8] = (bytes[8] & 0x3f) | 0x80;
  const hex = Array.from(bytes, (byte) => byte.toString(16).padStart(2, "0"));
  return [
    hex.slice(0, 4).join(""),
    hex.slice(4, 6).join(""),
    hex.slice(6, 8).join(""),
    hex.slice(8, 10).join(""),
    hex.slice(10, 16).join(""),
  ].join("-");
};

export const logOfferDiagnosticTiming = (
  stage,
  offerId,
  requestId,
  durationMs,
) => {
  if (typeof console !== "undefined" && typeof console.info === "function") {
    console.info("[offer-letter-timing]", {
      stage,
      offer_id: offerId,
      request_id: requestId,
      duration_ms: Number(durationMs.toFixed(2)),
    });
  }
};

const measureRequest = async (
  name,
  offerId,
  requestId,
  request,
  startedAt = null,
  logTiming = true,
) => {
  const requestStartedAt =
    startedAt ?? (typeof performance === "undefined" ? null : performance.now());
  try {
    return await request();
  } finally {
    if (requestStartedAt !== null && typeof performance !== "undefined") {
      const durationMs = performance.now() - requestStartedAt;
      const requestNumber = ++performanceSequence;
      const startMark = `hireflow-${name}-${requestNumber}-start`;
      const endMark = `hireflow-${name}-${requestNumber}-end`;
      performance.mark(startMark, { startTime: requestStartedAt });
      performance.mark(endMark);
      performance.measure(`hireflow-${name}`, {
        start: startMark,
        end: endMark,
      });
      performance.clearMarks(startMark);
      performance.clearMarks(endMark);
      if (logTiming) {
        logOfferDiagnosticTiming(name, offerId, requestId, durationMs);
      }
    }
  }
};

export const getCompanyOfferLetters = async () => {
  const response = await api.get("/company/offers/");
  return response.data;
};

export const createCompanyOfferLetter = async (applicationId, offerData) => {
  const response = await api.post(
    `/company/applications/${applicationId}/offers/`,
    offerData,
  );
  return response.data;
};

export const updateCompanyOfferDraft = async (offerId, offerData) => {
  const response = await api.patch(
    `/company/offers/${offerId}/`,
    offerData,
  );
  return response.data;
};

export const generateCompanyOfferPdf = async (offerId) => {
  const response = await measureRequest(
    "offer-pdf-generation-api",
    offerId,
    null,
    () => api.post(`/company/offers/${offerId}/pdf/`),
    null,
    false,
  );
  return response.data;
};

export const getCompanyOfferPreview = (
  offerId,
  revision = "",
  requestId = null,
) => {
  const requestKey = `${offerId}:${revision}`;
  const existingRequest = previewRequests.get(requestKey);
  if (existingRequest) {
    return existingRequest;
  }

  const cachedPreview = previewCache.get(String(offerId));
  const request = measureRequest(
    "preview_request_to_pdf_response",
    offerId,
    requestId,
    () =>
      api.get(`/company/offers/${offerId}/preview/`, {
        responseType: "blob",
        params: requestId ? { diagnostic_id: requestId } : undefined,
        headers: cachedPreview
          ? { "If-None-Match": cachedPreview.etag }
          : undefined,
        validateStatus: (status) =>
          (status >= 200 && status < 300) || status === 304,
      }),
  )
    .then((response) => {
      if (response.status === 304) {
        if (!cachedPreview) {
          throw new Error("The cached offer PDF is unavailable.");
        }
        return cachedPreview.blob;
      }

      const etag = response.headers?.etag;
      if (etag) {
        const cacheKey = String(offerId);
        previewCache.delete(cacheKey);
        previewCache.set(cacheKey, { blob: response.data, etag });
        while (previewCache.size > MAX_CACHED_PREVIEWS) {
          const oldestKey = previewCache.keys().next().value;
          previewCache.delete(oldestKey);
        }
      }
      return response.data;
    })
    .finally(() => {
      if (previewRequests.get(requestKey) === request) {
        previewRequests.delete(requestKey);
      }
    });

  previewRequests.set(requestKey, request);
  return request;
};

export const sendCompanyOfferLetter = async (
  offerId,
  requestId = null,
  startedAt = null,
) => {
  const response = await measureRequest(
    "send_click_to_api_response",
    offerId,
    requestId,
    () =>
      api.post(`/company/offers/${offerId}/send/`, null, {
        params: requestId ? { diagnostic_id: requestId } : undefined,
      }),
    startedAt,
  );
  return response.data;
};

export const retryCompanyOfferLetter = async (
  offerId,
  confirmAmbiguous = false,
  requestId = null,
) => {
  const response = await measureRequest(
    "send_retry_click_to_api_response",
    offerId,
    requestId,
    () =>
      api.post(
        `/company/offers/${offerId}/retry-send/`,
        { confirm_ambiguous: confirmAmbiguous },
        {
          params: requestId ? { diagnostic_id: requestId } : undefined,
        },
      ),
  );
  return response.data;
};
